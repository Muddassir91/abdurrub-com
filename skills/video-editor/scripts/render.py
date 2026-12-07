#!/usr/bin/env python3
"""Render edit.json -> Projects/<P>/versions/vN.mp4 (+ .srt, QA contact sheet). Never overwrites.
Nothing goes to Exports/ until the user approves (project.py approve).

  python render.py --project NAME [--draft] [--note "what changed"] [--no-qa]

Pipeline
  1. A-roll segments -> cache (exact frame counts; reused across versions; layout: fill / fit-blur / panel-*)
  2. concat
  3. composite: B-roll -> GIF stickers -> HTML graphics (text, stickers, motion graphics) -> captions
  4. audio: voice clean chain -> + SFX -> + music (hook boost, cues, ducking) -> loudness
  5. QA contact sheet(s) with the face box drawn, for checking overlaps
"""
import argparse
import concurrent.futures as cf
import os
import shutil
import sys
import time
from fractions import Fraction
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import vecommon as vc  # noqa: E402
import graphics as gx  # noqa: E402


# ----------------------------------------------------------------------------- captions

def ass_color(hex_color: str, alpha: int = 0) -> str:
    h = (hex_color or "#FFFFFF").lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    r, g, b = h[0:2], h[2:4], h[4:6]
    return f"&H{alpha:02X}{b}{g}{r}".upper()


def _clean(t: str) -> str:
    return t.replace("\\", "").replace("{", "(").replace("}", ")")


def build_ass(chunks: list, cap: dict, W: int, H: int) -> str:
    font = cap.get("font", "Arial")
    size = int(cap.get("size", 72))
    bold = -1 if cap.get("bold", True) else 0
    box = bool(cap.get("box"))
    border_style = 3 if box else 1
    back = ass_color(cap.get("box_color", "#000000"), 0x40) if box else "&H80000000"
    margin = int(W * 0.08)
    head = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {W}
PlayResY: {H}
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Cap,{font},{size},{ass_color(cap.get('color', '#FFFFFF'))},&H00FFFFFF,{ass_color(cap.get('outline_color', '#000000'))},{back},{bold},0,0,0,100,100,{cap.get('spacing', 0)},0,{border_style},{cap.get('outline', 5)},{cap.get('shadow', 0)},5,{margin},{margin},0,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    base_col = "&H" + ass_color(cap.get("color", "#FFFFFF"))[4:] + "&"
    hi = cap.get("highlight")
    hi_col = ("&H" + ass_color(hi)[4:] + "&") if hi else None
    case = "upper" if cap.get("uppercase") else cap.get("case")
    anim = cap.get("animation", "none")
    kws = cap.get("keywords") or []
    if isinstance(kws, str):
        kws = kws.split(",")
    keywords = {vc.norm_word(k) for k in kws if k.strip()}
    kw_col = ("&H" + ass_color(cap.get("keyword_color") or hi or "#FFE14D")[4:] + "&")
    x = int(W * float(cap.get("x", 0.5)))
    lines = []

    def fmt_word(w):
        w = w.upper() if case == "upper" else (w.lower() if case == "lower" else w)
        return _clean(w)

    for c in chunks:
        py = float(cap.get("position_y", 0.7))
        o = vc.override_for(c["words"][0], cap.get("overrides"), "position_y")
        if o:
            py = float(o["position_y"])
        pos = f"\\an5\\pos({x},{int(H * py)})"
        words = [fmt_word(w["w"]) for w in c["words"]]
        is_kw = [vc.norm_word(w["w"]) in keywords for w in c["words"]]
        base_words = [f"{{\\c{kw_col}}}{w}{{\\c{base_col}}}" if k else w for w, k in zip(words, is_kw)]
        if hi_col and len(words) > 1 and cap.get("word_highlight", True):
            for k, w in enumerate(c["words"]):
                s = c["s"] if k == 0 else w["s"]
                e = c["words"][k + 1]["s"] if k + 1 < len(c["words"]) else c["e"]
                if e - s < 0.02:
                    continue
                txt = " ".join((f"{{\\c{hi_col}}}{x_}{{\\c{base_col}}}" if j == k else base_words[j])
                               for j, x_ in enumerate(words))
                fx = "\\fscx85\\fscy85\\t(0,90,\\fscx100\\fscy100)" if (anim == "pop" and k == 0) else ""
                lines.append(f"Dialogue: 0,{vc.ass_time(s)},{vc.ass_time(e)},Cap,,0,0,0,,{{{pos}{fx}}}{txt}")
        else:
            fx = "\\fscx85\\fscy85\\t(0,90,\\fscx100\\fscy100)" if anim == "pop" else (
                "\\fad(80,0)" if anim == "fade" else "")
            lines.append(f"Dialogue: 0,{vc.ass_time(c['s'])},{vc.ass_time(c['e'])},Cap,,0,0,0,,{{{pos}{fx}}}{' '.join(base_words)}")
    return head + "\n".join(lines) + "\n"


