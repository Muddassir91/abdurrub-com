"""Shared helpers for the video-editor skill. Standard library only (plus ffmpeg on PATH)."""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from difflib import SequenceMatcher
from pathlib import Path

SKILL_DIR = Path(__file__).resolve().parent.parent
CONFIG_DIR = Path.home() / ".video-editor"
CONFIG_PATH = CONFIG_DIR / "config.json"
WORKSPACE_MARKER = "video-editor.json"
VIDEO_EXT = {".mp4", ".mov", ".m4v", ".mkv", ".webm", ".avi", ".mts"}
IMAGE_EXT = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".svg"}
AUDIO_EXT = {".mp3", ".wav", ".m4a", ".aac", ".ogg", ".flac"}

# One folder layout for everything. Keys are used in code, values are what the user sees.
DIRS = {
    "references": "References",            # reels/videos whose editing you like (yours or others')
    "approved": "Approved Videos",         # your finished edits; Claude learns from them too
    "brand": "Brand Kit",                  # brand-kit.md (rules, fonts, colours) + styles/
    "styles": "Brand Kit/styles",          # <name>.md (detailed edit prompt) + <name>.json (render settings)
    "raw": "Raw",                          # Raw/<video name>/ = clip(s) + that video's own assets
    "assets": "Assets",
    "avatars": "Assets/Avatars",
    "stickers": "Assets/Stickers",
    "broll": "Assets/B-rolls",
    "music": "Assets/Music",
    "sfx": "Assets/SFX",
    "fonts": "Assets/Fonts",
    "logos": "Assets/Logos",
    "projects": "Projects",                # Claude's working files: edit lists, drafts, notes
    "exports": "Exports",                  # only approved finals
}
READMES = {
    "references": "Put reels/videos whose editing style you like here (your own best ones or other creators'). "
                  "Or just give Claude a link. Claude studies them frame by frame.",
    "approved": "Your finished, posted edits. Claude studies these too, so your style keeps getting sharper.",
    "brand": "brand-kit.md = your rules, fonts, colours and everything Claude learned from your feedback. "
             "Edit it any time. styles/ = editing recipes learned from references.",
    "raw": "One folder per video, e.g. 'Raw/Day 6 Claude Editor/'. Put the raw clip plus that video's "
           "screenshots, screen recordings and logos inside. Originals are never modified.",
    "assets": "Reusable stuff for every edit: Avatars, Stickers, B-rolls, Music, SFX, Fonts, Logos.",
    "avatars": "Your avatar / cartoon images (PNG with transparent background works best).",
    "stickers": "Stickers and emoji (PNG/GIF/WebP, transparent). One sticker style per video looks best.",
    "broll": "Reusable B-roll clips and images.",
    "music": "Background music you own or have rights to. Never use other creators' music.",
    "sfx": "Sound effects. pop/click/whoosh/ding were generated for you; replace them with your own any time.",
    "fonts": "Font files (.ttf/.otf) used for captions and text. Put your brand font here.",
    "logos": "Logos (yours and brands you mention).",
    "projects": "Claude's working folder: one per video (edit list, drafts v1, v2..., notes). You don't need to touch it.",
    "exports": "Final videos. Something lands here only after you approve it.",
}

FILLERS = {"um", "umm", "uh", "uhh", "uhm", "erm", "er", "ah", "ahh", "hmm", "hm", "mm", "mmm"}


# ----------------------------------------------------------------------------- config / tools

def load_config() -> dict:
    if CONFIG_PATH.exists():
        try:
            return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        except Exception:
            return {}
    return {}


def save_config(cfg: dict) -> None:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    CONFIG_PATH.write_text(json.dumps(cfg, indent=2), encoding="utf-8")


def find_tool(name: str) -> str | None:
    cfg = load_config()
    p = cfg.get(name)
    if p and Path(p).exists():
        return p
    return shutil.which(name)


def ffmpeg_bin() -> str:
    p = find_tool("ffmpeg")
    if not p:
        die("ffmpeg not found. Run: python scripts/setup_check.py")
    return p


def ffprobe_bin() -> str:
    p = find_tool("ffprobe")
    if not p:
        die("ffprobe not found. Run: python scripts/setup_check.py")
    return p


def die(msg: str, code: int = 1):
    print(f"ERROR: {msg}", file=sys.stderr)
    sys.exit(code)


