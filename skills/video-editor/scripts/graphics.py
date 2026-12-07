#!/usr/bin/env python3
"""Graphics layer: text animations, stickers/images, custom HTML motion graphics, B-roll and SFX overlays.

Overlays live in edit.json "overlays". Each is anchored to SOURCE time of the A-roll ("src" + "at"), so it
stays on the right word when cuts change. (Unanchored overlays use output time "t", e.g. for intros.)

  python graphics.py list    --project P            # overlays with resolved output times + warnings
  python graphics.py preview --project P --id o3    # render one overlay and save a PNG of its middle frame
  python graphics.py build   --project P            # pre-render all HTML overlays (render.py also does this)

HTML overlays (text / sticker / image / html) are rendered by headless Chromium (Playwright) into
transparent .mov clips, frame by frame: CSS animations are seeked to exact times, so output is
deterministic. B-roll (video/image) and GIF stickers are composited directly by ffmpeg in render.py.
See reference/graphics.md for the overlay schema and examples.
"""
import argparse
import html as htmllib
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import vecommon as vc  # noqa: E402

TEMPLATE_VERSION = "g3"
HTML_TYPES = {"text", "sticker", "image", "html", "avatar", "logo"}

POS_PRESETS = {  # x, y = centre of the element as fraction of frame
    "top": (0.5, 0.16), "upper": (0.5, 0.26), "center": (0.5, 0.5), "lower": (0.5, 0.74), "bottom": (0.5, 0.84),
    "upper-left": (0.27, 0.22), "upper-right": (0.73, 0.22), "lower-left": (0.27, 0.78), "lower-right": (0.73, 0.78),
    "left": (0.25, 0.5), "right": (0.75, 0.5),
    "left-panel": (0.29, 0.5), "right-panel": (0.71, 0.5),
}

WEIGHTS = {"thin": 100, "extralight": 200, "light": 300, "regular": 400, "book": 400, "medium": 500,
           "semibold": 600, "demibold": 600, "bold": 700, "extrabold": 800, "heavy": 800, "black": 900}


# ----------------------------------------------------------------------------- timing

def resolve(edl: dict, ov: dict, fps: float):
    """Output start time of an overlay, or None if its anchor was cut out."""
    if "t" in ov and "at" not in ov:
        return float(vc.parse_time(ov["t"]))
    src, at = ov.get("src"), float(ov.get("at", 0))
    for it in vc.layout(edl, fps):
        s = it["seg"]
        if s["src"] == src and s["in"] - 1e-3 <= at < s["in"] + it["dur"]:
            return it["start"] + (at - s["in"])
    return None


def overlay_kind(ov: dict) -> str:
    t = ov.get("type", "text")
    if t in ("sticker", "image", "avatar", "logo"):
        f = str(ov.get("file", "")).lower()
        if f.endswith((".gif", ".webp")) and ov.get("animated", f.endswith(".gif")):
            return "ffmpeg-image"
    if t == "broll":
        return "broll"
    if t == "sfx":
        return "sfx"
    return "html"