def build_srt(chunks: list) -> str:
    return "\n".join(f"{i}\n{vc.srt_time(c['s'])} --> {vc.srt_time(c['e'])}\n{c['text']}\n" for i, c in enumerate(chunks, 1))


def captions_for(ws: Path, proj: Path, edl: dict, settings: dict, fps: float):
    words = vc.output_words(edl, vc.load_words(proj, ws, edl), fps)
    cap = settings.get("captions", {})
    return vc.caption_chunks(words, cap), vc.srt_chunks(words, cap), words


# ----------------------------------------------------------------------------- A-roll segments

def fps_str(fps: float) -> str:
    fr = Fraction(fps).limit_denominator(1001)
    return f"{fr.numerator}/{fr.denominator}"


def panel_geom(frame: dict, W: int, H: int):
    """Rect (x, y, w, h) of the A-roll panel and of the free area, for panel layouts."""
    m = int(float(frame.get("margin", 0.04)) * min(W, H))
    pw = int(float(frame.get("panel_width", 0.42)) * W) // 2 * 2
    ph = (H - 2 * m) // 2 * 2
    if frame.get("layout") == "panel-left":
        panel = (m, m, pw, ph)
        free = (pw + 2 * m, m, W - pw - 3 * m, ph)
    else:
        panel = (W - m - pw, m, pw, ph)
        free = (m, m, W - pw - 3 * m, ph)
    return panel, free


def seg_graph(seg: dict, W: int, H: int, fps: float, frame: dict, bg_idx) -> str:
    """filter_complex producing [v] from input 0 (and bg image input bg_idx)."""
    layout = frame.get("layout", "fill")
    z = float(seg.get("zoom", 1.0))
    cx, cy = float(seg.get("cx", 0.5)), float(seg.get("cy", 0.5))
    zoom = (f"crop=trunc(iw/{z}/2)*2:trunc(ih/{z}/2)*2:(iw-iw/{z})*{cx}:(ih-ih/{z})*{cy}," if z > 1.001 else "")
    flip = "hflip," if seg.get("flip") else ""
    tail = f"setsar=1,fps={fps_str(fps)},format=yuv420p"
    if layout == "fill":
        px, py = float(seg.get("crop_x", 0.5)), float(seg.get("crop_y", 0.5))
        f = (f"[0:v]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H}:(iw-{W})*{px}:(ih-{H})*{py},"
             + (f"{zoom}scale={W}:{H}," if zoom else "") + flip + tail + "[v]")
        return f
    if layout == "fit-blur":
        return (f"[0:v]{zoom}{flip}split=2[a][b];[a]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},"
                f"boxblur=40:4,eq=brightness=-0.08[bg];[b]scale={W}:{H}:force_original_aspect_ratio=decrease[fg];"
                f"[bg][fg]overlay=({W}-w)/2:({H}-h)/2,{tail}[v]")
    # panel-right / panel-left: A-roll unzoomed-fit in a fixed panel, rest is background
    (x, y, pw, ph), _ = panel_geom(frame, W, H)
    bg = frame.get("bg", "#111111").lstrip("#")
    fit = f"scale={pw}:{ph}:force_original_aspect_ratio=increase,crop={pw}:{ph}" if frame.get("panel_fill", True) \
        else f"scale={pw}:{ph}:force_original_aspect_ratio=decrease"
    if bg_idx is not None:
        return (f"[{bg_idx}:v]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},setsar=1[bg];"
                f"[0:v]{zoom}{flip}{fit}[fg];[bg][fg]overlay={x}+({pw}-w)/2:{y}+({ph}-h)/2:shortest=1,{tail}[v]")
    return (f"[0:v]{zoom}{flip}{fit},pad={W}:{H}:{x}+({pw}-iw)/2:{y}+({ph}-ih)/2:color=0x{bg},{tail}[v]")