def run(cmd: list, quiet: bool = True, cwd=None, capture: bool = False) -> subprocess.CompletedProcess:
    """Run a command; on failure print the tail of stderr and exit."""
    cmd = [str(c) for c in cmd]
    res = subprocess.run(cmd, cwd=cwd, stdout=subprocess.PIPE if (quiet or capture) else None,
                         stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace")
    if res.returncode != 0:
        tail = (res.stderr or "")[-3000:]
        die(f"command failed ({res.returncode}): {' '.join(cmd[:6])} ...\n{tail}")
    return res


def ff(args: list, cwd=None, capture=False) -> subprocess.CompletedProcess:
    return run([ffmpeg_bin(), "-hide_banner", "-nostdin", "-y", *args], cwd=cwd, capture=capture)


# ----------------------------------------------------------------------------- probing

def probe(path) -> dict:
    res = run([ffprobe_bin(), "-v", "error", "-print_format", "json", "-show_streams", "-show_format", str(path)],
              capture=True)
    data = json.loads(res.stdout or "{}")
    info = {"path": str(path), "duration": float(data.get("format", {}).get("duration") or 0),
            "has_video": False, "has_audio": False, "width": 0, "height": 0, "fps": 30.0, "rotation": 0}
    for s in data.get("streams", []):
        if s.get("codec_type") == "video" and not info["has_video"] and s.get("disposition", {}).get("attached_pic", 0) == 0:
            info["has_video"] = True
            w, h = int(s.get("width") or 0), int(s.get("height") or 0)
            rot = 0
            for sd in s.get("side_data_list", []) or []:
                if "rotation" in sd:
                    rot = int(float(sd["rotation"]))
            if "rotate" in (s.get("tags") or {}):
                rot = int(float(s["tags"]["rotate"]))
            if abs(rot) % 180 == 90:
                w, h = h, w
            info.update(width=w, height=h, rotation=rot)
            fr = s.get("avg_frame_rate") or s.get("r_frame_rate") or "30/1"
            try:
                n, d = fr.split("/")
                fps = float(n) / float(d) if float(d) else 30.0
                info["fps"] = fps if 1 < fps < 240 else 30.0
            except Exception:
                pass
            if not info["duration"] and s.get("duration"):
                info["duration"] = float(s["duration"])
        elif s.get("codec_type") == "audio":
            info["has_audio"] = True
    info["orientation"] = "vertical" if info["height"] > info["width"] else "horizontal"
    return info


# ----------------------------------------------------------------------------- time

_TIME_RE = re.compile(r"^\s*(?:(\d+)h)?\s*(?:(\d+)m)?\s*(?:([\d.]+)s)?\s*$")


def parse_time(s) -> float:
    """Accepts 205, 205.4, '3:25', '3:25.5', '1:02:03', '3m25s', '3m 25.5s'."""
    if isinstance(s, (int, float)):
        return float(s)
    s = str(s).strip().lower()
    if ":" in s:
        parts = [float(p) for p in s.split(":")]
        t = 0.0
        for p in parts:
            t = t * 60 + p
        return t
    m = _TIME_RE.match(s)
    if m and any(m.groups()):
        h, mi, se = m.groups()
        return int(h or 0) * 3600 + int(mi or 0) * 60 + float(se or 0)
    return float(s.rstrip("s"))


def fmt_time(t: float, decimals: int = 2) -> str:
    t = max(0.0, float(t))
    h = int(t // 3600)
    m = int((t % 3600) // 60)
    s = t - h * 3600 - m * 60
    sec = f"{s:0{3 + decimals}.{decimals}f}" if decimals else f"{int(round(s)):02d}"
    return f"{h}:{m:02d}:{sec}" if h else f"{m}:{sec}"


def srt_time(t: float) -> str:
    t = max(0.0, t)
    ms = int(round(t * 1000))
    h, ms = divmod(ms, 3600000)
    m, ms = divmod(ms, 60000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def ass_time(t: float) -> str:
    t = max(0.0, t)
    cs = int(round(t * 100))
    h, cs = divmod(cs, 360000)
    m, cs = divmod(cs, 6000)
    s, cs = divmod(cs, 100)
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


# ----------------------------------------------------------------------------- workspace / project

def find_workspace(start=None) -> Path:
    p = Path(start or os.getcwd()).resolve()
    for cand in [p, *p.parents]:
        if (cand / WORKSPACE_MARKER).exists():
            return cand
    return Path(start or os.getcwd()).resolve()


def wdir(ws: Path, key: str) -> Path:
    return Path(ws) / DIRS[key]


def init_workspace(root: Path) -> Path:
    root = Path(root).resolve()
    for key, rel in DIRS.items():
        d = root / rel
        d.mkdir(parents=True, exist_ok=True)
        if key in READMES and not (d / "README.md").exists():
            (d / "README.md").write_text(f"# {Path(rel).name}\n\n{READMES[key]}\n", encoding="utf-8")
    kit = wdir(root, "brand") / "brand-kit.md"
    if not kit.exists():
        shutil.copy(SKILL_DIR / "templates" / "brand-kit.md", kit)
    marker = root / WORKSPACE_MARKER
    if not marker.exists():
        marker.write_text(json.dumps({"workspace": 2, "default_style": {"short": "short-default", "long": "long-default"}},
                                     indent=2), encoding="utf-8")
    make_default_sfx(wdir(root, "sfx"))
    return root


SFX_RECIPES = {
    "pop.wav": "aevalsrc='0.7*sin(2*PI*(500+1800*exp(-45*t))*t)*exp(-28*t)':s=48000:d=0.14",
    "click.wav": "aevalsrc='0.9*(random(1)*2-1)*exp(-420*t)+0.4*sin(2*PI*3200*t)*exp(-260*t)':s=48000:d=0.04",
    "whoosh.wav": "anoisesrc=d=0.55:c=pink:r=48000:a=0.9,bandpass=f=1400:w=1800,"
                  "volume='0.9*sin(PI*t/0.55)*sin(PI*t/0.55)':eval=frame,afade=t=out:st=0.45:d=0.1",
    "ding.wav": "aevalsrc='0.35*sin(2*PI*1318.5*t)*exp(-5*t)+0.18*sin(2*PI*2637*t)*exp(-7*t)':s=48000:d=1.3",
    "riser.wav": "aevalsrc='0.25*sin(2*PI*(200+900*t*t)*t)*(t/1.2)':s=48000:d=1.2,afade=t=out:st=1.1:d=0.1",
}


def make_default_sfx(d: Path):
    if not find_tool("ffmpeg"):
        return
    d.mkdir(parents=True, exist_ok=True)
    for name, src in SFX_RECIPES.items():
        out = d / name
        if not out.exists():
            subprocess.run([find_tool("ffmpeg"), "-hide_banner", "-loglevel", "error", "-nostdin", "-y", "-f", "lavfi",
                            "-i", src, "-ac", "2", str(out)], capture_output=True)


def find_asset(ws: Path, ref: str, kind: str | None = None) -> Path | None:
    """Resolve an asset reference: absolute path, path relative to the workspace, or a bare name searched
    under Assets/ (and the per-video Raw folder). 'pop' finds Assets/SFX/pop.wav."""
    if not ref:
        return None
    p = Path(ref)
    if p.is_absolute() and p.exists():
        return p
    if (ws / p).exists():
        return ws / p
    roots = [wdir(ws, kind)] if kind else []
    roots += [wdir(ws, "assets"), wdir(ws, "raw")]
    stem = p.stem.lower()
    for r in roots:
        if not r.exists():
            continue
        for f in r.rglob("*"):
            if f.is_file() and (f.name.lower() == p.name.lower() or f.stem.lower() == stem):
                return f
    return None


def safe_name(s: str) -> str:
    s = re.sub(r"[^A-Za-z0-9._-]+", "-", s.strip()).strip("-.")
    return s[:60] or "untitled"


def project_dir(ws: Path, name: str) -> Path:
    return wdir(ws, "projects") / name


def resolve_project(ws: Path, name: str | None) -> Path:
    projects = wdir(ws, "projects")
    if name:
        p = projects / name
        if not (p / "edit.json").exists():
            die(f"project '{name}' not found in {projects}")
        return p
    cands = sorted([p for p in projects.glob("*") if (p / "edit.json").exists()],
                   key=lambda p: (p / "edit.json").stat().st_mtime, reverse=True)
    if not cands:
        die(f"no projects in {projects}. Create one with: python scripts/project.py new --name <name>")
    return cands[0]


def load_json(path, default=None):
    path = Path(path)
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def save_json(path, data) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


def src_path(ws: Path, edl: dict, key: str) -> Path:
    rel = edl["sources"][key]
    p = Path(rel)
    return p if p.is_absolute() else ws / p


def src_key_name(path: Path) -> str:
    return safe_name(Path(path).stem)


# ----------------------------------------------------------------------------- styles

def deep_merge(base: dict, over: dict) -> dict:
    out = json.loads(json.dumps(base))
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = deep_merge(out[k], v)
        else:
            out[k] = v
    return out


def load_style(ws: Path, name: str | None, fmt: str) -> dict:
    """Style = built-in <fmt>-default.json, overlaid with Brand Kit/styles/<name>.json if present."""
    base = load_json(SKILL_DIR / "styles" / f"{fmt}-default.json", {})
    sd = wdir(ws, "styles")
    if name and name != f"{fmt}-default":
        user = load_json(sd / f"{name}.json")
        if user is None:
            user = load_json(SKILL_DIR / "styles" / f"{name}.json", {})
        base = deep_merge(base, user or {})
    elif name:
        user = load_json(sd / f"{name}.json")
        if user:
            base = deep_merge(base, user)
    # brand-kit.json (fonts/colours/global rules) sits on top of every style
    brand = load_json(wdir(ws, "brand") / "brand-kit.json")
    if brand:
        base = deep_merge(base, brand)
    return base


SETTING_KEYS = ("output", "captions", "audio", "cut", "zoom", "frame", "graphics", "sfx", "brand")


def effective_settings(ws: Path, edl: dict) -> dict:
    """Merge style + per-project overrides in edit.json."""
    st = load_style(ws, edl.get("style"), edl.get("format", "short"))
    for k in SETTING_KEYS:
        if isinstance(edl.get(k), dict):
            st[k] = deep_merge(st.get(k, {}), edl[k])
    return st


# ----------------------------------------------------------------------------- timeline math

def seg_dur(seg: dict, fps: float) -> float:
    """Segment durations are snapped to whole frames so video/audio stay in sync after concat."""
    frames = max(1, round((seg["out"] - seg["in"]) * fps))
    return frames / fps


def layout(edl: dict, fps: float) -> list[dict]:
    t = 0.0
    out = []
    for i, s in enumerate(edl["segments"]):
        d = seg_dur(s, fps)
        out.append({"index": i, "seg": s, "start": t, "end": t + d, "dur": d})
        t += d
    return out


def total_duration(edl: dict, fps: float) -> float:
    return sum(seg_dur(s, fps) for s in edl["segments"])


def locate(edl: dict, fps: float, t: float) -> dict | None:
    lay = layout(edl, fps)
    for item in lay:
        if item["start"] <= t < item["end"]:
            item = dict(item)
            item["src_time"] = item["seg"]["in"] + (t - item["start"])
            return item
    if lay and t >= lay[-1]["end"]:
        item = dict(lay[-1])
        item["src_time"] = item["seg"]["out"]
        return item
    return None


def out_fps(ws: Path, edl: dict, settings: dict | None = None) -> float:
    settings = settings or effective_settings(ws, edl)
    fps = settings.get("output", {}).get("fps", 30)
    if fps == "source":
        first = edl["segments"][0]["src"] if edl.get("segments") else next(iter(edl["sources"]))
        fps = probe(src_path(ws, edl, first))["fps"]
        fps = round(fps * 1000) / 1000
    return float(fps)


def next_seg_id(edl: dict) -> str:
    n = 0
    for s in edl["segments"]:
        m = re.match(r"s(\d+)", s.get("id", ""))
        if m:
            n = max(n, int(m.group(1)))
    return f"s{n + 1:03d}"


# ----------------------------------------------------------------------------- transcripts

def transcript_path(proj: Path, src: Path) -> Path:
    return proj / "transcripts" / f"{src_key_name(src)}.json"


def load_words(proj: Path, ws: Path, edl: dict) -> dict:
    """Return {source_key: [words]} for all sources that have a transcript."""
    out = {}
    for key in edl["sources"]:
        tp = transcript_path(proj, src_path(ws, edl, key))
        data = load_json(tp)
        if data:
            out[key] = data.get("words", [])
    return out


def norm_word(w: str) -> str:
    return re.sub(r"[^\w']+", "", w.lower())


def output_words(edl: dict, words_by_src: dict, fps: float) -> list[dict]:
    """Words mapped onto the output timeline (only words inside kept segments)."""
    res = []
    for item in layout(edl, fps):
        seg = item["seg"]
        a, b = seg["in"], seg["in"] + item["dur"]
        for w in words_by_src.get(seg["src"], []):
            mid = (w["s"] + w["e"]) / 2
            if a <= mid < b:
                s = max(a, w["s"]) - a + item["start"]
                e = min(b, w["e"]) - a + item["start"]
                res.append({"w": w["w"], "s": s, "e": max(e, s + 0.05), "seg": seg["id"],
                            "src": seg["src"], "st": w["s"]})
    return res


def override_for(word: dict, overrides, key: str) -> dict | None:
    """Caption overrides are anchored to SOURCE time ({"src","from","to",...}) so they survive re-cuts."""
    for o in overrides or []:
        if key in o and o.get("src") == word.get("src") and float(o["from"]) <= word.get("st", -1) < float(o["to"]):
            return o
    return None


def caption_chunks(words: list[dict], cap: dict) -> list[dict]:
    """Group output words into on-screen caption chunks."""
    max_words = int(cap.get("words", 3))
    max_chars = int(cap.get("max_chars", 18))
    gap_break = float(cap.get("gap_break", 0.45))
    replace = {k.lower(): v for k, v in (cap.get("replace") or {}).items()}
    overrides = cap.get("overrides") or []
    chunks, cur = [], []

    def flush():
        if cur:
            chunks.append({"s": cur[0]["s"], "e": cur[-1]["e"], "words": list(cur),
                           "text": " ".join(x["w"] for x in cur)})
            cur.clear()

    for w in words:
        word = w["w"].strip()
        if not word or norm_word(word) in FILLERS:
            continue
        word = replace.get(norm_word(word), word)
        o = override_for(w, overrides, "hide")
        if o and o["hide"]:
            flush()
            continue
        ww = dict(w, w=word)
        if cur and override_for(cur[-1], overrides, "position_y") is not override_for(w, overrides, "position_y"):
            flush()
        if cur:
            text_len = sum(len(x["w"]) + 1 for x in cur) + len(word)
            if (len(cur) >= max_words or text_len > max_chars or w["s"] - cur[-1]["e"] > gap_break
                    or re.search(r"[.!?]$", cur[-1]["w"])):
                flush()
        cur.append(ww)
        if re.search(r"[.!?,;:]$", word) and len(cur) >= max(1, max_words - 1):
            flush()
    flush()
    # smooth: extend each chunk to the next one if the gap is tiny, enforce min duration
    min_d = float(cap.get("min_duration", 0.35))
    for i, c in enumerate(chunks):
        nxt = chunks[i + 1]["s"] if i + 1 < len(chunks) else None
        if nxt is not None and nxt - c["e"] < 0.3:
            c["e"] = nxt
        if c["e"] - c["s"] < min_d:
            c["e"] = c["s"] + min_d if nxt is None else min(c["s"] + min_d, nxt)
    return chunks


def srt_chunks(words: list[dict], cap: dict) -> list[dict]:
    sub = dict(cap)
    sub["words"] = cap.get("srt_words", 8)
    sub["max_chars"] = cap.get("srt_max_chars", 42)
    sub["gap_break"] = 0.8
    return caption_chunks(words, sub)


# ----------------------------------------------------------------------------- similarity

def similar(a: list[str], b: list[str]) -> float:
    if not a or not b:
        return 0.0
    return SequenceMatcher(None, a, b).ratio()


def file_hash(*parts) -> str:
    h = hashlib.sha1()
    for p in parts:
        h.update(str(p).encode("utf-8"))
        h.update(b"|")
    return h.hexdigest()[:16]


def versions(proj: Path) -> list[dict]:
    vs = []
    for p in sorted((proj / "versions").glob("v*.json")):
        if p.name.endswith(".edit.json"):
            continue
        m = re.match(r"v(\d+)\.json$", p.name)
        if m:
            meta = load_json(p, {})
            meta["n"] = int(m.group(1))
            vs.append(meta)
    vs.sort(key=lambda v: v["n"])
    return vs


def version_edl(proj: Path, v) -> dict:
    n = int(str(v).lstrip("vV"))
    edl = load_json(proj / "versions" / f"v{n}.edit.json")
    if edl is None:
        die(f"version v{n} not found in {proj / 'versions'}")
    return edl