def resolved(ws, edl, settings, fps):
    """All overlays with output times. Returns (items, warnings)."""
    items, warns = [], []
    total = vc.total_duration(edl, fps)
    hook_clear = float(settings.get("graphics", {}).get("hook_clear", 0) or 0)
    face = edl.get("face_box")
    for i, ov in enumerate(edl.get("overlays") or []):
        ov.setdefault("id", f"o{i + 1}")
        if ov.get("disabled"):
            continue
        t = resolve(edl, ov, fps)
        if t is None:
            warns.append(f"{ov['id']}: its anchor (src {ov.get('src')} @ {ov.get('at')}) was cut out; overlay skipped")
            continue
        dur = float(ov.get("dur", 1.5))
        if t >= total:
            warns.append(f"{ov['id']}: starts after the end; skipped")
            continue
        dur = min(dur, total - t)
        kind = overlay_kind(ov)
        ov = in_free_area(ov, settings, kind)
        if hook_clear and t < hook_clear and kind != "sfx" and not ov.get("allow_in_hook"):
            warns.append(f"{ov['id']}: appears at {vc.fmt_time(t)}, inside the captions-only hook (first {hook_clear:g}s)")
        if face and kind in ("html", "ffmpeg-image") and ov.get("type") != "html":
            r = approx_rect(ov, settings)
            if r and overlaps(r, face):
                warns.append(f"{ov['id']}: '{ov.get('text', ov.get('file', ''))}' may cover the face "
                             f"(rect {fmt_rect(r)} vs face {fmt_rect(face)})")
        cap = settings.get("captions", {}) or {}
        if (cap.get("burn") and cap.get("enabled", True) and ov.get("type", "text") in ("text", "sticker", "image")
                and kind == "html"):
            r = approx_rect(ov, settings)
            cy = float(cap.get("position_y", 0.7))
            ch = float(cap.get("size", 72)) * 1.4 / float(settings.get("output", {}).get("height", 1920))
            if r and r["y"] < cy + ch and cy - ch < r["y"] + r["h"]:
                warns.append(f"{ov['id']}: sits on the caption line (captions at y={cy:g}); move it (pos/y) "
                             f"or hide captions there")
        if face and kind == "broll" and ov.get("mode", "full") == "pip":
            r = {"x": float(ov.get("x", 0.5)) - float(ov.get("w", 0.4)) / 2, "y": float(ov.get("y", 0.3)) - 0.15,
                 "w": float(ov.get("w", 0.4)), "h": 0.3}
            if overlaps(r, face):
                warns.append(f"{ov['id']}: picture-in-picture B-roll may cover the face")
        items.append({"ov": ov, "t": t, "dur": dur, "kind": kind})
    items.sort(key=lambda x: x["t"])
    return items, warns


def free_area(settings):
    """(x, y, w, h) as fractions of the frame for the part not used by the A-roll panel, or None."""
    fr = settings.get("frame", {}) or {}
    lay = fr.get("layout", "fill")
    if not str(lay).startswith("panel"):
        return None
    out = settings.get("output", {})
    W, H = float(out.get("width", 1920)), float(out.get("height", 1080))
    m = float(fr.get("margin", 0.04)) * min(W, H)
    pw = float(fr.get("panel_width", 0.42)) * W
    fw = W - pw - 3 * m
    fx = (pw + 2 * m) if lay == "panel-left" else m
    return fx / W, m / H, fw / W, (H - 2 * m) / H


def in_free_area(ov, settings, kind):
    """In panel layouts, overlays without an explicit x are centred in the free area (never over the face panel)."""
    fa = free_area(settings)
    if not fa or "x" in ov or kind in ("sfx",) or ov.get("mode") in ("full", "panel"):
        return ov
    if kind == "broll" and ov.get("mode", "full") != "pip":
        return ov
    o = dict(ov)
    o["x"] = round(fa[0] + fa[2] / 2, 4)
    if ov.get("type", "text") == "text":
        o.setdefault("max_w", round(fa[2] * 0.92, 4))
    if kind == "broll":
        o.setdefault("w", round(fa[2] * 0.92, 4))
    return o


def approx_rect(ov, settings):
    x, y = position(ov)
    if ov.get("type") == "text":
        size = float(ov.get("size", settings.get("graphics", {}).get("text_size", 90)))
        out = settings.get("output", {})
        W, H = float(out.get("width", 1080)), float(out.get("height", 1920))
        txt = re.sub(r"[*_]", "", str(ov.get("text", "")))
        lines = txt.split("\n")
        w = min(0.92, max(len(l) for l in lines) * size * 0.55 / W)
        h = len(lines) * size * 1.25 / H
    else:
        w = float(ov.get("w", 0.25))
        out = settings.get("output", {})
        h = w * float(out.get("width", 1080)) / float(out.get("height", 1920))
    return {"x": x - w / 2, "y": y - h / 2, "w": w, "h": h}


def overlaps(a, b) -> bool:
    return not (a["x"] + a["w"] <= b["x"] or b["x"] + b["w"] <= a["x"] or
                a["y"] + a["h"] <= b["y"] or b["y"] + b["h"] <= a["y"])


def fmt_rect(r):
    return f"x{r['x']:.2f} y{r['y']:.2f} w{r['w']:.2f} h{r['h']:.2f}"


def position(ov):
    pos = ov.get("pos")
    if isinstance(pos, str) and pos in POS_PRESETS:
        x, y = POS_PRESETS[pos]
    else:
        x, y = 0.5, 0.25
    return float(ov.get("x", x)), float(ov.get("y", y))


# ----------------------------------------------------------------------------- HTML building