def encode_segment(job):
    seg, src, info, out, W, H, fps, q, fade, frame, ws = job
    dur = vc.seg_dur(seg, fps)
    frames = max(1, round(dur * fps))
    fd = min(fade, dur / 4)
    args = ["-ss", f"{seg['in']:.4f}", "-t", f"{dur + 0.5:.4f}", "-i", str(src)]
    idx = 1
    bg_idx = None
    bgp = vc.find_asset(ws, frame.get("bg_image")) if frame.get("bg_image") else None
    if bgp:
        args += ["-loop", "1", "-t", f"{dur + 0.5:.4f}", "-i", str(bgp)]
        bg_idx = idx
        idx += 1
    a_idx = 0
    if not info["has_audio"]:
        args += ["-f", "lavfi", "-t", f"{dur:.4f}", "-i", "anullsrc=r=48000:cl=stereo"]
        a_idx = idx
    af = f"aresample=48000,aformat=channel_layouts=stereo,apad,atrim=0:{dur:.5f},asetpts=N/SR/TB"
    if seg.get("volume_db"):
        af += f",volume={seg['volume_db']}dB"
    if fd > 0.001:
        af += f",afade=t=in:d={fd:.4f},afade=t=out:st={dur - fd:.4f}:d={fd:.4f}"
    graph = seg_graph(seg, W, H, fps, frame, bg_idx) + f";[{a_idx}:a:0]{af}[a]"
    args += ["-filter_complex", graph, "-map", "[v]", "-map", "[a]", "-frames:v", str(frames),
             "-c:v", "libx264", "-preset", q["preset"], "-crf", str(q["crf"]), "-g", str(int(fps * 2)),
             "-c:a", "pcm_s16le", "-ar", "48000", "-ac", "2", str(out) + ".part.mkv"]
    vc.ff(args)
    os.replace(str(out) + ".part.mkv", out)
    return out


# ----------------------------------------------------------------------------- audio helpers

def voice_chain(v: dict) -> str:
    if not v or not v.get("clean", False):
        return ""
    f = [f"highpass=f={v.get('highpass', 80)}"]
    if v.get("denoise", 10):
        f.append(f"afftdn=nr={v.get('denoise', 10)}:nf=-42:tn=1")
    if v.get("mud_cut_db", -3):
        f.append(f"equalizer=f={v.get('mud_hz', 250)}:t=q:w=1.0:g={v.get('mud_cut_db', -3)}")
    if v.get("presence_db", 3):
        f.append(f"equalizer=f={v.get('presence_hz', 3500)}:t=q:w=1.2:g={v.get('presence_db', 3)}")
    if v.get("deess", True):
        f.append("deesser=i=0.35:m=0.5:f=0.5")
    if v.get("compress", True):
        f.append("acompressor=threshold=-21dB:ratio=3:attack=6:release=90:makeup=2")
    return ",".join(f) + ","


def music_gain_expr(music: dict, aud: dict, cues_out: list) -> str:
    base = float(music.get("db", aud.get("music_db", -24)))
    terms = [f"{base}"]
    hb = music.get("hook_boost", aud.get("music_hook_boost"))
    if hb:
        terms.append(f"{float(hb.get('db', 4))}*lt(t,{float(hb.get('seconds', 5))})")
    for c in cues_out:
        terms.append(f"{float(c['db'])}*between(t,{c['t']:.3f},{c['t'] + c['dur']:.3f})")
    return "+".join(terms)


# ----------------------------------------------------------------------------- QA sheet

def qa_sheets(video: Path, vdir: Path, n: int, dur: float, W: int, H: int, face):
    step = 1.0 if dur <= 150 else max(2.0, round(dur / 120))
    tw = 180 if H > W else 320
    cols = 8 if H > W else 6
    rows = 4 if H > W else 6
    vf = f"fps=1/{step}"
    if face:
        vf += (f",drawbox=x=iw*{face['x']}:y=ih*{face['y']}:w=iw*{face['w']}:h=ih*{face['h']}"
               f":color=red@0.8:t=12")
    vf += f",scale={tw}:-2,tile={cols}x{rows}:padding=4:color=white"
    for old in vdir.glob(f"v{n}_qa_*.jpg"):
        old.unlink()
    vc.ff(["-i", str(video), "-vf", vf, "-q:v", "4", str(vdir / f"v{n}_qa_%02d.jpg")])
    sheets = sorted(p.name for p in vdir.glob(f"v{n}_qa_*.jpg"))
    return {"qa": sheets, "qa_step": step, "qa_per_sheet": cols * rows}


def make_extras(video: Path, vdir: Path, n: int, dur: float, H: int, W: int):
    thumbs = int(min(240, max(12, dur / max(0.5, dur / 240))))
    th = 90
    tw = int(round(th * W / H / 2)) * 2
    film = vdir / f"v{n}.filmstrip.jpg"
    vc.ff(["-i", str(video), "-vf", f"fps={thumbs}/{max(dur, 0.1):.3f},scale={tw}:{th},tile={thumbs}x1",
           "-frames:v", "1", "-q:v", "5", str(film)])
    wave = vdir / f"v{n}.wave.png"
    vc.ff(["-i", str(video), "-filter_complex", "aformat=channel_layouts=mono,showwavespic=s=4000x120:colors=#9aa4b2",
           "-frames:v", "1", str(wave)])
    return {"filmstrip": film.name, "thumbs": thumbs, "thumb_w": tw, "thumb_h": th, "wave": wave.name}