def font_faces(ws: Path) -> str:
    css = []
    fdir = vc.wdir(ws, "fonts")
    for f in sorted(fdir.glob("*")) if fdir.exists() else []:
        if f.suffix.lower() not in (".ttf", ".otf", ".woff", ".woff2"):
            continue
        stem = f.stem
        parts = re.split(r"[-_ ]", stem)
        fam = parts[0]
        style_words = "".join(parts[1:]).lower().replace("italic", "")
        weight = WEIGHTS.get(style_words, 400)
        italic = "italic" if "italic" in stem.lower() else "normal"
        url = f.resolve().as_uri()
        css.append(f"@font-face{{font-family:'{fam}';src:url('{url}');font-weight:{weight};font-style:{italic};}}")
        css.append(f"@font-face{{font-family:'{stem}';src:url('{url}');}}")
    return "\n".join(css)


BASE_CSS = r"""
html,body{margin:0;padding:0;background:transparent;overflow:hidden}
#root{position:absolute;left:0;top:0;width:var(--W);height:var(--H)}
.pos{position:absolute;transform:translate(-50%,-50%);display:flex;justify-content:center;align-items:center}
.anim{animation-fill-mode:both;display:inline-block;will-change:transform}
.txt{font-family:var(--font);font-weight:var(--weight);color:var(--fg);line-height:1.12;text-align:center;
     white-space:pre-wrap;letter-spacing:var(--spacing)}
.txt .hl{color:var(--hl)}
.txt.boxed{background:var(--box);padding:.18em .42em;border-radius:var(--radius)}
.txt.stroke{-webkit-text-stroke:var(--stroke-w) var(--stroke);paint-order:stroke fill}
.txt.shadow{text-shadow:0 .06em .18em rgba(0,0,0,.45)}
.w{display:inline-block;animation-fill-mode:both}
img.media{display:block;width:100%;height:auto}
/* entrances */
@keyframes in-pop{0%{transform:scale(.35);opacity:0}55%{transform:scale(1.1);opacity:1}78%{transform:scale(.96)}100%{transform:scale(1)}}
@keyframes in-zoom{0%{transform:scale(1.6);opacity:0}100%{transform:scale(1);opacity:1}}
@keyframes in-fade{0%{opacity:0}100%{opacity:1}}
@keyframes in-slide-up{0%{transform:translateY(60px);opacity:0}100%{transform:none;opacity:1}}
@keyframes in-slide-down{0%{transform:translateY(-60px);opacity:0}100%{transform:none;opacity:1}}
@keyframes in-slide-left{0%{transform:translateX(120px);opacity:0}100%{transform:none;opacity:1}}
@keyframes in-slide-right{0%{transform:translateX(-120px);opacity:0}100%{transform:none;opacity:1}}
@keyframes in-bounce{0%{transform:translateY(-140px);opacity:0}45%{transform:translateY(0);opacity:1}65%{transform:translateY(-28px)}82%{transform:translateY(0)}92%{transform:translateY(-8px)}100%{transform:none}}
@keyframes in-wipe{0%{clip-path:inset(0 100% 0 0)}100%{clip-path:inset(0 0 0 0)}}
@keyframes in-spin{0%{transform:rotate(-200deg) scale(.2);opacity:0}100%{transform:none;opacity:1}}
@keyframes in-word{0%{transform:translateY(.4em) scale(.85);opacity:0}100%{transform:none;opacity:1}}
/* exits */
@keyframes out-fade{0%{opacity:1}100%{opacity:0}}
@keyframes out-pop{0%{transform:scale(1);opacity:1}100%{transform:scale(.3);opacity:0}}
@keyframes out-slide-down{0%{transform:none;opacity:1}100%{transform:translateY(60px);opacity:0}}
@keyframes out-zoom{0%{transform:scale(1);opacity:1}100%{transform:scale(1.5);opacity:0}}
/* idle loops (while on screen) */
@keyframes idle-float{0%,100%{transform:translateY(0)}50%{transform:translateY(-12px)}}
@keyframes idle-wiggle{0%,100%{transform:rotate(-4deg)}50%{transform:rotate(4deg)}}
@keyframes idle-pulse{0%,100%{transform:scale(1)}50%{transform:scale(1.06)}}
@keyframes idle-shake{0%,100%{transform:translateX(0)}25%{transform:translateX(-5px)}75%{transform:translateX(5px)}}
"""


def markup(text: str, case: str | None) -> str:
    """*word* -> highlighted span. Escapes HTML."""
    if case == "lower":
        text = text.lower()
    elif case == "upper":
        text = text.upper()
    out, parts = [], re.split(r"(\*[^*]+\*)", text)
    for p in parts:
        if p.startswith("*") and p.endswith("*") and len(p) > 2:
            out.append(f"<span class='hl'>{htmllib.escape(p[1:-1])}</span>")
        else:
            out.append(htmllib.escape(p))
    return "".join(out)


def words_markup(text: str, case, stagger: float, start: float, dur_in: float) -> str:
    if case == "lower":
        text = text.lower()
    elif case == "upper":
        text = text.upper()
    toks = re.findall(r"\*[^*]+\*|\S+|\n", text)
    out, k = [], 0
    for tok in toks:
        if tok == "\n":
            out.append("<br>")
            continue
        hl = tok.startswith("*") and tok.endswith("*") and len(tok) > 2
        word = htmllib.escape(tok[1:-1] if hl else tok)
        delay = start + k * stagger
        cls = "w hl" if hl else "w"
        out.append(f"<span class='{cls}' style='animation:in-word {dur_in}s cubic-bezier(.2,.9,.3,1.2) {delay}s both'>{word}</span> ")
        k += 1
    return "".join(out)


def anim_css(ov: dict, dur: float) -> str:
    a_in = ov.get("anim", "pop")
    a_out = ov.get("out", "fade")
    t_in = float(ov.get("in_dur", 0.32 if a_in != "fade" else 0.2))
    t_out = float(ov.get("out_dur", 0.18))
    idle = ov.get("idle")
    anims = []
    if a_in not in (None, "none", "words", "typewriter"):
        ease = "cubic-bezier(.2,.9,.3,1.15)" if a_in in ("pop", "bounce", "spin") else "cubic-bezier(.2,.8,.2,1)"
        anims.append(f"in-{a_in} {t_in}s {ease} 0s both")
    if idle:
        anims.append(f"idle-{idle} {float(ov.get('idle_period', 1.6))}s ease-in-out {t_in}s infinite")
    if a_out not in (None, "none") and dur > t_in + t_out:
        anims.append(f"out-{a_out} {t_out}s ease-in {max(0.0, dur - t_out):.3f}s forwards")
    return ("animation:" + ",".join(anims) + ";") if anims else ""