# ----------------------------------------------------------------------------- main

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root")
    ap.add_argument("--project")
    ap.add_argument("--draft", action="store_true", help="fast low-quality encode for checking")
    ap.add_argument("--note", default="", help="short summary of what changed in this version")
    ap.add_argument("--no-extras", action="store_true")
    ap.add_argument("--no-qa", action="store_true")
    a = ap.parse_args()

    t0 = time.time()
    ws = vc.find_workspace(a.root)
    proj = vc.resolve_project(ws, a.project)
    edl = vc.load_json(proj / "edit.json")
    if not edl.get("segments"):
        vc.die("edit.json has no segments")
    st = vc.effective_settings(ws, edl)
    out = st["output"]
    W, H = int(out["width"]), int(out["height"])
    fps = vc.out_fps(ws, edl, st)
    q = {"crf": 30 if a.draft else int(out.get("crf", 20)),
         "preset": "ultrafast" if a.draft else out.get("preset", "medium")}
    fade = float(st.get("audio", {}).get("fade_ms", 12)) / 1000.0
    frame = st.get("frame", {}) or {}

    # ---- 1. A-roll segments
    infos, jobs, files = {}, [], []
    cache = proj / "cache"
    cache.mkdir(exist_ok=True)
    for seg in edl["segments"]:
        if seg["src"] not in edl["sources"]:
            vc.die(f"segment {seg.get('id')} uses unknown source '{seg['src']}'")
        sp = vc.src_path(ws, edl, seg["src"])
        if seg["src"] not in infos:
            infos[seg["src"]] = vc.probe(sp)
        info = infos[seg["src"]]
        if seg["out"] <= seg["in"]:
            vc.die(f"segment {seg.get('id')}: out <= in")
        if seg["in"] > info["duration"]:
            vc.die(f"segment {seg.get('id')}: in {seg['in']} beyond source length {info['duration']:.2f}")
        s_ = sp.stat()
        key = vc.file_hash(sp.resolve(), s_.st_size, int(s_.st_mtime), seg["in"], vc.seg_dur(seg, fps),
                           seg.get("zoom", 1), seg.get("cx"), seg.get("cy"), seg.get("crop_x"), seg.get("crop_y"),
                           seg.get("flip"), seg.get("volume_db"), W, H, fps, q["crf"], q["preset"], fade,
                           sorted(frame.items()), "v3")
        f = cache / f"seg_{key}.mkv"
        files.append(f)
        if not f.exists():
            jobs.append((seg, sp, info, f, W, H, fps, q, fade, frame, ws))
    print(f"segments: {len(files)}  (encoding {len(jobs)}, re-using {len(files) - len(jobs)} cached)", flush=True)
    workers = max(1, min(4, (os.cpu_count() or 4) // 3))
    with cf.ThreadPoolExecutor(workers) as ex:
        for i, _ in enumerate(ex.map(encode_segment, jobs), 1):
            if i % 10 == 0 or i == len(jobs):
                print(f"  encoded {i}/{len(jobs)}", flush=True)

    rdir = proj / "render"
    shutil.rmtree(rdir, ignore_errors=True)
    rdir.mkdir(parents=True, exist_ok=True)
    (rdir / "list.txt").write_text("".join("file '" + f.resolve().as_posix().replace("'", "'\\''") + "'\n"
                                           for f in files), encoding="utf-8")
    vc.ff(["-f", "concat", "-safe", "0", "-i", "list.txt", "-c", "copy", "joined.mkv"], cwd=rdir)
    T = vc.total_duration(edl, fps)

    # ---- 2. overlays
    items, warns = gx.resolved(ws, edl, st, fps)
    clips = gx.ensure_clips(ws, proj, edl, st, items, fps) if any(i["kind"] == "html" for i in items) else {}
    inputs = ["-i", "joined.mkv"]
    n_in = 1
    fc, vlabel = [], "0:v"
    sfx_events = []  # (t, file, db)
    sfxset = st.get("sfx", {}) or {}
    sfx_db_default = float(sfxset.get("db", -8))

    def add_sfx(t, ref, db=None):
        if not ref:
            return
        p = vc.find_asset(ws, ref, "sfx")
        if not p:
            warns.append(f"sfx '{ref}' not found in Assets/SFX")
            return
        t = max(0.0, t)
        if any(q == p and abs(t0_ - t) < 0.15 for t0_, q, _ in sfx_events):
            return  # same sound already playing here
        sfx_events.append((t, p, sfx_db_default if db is None else float(db)))

    broll_audio = []
    _, free = panel_geom(frame, W, H) if frame.get("layout", "fill").startswith("panel") else (None, (0, 0, W, H))
    for k, it in enumerate(items):
        ov, t, d, kind = it["ov"], it["t"], it["dur"], it["kind"]
        if kind == "sfx":
            add_sfx(t, ov.get("file") or ov.get("sfx"), ov.get("db"))
            continue
        auto = {"html": sfxset.get("on_text") if ov.get("type") == "text" else sfxset.get("on_sticker"),
                "ffmpeg-image": sfxset.get("on_sticker"), "broll": sfxset.get("on_broll")}.get(kind)
        if ov.get("type") == "html":
            auto = sfxset.get("on_graphic", sfxset.get("on_text"))
        sfx = ov.get("sfx", auto)
        if sfx:
            add_sfx(t, sfx, ov.get("sfx_db"))
        lbl = f"v{k}"
        if kind == "broll":
            p = vc.find_asset(ws, ov.get("file", ""), "broll")
            if not p:
                warns.append(f"{ov['id']}: b-roll file not found: {ov.get('file')}")
                continue
            is_img = p.suffix.lower() in vc.IMAGE_EXT
            if is_img:
                inputs += ["-loop", "1", "-framerate", fps_str(fps), "-t", f"{d:.3f}", "-i", str(p)]
            else:
                inputs += ["-ss", f"{float(ov.get('from', 0)):.3f}", "-t", f"{d:.3f}", "-i", str(p)]
                if ov.get("audio_db") is not None and vc.probe(p)["has_audio"]:
                    broll_audio.append((n_in, t, float(ov["audio_db"])))
            mode = ov.get("mode", "full")
            if mode == "full":
                bx, by, bw, bh = 0, 0, W, H
            elif mode == "panel":
                bx, by, bw, bh = free
            else:  # pip
                bw = int(float(ov.get("w", 0.6)) * W) // 2 * 2
                bh = int(bw * float(ov.get("aspect", 0.5625))) // 2 * 2  # h/w, default 16:9 clip
                if ov.get("h"):
                    bh = int(float(ov["h"]) * H) // 2 * 2
                x, y = gx.position(ov)
                bx, by = int(x * W - bw / 2), int(y * H - bh / 2)
            fit = ov.get("fit", "cover")
            sc = (f"scale={bw}:{bh}:force_original_aspect_ratio=increase,crop={bw}:{bh}" if fit == "cover"
                  else f"scale={bw}:{bh}:force_original_aspect_ratio=decrease,pad={bw}:{bh}:(ow-iw)/2:(oh-ih)/2:color=black@0")
            if is_img and ov.get("kenburns", True):
                sc = (f"scale={int(bw * 1.12)}:{int(bh * 1.12)}:force_original_aspect_ratio=increase,"
                      f"crop={bw}:{bh}:(iw-{bw})/2*(1-t/{d:.3f}):(ih-{bh})/2")
            fi = min(0.15, d / 4)
            fc.append(f"[{n_in}:v]{sc},setsar=1,fps={fps_str(fps)},format=yuva420p,"
                      f"fade=t=in:st=0:d={fi:.3f}:alpha=1,fade=t=out:st={d - fi:.3f}:d={fi:.3f}:alpha=1,"
                      f"setpts=PTS-STARTPTS+{t:.4f}/TB[b{k}]")
            xexpr = str(bx)
            if ov.get("anim") == "slide":
                xexpr = f"'if(lt(t-{t:.3f},0.25),{W}-({W}-{bx})*(t-{t:.3f})/0.25,{bx})'"
            fc.append(f"[{vlabel}][b{k}]overlay=x={xexpr}:y={by}:eof_action=pass:"
                      f"enable='between(t,{t:.3f},{t + d:.3f})'[{lbl}]")
            vlabel = lbl
            n_in += 1
        elif kind == "ffmpeg-image":
            p = vc.find_asset(ws, ov.get("file", ""), "stickers")
            if not p:
                warns.append(f"{ov['id']}: file not found: {ov.get('file')}")
                continue
            inputs += ["-ignore_loop", "0", "-t", f"{d:.3f}", "-i", str(p)]
            w = int(float(ov.get("w", 0.28)) * W) // 2 * 2
            x, y = gx.position(ov)
            fc.append(f"[{n_in}:v]scale={w}:-2,format=rgba,setpts=PTS-STARTPTS+{t:.4f}/TB[g{k}]")
            fc.append(f"[{vlabel}][g{k}]overlay=x={int(x * W)}-w/2:y={int(y * H)}-h/2:eof_action=pass:"
                      f"enable='between(t,{t:.3f},{t + d:.3f})'[{lbl}]")
            vlabel = lbl
            n_in += 1
        elif kind == "html":
            mov, meta = clips[ov["id"]]
            inputs += ["-i", str(mov)]
            fc.append(f"[{n_in}:v]setpts=PTS-STARTPTS+{t:.4f}/TB[g{k}]")
            fc.append(f"[{vlabel}][g{k}]overlay=x={meta['x']}:y={meta['y']}:eof_action=pass:"
                      f"enable='between(t,{t:.3f},{t + d:.3f})'[{lbl}]")
            vlabel = lbl
            n_in += 1

    # auto SFX on punch-in zoom changes
    if sfxset.get("on_zoom"):
        prev = None
        for it in vc.layout(edl, fps):
            z = it["seg"].get("zoom", 1.0)
            if prev is not None and z != prev and it["start"] > 0:
                add_sfx(it["start"] - 0.05, sfxset["on_zoom"], sfxset.get("zoom_db"))
            prev = z

    # ---- 3. captions
    cap = dict(st.get("captions", {}))
    fa = gx.free_area(st)
    if fa and "x" not in cap:
        cap["x"] = fa[0] + fa[2] / 2  # panel layouts: captions sit in the free area, not across the face panel
    chunks, schunks, _ = captions_for(ws, proj, edl, st, fps)
    burn = bool(cap.get("enabled", True) and cap.get("burn", False) and chunks)
    if burn:
        (rdir / "captions.ass").write_text(build_ass(chunks, cap, W, H), encoding="utf-8")
        fdir = vc.wdir(ws, "fonts")
        (rdir / "fonts").mkdir(exist_ok=True)
        if fdir.exists():
            for f in fdir.glob("*"):
                if f.suffix.lower() in (".ttf", ".otf"):
                    shutil.copy(f, rdir / "fonts" / f.name)
        fc.append(f"[{vlabel}]subtitles=captions.ass:fontsdir=fonts[vout]")
        vlabel = "vout"

    # ---- 4. audio
    aud = st.get("audio", {})
    lufs = aud.get("loudnorm", -14)
    norm = f"loudnorm=I={lufs}:TP=-1.5:LRA=11,aresample=48000" if lufs is not None else "aresample=48000"
    fc.append(f"[0:a]{voice_chain(aud.get('voice'))}aresample=48000[voice]")
    mix = ["[voice]"]
    for j, (idx, t, db) in enumerate(broll_audio):
        ms = int(t * 1000)
        fc.append(f"[{idx}:a]aresample=48000,aformat=channel_layouts=stereo,volume={db}dB,adelay={ms}|{ms}[ba{j}]")
        mix.append(f"[ba{j}]")
    sfx_inputs = {}
    for j, (t, p, db) in enumerate(sfx_events):
        if p not in sfx_inputs:
            inputs += ["-i", str(p)]
            sfx_inputs[p] = n_in
            n_in += 1
    # one asplit per sfx file so each file is decoded once
    per_file = {}
    for j, (t, p, db) in enumerate(sfx_events):
        per_file.setdefault(p, []).append((j, t, db))
    for p, evs in per_file.items():
        idx = sfx_inputs[p]
        if len(evs) > 1:
            fc.append(f"[{idx}:a]aresample=48000,aformat=channel_layouts=stereo,asplit={len(evs)}"
                      + "".join(f"[sx{j}]" for j, _, _ in evs))
        else:
            fc.append(f"[{idx}:a]aresample=48000,aformat=channel_layouts=stereo[sx{evs[0][0]}]")
        for j, t, db in evs:
            ms = int(t * 1000)
            fc.append(f"[sx{j}]volume={db}dB,adelay={ms}|{ms}[s{j}]")
            mix.append(f"[s{j}]")
    music = edl.get("music")
    if isinstance(music, str):
        music = {"file": music}
    if music and music.get("file"):
        mp = vc.find_asset(ws, music["file"], "music")
        if not mp:
            vc.die(f"music file not found: {music['file']}")
        inputs += ["-stream_loop", "-1", "-i", str(mp.resolve())]
        cues = []
        for c in music.get("cues", []) or []:
            ct = gx.resolve(edl, c, fps)
            if ct is None:
                warns.append(f"music cue at src {c.get('src')}@{c.get('at')} was cut out")
                continue
            cues.append({"t": ct, "dur": float(c.get("dur", 2)), "db": float(c.get("db", -12))})
        gain = music_gain_expr(music, aud, cues)
        fo = min(2.0, T / 4)
        fc.append(f"[{n_in}:a]atrim=start={float(music.get('start', 0))},asetpts=PTS-STARTPTS,aresample=48000,"
                  f"aformat=channel_layouts=stereo,volume='pow(10,({gain})/20)':eval=frame,atrim=0:{T:.3f},"
                  f"afade=t=out:st={max(0, T - fo):.3f}:d={fo:.3f}[m]")
        n_in += 1
        if music.get("duck", aud.get("duck", True)):
            # duck the music under the (clean) voice
            mix[0] = "[vmix]"
            fc.append("[voice]asplit=2[vmix][vkey]")
            fc.append("[m][vkey]sidechaincompress=threshold=0.02:ratio=8:attack=15:release=350[md]")
            mix.append("[md]")
        else:
            mix.append("[m]")
    if len(mix) > 1:
        fc.append(f"{''.join(mix)}amix=inputs={len(mix)}:duration=first:normalize=0,{norm}[aout]")
    else:
        fc.append(f"{mix[0]}{norm}[aout]")

    reencode = vlabel != "0:v"
    vmap = (["-map", f"[{vlabel}]", "-c:v", "libx264", "-preset", q["preset"], "-crf", str(q["crf"]),
             "-pix_fmt", "yuv420p"] if reencode else ["-map", "0:v", "-c:v", "copy"])

    vs = vc.versions(proj)
    n = (vs[-1]["n"] + 1) if vs else 1
    vdir = proj / "versions"
    vdir.mkdir(exist_ok=True)
    out_mp4 = vdir / f"v{n}.mp4"
    (rdir / "graph.txt").write_text(";\n".join(fc), encoding="utf-8")
    vc.ff([*inputs, "-filter_complex_script", "graph.txt", *vmap, "-map", "[aout]", "-c:a", "aac", "-b:a", "192k",
           "-t", f"{T:.3f}", "-movflags", "+faststart", str(out_mp4.resolve())], cwd=rdir)

    srt = vdir / f"v{n}.srt"
    if cap.get("enabled", True) and schunks:
        srt.write_text(build_srt(schunks), encoding="utf-8")
    vc.save_json(vdir / f"v{n}.edit.json", edl)
    if burn:
        shutil.copy(rdir / "captions.ass", vdir / f"v{n}.ass")
    meta = {"version": n, "file": out_mp4.relative_to(ws).as_posix(),
            "srt": srt.relative_to(ws).as_posix() if srt.exists() else None,
            "duration": round(vc.probe(out_mp4)["duration"], 3), "fps": fps, "width": W, "height": H,
            "format": edl.get("format"), "segments": len(edl["segments"]), "draft": a.draft,
            "captions_burned": burn, "created": time.strftime("%Y-%m-%d %H:%M:%S"), "summary": a.note,
            "overlays": [{"id": it["ov"]["id"], "t": round(it["t"], 3), "dur": round(it["dur"], 3),
                          "type": it["ov"].get("type", "text"),
                          "label": str(it["ov"].get("text") or it["ov"].get("file") or it["ov"].get("label") or "graphic")[:40]}
                         for it in items],
            "sfx": [{"t": round(t, 3), "name": p.stem} for t, p, _ in sfx_events],
            "warnings": warns}
    if not a.no_extras:
        try:
            meta.update(make_extras(out_mp4, vdir, n, meta["duration"], H, W))
        except SystemExit:
            print("warning: could not build filmstrip/waveform")
    if not a.no_qa:
        try:
            meta.update(qa_sheets(out_mp4, vdir, n, meta["duration"], W, H, edl.get("face_box")))
        except SystemExit:
            print("warning: could not build QA sheet")
    vc.save_json(vdir / f"v{n}.json", meta)
    print(f"\nRENDERED v{n}: {out_mp4}")
    if meta["srt"]:
        print(f"captions:    {ws / meta['srt']}")
    print(f"length {vc.fmt_time(meta['duration'])}  ({len(files)} segments, {len(items)} overlays, "
          f"{len(sfx_events)} sfx, {time.time() - t0:.0f}s)")
    if meta.get("qa"):
        print(f"QA sheets (1 frame every {meta['qa_step']:g}s, {meta['qa_per_sheet']} per sheet, red box = face): "
              + ", ".join(str(vdir / s) for s in meta["qa"]))
    for w in warns:
        print("WARNING:", w)
    print("Not exported yet. When the user approves: python project.py approve --project", proj.name, "--version", n)


if __name__ == "__main__":
    main()