def build_html(ws: Path, ov: dict, settings: dict, W: int, H: int, dur: float) -> str:
    brand = settings.get("brand", {}) or {}
    g = settings.get("graphics", {}) or {}
    colors = brand.get("colors", {}) or {}
    st = dict(g.get("text", {}) or {})
    st.update(ov.get("style", {}) or {})
    font = st.get("font") or brand.get("font") or g.get("font") or "Inter"
    vars_ = {
        "--W": f"{W}px", "--H": f"{H}px",
        "--primary": colors.get("primary", "#FF3B30"), "--secondary": colors.get("secondary", "#2F5BFF"),
        "--accent": colors.get("accent", "#FFB800"), "--text": colors.get("text", "#FFFFFF"),
        "--dark": colors.get("dark", "#111111"),
        "--font": f"'{font}', 'Inter', 'Montserrat', 'Arial Black', 'Helvetica Neue', Arial, sans-serif",
        "--weight": str(st.get("weight", brand.get("font_weight", 800))),
        "--fg": st.get("color", "var(--text)"), "--hl": st.get("highlight", "var(--primary)"),
        "--box": st.get("box", "var(--primary)"), "--radius": f"{st.get('radius', 18)}px",
        "--stroke": st.get("stroke", "#000"), "--stroke-w": f"{st.get('stroke_width', 0)}px",
        "--spacing": f"{st.get('spacing', -0.01)}em",
    }
    root_vars = ";".join(f"{k}:{v}" for k, v in vars_.items())
    x, y = position(ov)
    typ = ov.get("type", "text")
    rot = float(ov.get("rotate", 0))
    a_css = anim_css(ov, dur)
    pos_style = f"left:{x * 100:.3f}%;top:{y * 100:.3f}%;"
    inner = ""
    if typ == "text":
        size = float(ov.get("size", st.get("size", g.get("text_size", 96))))
        case = ov.get("case", st.get("case", brand.get("case")))
        maxw = float(ov.get("max_w", 0.88)) * W
        classes = ["txt"]
        if st.get("box") or ov.get("box"):
            classes.append("boxed")
            if ov.get("box"):
                vars_["--box"] = ov["box"] if ov["box"] is not True else "var(--primary)"
        if float(st.get("stroke_width", 0)) > 0:
            classes.append("stroke")
        if st.get("shadow", True):
            classes.append("shadow")
        if ov.get("anim") == "words":
            body = words_markup(str(ov.get("text", "")), case, float(ov.get("stagger", 0.12)), 0.0,
                                float(ov.get("in_dur", 0.25)))
        elif ov.get("anim") == "typewriter":
            txt = str(ov.get("text", ""))
            cps = float(ov.get("cps", 22))
            body = "".join(f"<span style='animation:in-fade .01s linear {i / cps:.3f}s both'>{htmllib.escape(c)}</span>"
                           for i, c in enumerate(txt))
        else:
            body = markup(str(ov.get("text", "")), case)
        box_override = f"--box:{vars_['--box']};" if "boxed" in classes else ""
        inner = (f"<div class='{' '.join(classes)}' style='font-size:{size}px;max-width:{maxw:.0f}px;{box_override}"
                 f"transform:rotate({rot}deg)'>{body}</div>")
    elif typ == "sticker" and not ov.get("file"):
        # emoji / text sticker, e.g. {"type":"sticker","text":"🔥"}
        size = float(ov.get("size", 0.16 * min(W, H) * 1.6))
        inner = (f"<div class='emoji' style='font-size:{size:.0f}px;line-height:1;transform:rotate({rot}deg);"
                 f"filter:drop-shadow(0 10px 22px rgba(0,0,0,.35))'>{htmllib.escape(str(ov.get('text', '⭐')))}</div>")
    elif typ in ("sticker", "image", "avatar", "logo"):
        f = vc.find_asset(ws, ov.get("file", ""), {"sticker": "stickers", "avatar": "avatars", "logo": "logos"}.get(typ))
        if not f:
            raise FileNotFoundError(f"overlay {ov.get('id')}: file not found: {ov.get('file')}")
        w = float(ov.get("w", 0.28)) * W
        radius = ov.get("radius", 0)
        shadow = "filter:drop-shadow(0 10px 22px rgba(0,0,0,.35));" if ov.get("shadow", typ != "logo") else ""
        inner = (f"<div style='width:{w:.0f}px;transform:rotate({rot}deg);{shadow}'>"
                 f"<img class='media' style='border-radius:{radius}px' src='{f.resolve().as_uri()}'></div>")
    elif typ == "html":
        src = ov.get("html", "")
        if ov.get("file"):
            fp = vc.find_asset(ws, ov["file"])
            if not fp:
                raise FileNotFoundError(f"overlay {ov.get('id')}: html file not found: {ov['file']}")
            src = fp.read_text(encoding="utf-8")
        if ov.get("fullscreen", True) and "x" not in ov and "pos" not in ov:
            pos_style = "left:50%;top:50%;width:var(--W);height:var(--H);"
        inner = src
    extra_css = ov.get("css", "")
    return f"""<!doctype html><html><head><meta charset="utf-8"><style>
{font_faces(ws)}
:root{{{root_vars}}}
{BASE_CSS}
{extra_css}
</style></head><body><div id="root"><div class="pos" style="{pos_style}"><div class="anim" style="{a_css}">{inner}</div></div></div>
<script>window.__dur={dur};</script></body></html>"""


# ----------------------------------------------------------------------------- rendering

def launch_options():
    """Candidate Chromium launch settings, best first: configured path, Playwright's own browser,
    then an installed Chrome / Edge / Chromium."""
    import glob
    import platform
    cands = []
    exe = vc.load_config().get("chromium_path")
    if exe:
        cands.append({"executable_path": exe})
    cands.append({})
    paths = []
    for name in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "chrome", "msedge"):
        p = shutil.which(name)
        if p:
            paths.append(p)
    sysname = platform.system()
    if sysname == "Darwin":
        paths += ["/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
                  "/Applications/Chromium.app/Contents/MacOS/Chromium",
                  "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"]
    elif sysname == "Windows":
        for base in (os.environ.get("PROGRAMFILES", ""), os.environ.get("PROGRAMFILES(X86)", ""),
                     os.environ.get("LOCALAPPDATA", "")):
            if base:
                paths += [os.path.join(base, "Google", "Chrome", "Application", "chrome.exe"),
                          os.path.join(base, "Microsoft", "Edge", "Application", "msedge.exe")]
    paths += sorted(glob.glob("/opt/pw-browsers/chromium*/chrome-linux*/chrome")) + ["/opt/pw-browsers/chromium"]
    for p in paths:
        if p and os.path.isfile(p) and {"executable_path": p} not in cands:
            cands.append({"executable_path": p, "args": ["--no-sandbox"]} if sysname == "Linux" else {"executable_path": p})
    return cands


SEEK_JS = """(t) => { for (const a of document.getAnimations()) { a.pause(); a.currentTime = t * 1000; }
  if (window.__seek) window.__seek(t); return true; }"""
BBOX_JS = """() => { let x0=1e9,y0=1e9,x1=-1e9,y1=-1e9;
  for (const el of document.querySelectorAll('#root *')) { const r = el.getBoundingClientRect();
    if (r.width < 1 || r.height < 1) continue; x0=Math.min(x0,r.left); y0=Math.min(y0,r.top);
    x1=Math.max(x1,r.right); y1=Math.max(y1,r.bottom); }
  return x1 > x0 ? [x0,y0,x1,y1] : null; }"""


class Renderer:
    def __init__(self, W, H):
        self.W, self.H = W, H
        self._pw = self._browser = self._page = None

    def __enter__(self):
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            vc.die("graphics need Playwright: pip install playwright && python -m playwright install chromium")
        self._pw = sync_playwright().start()
        err = None
        for opts in launch_options():
            try:
                self._browser = self._pw.chromium.launch(**opts)
                break
            except Exception as e:  # try the next candidate
                err = err or e
        if not self._browser:
            self._pw.stop()
            vc.die(f"could not start Chromium for graphics ({str(err).splitlines()[0]}).\n"
                   "Fix: python -m playwright install chromium   (or install Google Chrome, or set chromium_path "
                   "with setup_check.py --set chromium_path=/path/to/chrome)")
        self._page = self._browser.new_page(viewport={"width": self.W, "height": self.H}, device_scale_factor=1)
        return self

    def __exit__(self, *a):
        try:
            self._browser.close()
            self._pw.stop()
        except Exception:
            pass

    def render(self, html: str, html_path: Path, out: Path, dur: float, fps: float):
        html_path.write_text(html, encoding="utf-8")
        page = self._page
        page.goto(html_path.resolve().as_uri())
        page.evaluate("() => document.fonts.ready")
        page.wait_for_function("() => Array.from(document.images).every(i => i.complete)", timeout=15000)
        n = max(1, round(dur * fps))
        # bounding box over the whole animation (so the clip is as small as possible)
        box = None
        for frac in (0.0, 0.1, 0.25, 0.5, 0.75, 0.9, 0.99):
            page.evaluate(SEEK_JS, dur * frac)
            b = page.evaluate(BBOX_JS)
            if b:
                box = b if box is None else [min(box[0], b[0]), min(box[1], b[1]), max(box[2], b[2]), max(box[3], b[3])]
        if box is None:
            box = [0, 0, self.W, self.H]
        pad = 0.08 * max(box[2] - box[0], box[3] - box[1]) + 12
        x0 = max(0, int(box[0] - pad)) // 2 * 2
        y0 = max(0, int(box[1] - pad)) // 2 * 2
        x1 = min(self.W, int(box[2] + pad + 1))
        y1 = min(self.H, int(box[3] + pad + 1))
        w = max(2, (x1 - x0) // 2 * 2)
        h = max(2, (y1 - y0) // 2 * 2)
        clip = {"x": x0, "y": y0, "width": w, "height": h}
        tmp = out.with_suffix(".part.mov")
        proc = subprocess.Popen([vc.ffmpeg_bin(), "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
                                 "-f", "image2pipe", "-framerate", f"{fps}", "-c:v", "png", "-i", "-",
                                 "-c:v", "png", "-pix_fmt", "rgba", str(tmp)], stdin=subprocess.PIPE)
        for i in range(n):
            page.evaluate(SEEK_JS, i / fps)
            proc.stdin.write(page.screenshot(clip=clip, omit_background=True, type="png"))
        proc.stdin.close()
        if proc.wait() != 0:
            vc.die(f"encoding overlay {out.name} failed")
        tmp.replace(out)
        meta = {"x": x0, "y": y0, "w": w, "h": h, "frames": n}
        vc.save_json(out.with_suffix(".json"), meta)
        return meta

    def still(self, html: str, html_path: Path, t: float, out_png: Path):
        html_path.write_text(html, encoding="utf-8")
        self._page.goto(html_path.resolve().as_uri())
        self._page.evaluate("() => document.fonts.ready")
        self._page.evaluate(SEEK_JS, t)
        self._page.screenshot(path=str(out_png), omit_background=False)


def ensure_clips(ws: Path, proj: Path, edl: dict, settings: dict, items: list, fps: float) -> dict:
    """Render (or reuse) the transparent clip of every HTML overlay. Returns {overlay id: (path, meta)}."""
    W, H = int(settings["output"]["width"]), int(settings["output"]["height"])
    gdir = proj / "cache" / "graphics"
    gdir.mkdir(parents=True, exist_ok=True)
    jobs, out = [], {}
    for it in items:
        if it["kind"] != "html":
            continue
        ov = it["ov"]
        html = build_html(ws, ov, settings, W, H, it["dur"])
        key = vc.file_hash(TEMPLATE_VERSION, html, W, H, fps, round(it["dur"], 3))
        mov = gdir / f"ov_{key}.mov"
        if mov.exists() and mov.with_suffix(".json").exists():
            out[ov["id"]] = (mov, vc.load_json(mov.with_suffix(".json")))
        else:
            jobs.append((ov, html, mov, it["dur"]))
    if jobs:
        print(f"graphics: rendering {len(jobs)} overlay(s) ...", flush=True)
        with Renderer(W, H) as r:
            for ov, html, mov, dur in jobs:
                meta = r.render(html, gdir / f"{mov.stem}.html", mov, dur, fps)
                out[ov["id"]] = (mov, meta)
                print(f"  {ov['id']} ({ov.get('type', 'text')}: {str(ov.get('text', ov.get('file', 'html')))[:30]}) "
                      f"{meta['w']}x{meta['h']}", flush=True)
    return out


# ----------------------------------------------------------------------------- CLI

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--root")
    ap.add_argument("--project")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list")
    sub.add_parser("build")
    p = sub.add_parser("preview")
    p.add_argument("--id", required=True)
    p.add_argument("--at", type=float, help="seconds into the overlay (default: middle)")
    a = ap.parse_args()
    ws = vc.find_workspace(a.root)
    proj = vc.resolve_project(ws, a.project)
    edl = vc.load_json(proj / "edit.json")
    st = vc.effective_settings(ws, edl)
    fps = vc.out_fps(ws, edl, st)
    items, warns = resolved(ws, edl, st, fps)
    if a.cmd == "list":
        for it in items:
            ov = it["ov"]
            label = ov.get("text") or ov.get("file") or ("html" if ov.get("html") else "")
            print(f"{ov['id']:5s} {vc.fmt_time(it['t'])}-{vc.fmt_time(it['t'] + it['dur'])}  {ov.get('type', 'text'):8s} "
                  f"{it['kind']:12s} {str(label)[:50]}" + (f"  sfx={ov['sfx']}" if ov.get("sfx") else ""))
        for w in warns:
            print("WARNING:", w)
        if not items:
            print("no overlays")
    elif a.cmd == "build":
        ensure_clips(ws, proj, edl, st, items, fps)
        for w in warns:
            print("WARNING:", w)
    elif a.cmd == "preview":
        it = next((x for x in items if x["ov"]["id"] == a.id), None)
        if not it:
            vc.die(f"no active overlay {a.id}")
        W, H = int(st["output"]["width"]), int(st["output"]["height"])
        html = build_html(ws, it["ov"], st, W, H, it["dur"])
        d = proj / "inspect"
        d.mkdir(exist_ok=True)
        png = d / f"overlay_{a.id}.png"
        with Renderer(W, H) as r:
            r.still(html.replace("background:transparent", "background:#333"), d / f"overlay_{a.id}.html",
                    a.at if a.at is not None else it["dur"] / 2, png)
        print(f"preview: {png}  (on grey; at output {vc.fmt_time(it['t'])})")


if __name__ == "__main__":
    main()
