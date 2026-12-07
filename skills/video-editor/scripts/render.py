#!/usr/bin/env python3
"""Render edit.json -> export/<project>_vN.mp4 (+ .srt). Every render is a NEW version; nothing is overwritten.

  python render.py --project NAME [--draft] [--note "what changed"]

Pipeline: each segment is encoded once into projects/NAME/cache (re-used across versions, so a
revision of a 15-minute video only re-encodes the segments you touched) -> concat -> captions burn
(if style says burn) + music ducking + loudness normalisation -> export.
"""
import argparse
import concurrent.futures as cf
import os
import re
import shutil
import sys
import time
from fractions import Fraction
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import vecommon as vc  # noqa: E402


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
    upper = cap.get("uppercase", False)
    anim = cap.get("animation", "none")
    lines = []
    for c in chunks:
        py = float(cap.get("position_y", 0.7))
        o = vc.override_for(c["words"][0], cap.get("overrides"), "position_y")
        if o:
            py = float(o["position_y"])
        pos = f"\\an5\\pos({W // 2},{int(H * py)})"
        words = [_clean(w["w"].upper() if upper else w["w"]) for w in c["words"]]
        if hi_col and len(words) > 1:
            for k, w in enumerate(c["words"]):
                s = c["s"] if k == 0 else w["s"]
                e = c["words"][k + 1]["s"] if k + 1 < len(c["words"]) else c["e"]
                if e - s < 0.02:
                    continue
                txt = " ".join((f"{{\\c{hi_col}}}{x}{{\\c{base_col}}}" if j == k else x) for j, x in enumerate(words))
                fx = "\\fscx85\\fscy85\\t(0,90,\\fscx100\\fscy100)" if (anim == "pop" and k == 0) else ""
                lines.append(f"Dialogue: 0,{vc.ass_time(s)},{vc.ass_time(e)},Cap,,0,0,0,,{{{pos}{fx}}}{txt}")
        else:
            fx = "\\fscx85\\fscy85\\t(0,90,\\fscx100\\fscy100)" if anim == "pop" else (
                "\\fad(80,0)" if anim == "fade" else "")
            lines.append(f"Dialogue: 0,{vc.ass_time(c['s'])},{vc.ass_time(c['e'])},Cap,,0,0,0,,{{{pos}{fx}}}{' '.join(words)}")
    return head + "\n".join(lines) + "\n"


def build_srt(chunks: list) -> str:
    out = []
    for i, c in enumerate(chunks, 1):
        out.append(f"{i}\n{vc.srt_time(c['s'])} --> {vc.srt_time(c['e'])}\n{c['text']}\n")
    return "\n".join(out)


def captions_for(ws: Path, proj: Path, edl: dict, settings: dict, fps: float):
    words = vc.output_words(edl, vc.load_words(proj, ws, edl), fps)
    cap = settings.get("captions", {})
    return vc.caption_chunks(words, cap), vc.srt_chunks(words, cap), words


# ----------------------------------------------------------------------------- video

def fps_str(fps: float) -> str:
    fr = Fraction(fps).limit_denominator(1001)
    return f"{fr.numerator}/{fr.denominator}"


def seg_filters(seg: dict, W: int, H: int, fps: float) -> str:
    px = float(seg.get("crop_x", 0.5))
    py = float(seg.get("crop_y", 0.5))
    f = [f"scale={W}:{H}:force_original_aspect_ratio=increase",
         f"crop={W}:{H}:(iw-{W})*{px}:(ih-{H})*{py}"]
    z = float(seg.get("zoom", 1.0))
    if z > 1.001:
        cx, cy = float(seg.get("cx", 0.5)), float(seg.get("cy", 0.5))
        f += [f"crop=trunc(iw/{z}/2)*2:trunc(ih/{z}/2)*2:(iw-iw/{z})*{cx}:(ih-ih/{z})*{cy}", f"scale={W}:{H}"]
    if seg.get("flip"):
        f.append("hflip")
    f += ["setsar=1", f"fps={fps_str(fps)}", "format=yuv420p"]
    return ",".join(f)


def encode_segment(job):
    seg, src, info, out, W, H, fps, q, fade = job
    dur = vc.seg_dur(seg, fps)
    frames = max(1, round(dur * fps))
    fd = min(fade, dur / 4)
    args = ["-ss", f"{seg['in']:.4f}", "-t", f"{dur + 0.5:.4f}", "-i", str(src)]
    if not info["has_audio"]:
        args += ["-f", "lavfi", "-t", f"{dur:.4f}", "-i", "anullsrc=r=48000:cl=stereo"]
    vol = seg.get("volume_db")
    af = "aresample=48000,aformat=channel_layouts=stereo,apad," + f"atrim=0:{dur:.5f},asetpts=N/SR/TB"
    if vol:
        af += f",volume={vol}dB"
    if fd > 0.001:
        af += f",afade=t=in:d={fd:.4f},afade=t=out:st={dur - fd:.4f}:d={fd:.4f}"
    args += ["-map", "0:v:0", "-map", "0:a:0" if info["has_audio"] else "1:a:0",
             "-vf", seg_filters(seg, W, H, fps), "-af", af, "-frames:v", str(frames),
             "-c:v", "libx264", "-preset", q["preset"], "-crf", str(q["crf"]), "-g", str(int(fps * 2)),
             "-c:a", "pcm_s16le", "-ar", "48000", "-ac", "2", str(out) + ".part.mkv"]
    vc.ff(args)
    os.replace(str(out) + ".part.mkv", out)
    return out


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


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root")
    ap.add_argument("--project")
    ap.add_argument("--draft", action="store_true", help="fast low-quality encode for checking")
    ap.add_argument("--note", default="", help="short summary of what changed in this version")
    ap.add_argument("--no-extras", action="store_true")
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

    # validate + build jobs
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
        st_ = sp.stat()
        key = vc.file_hash(sp.resolve(), st_.st_size, int(st_.st_mtime), seg["in"], vc.seg_dur(seg, fps),
                           seg.get("zoom", 1), seg.get("cx"), seg.get("cy"), seg.get("crop_x"), seg.get("crop_y"),
                           seg.get("flip"), seg.get("volume_db"), W, H, fps, q["crf"], q["preset"], fade, "v2")
        f = cache / f"seg_{key}.mkv"
        files.append(f)
        if not f.exists():
            jobs.append((seg, sp, info, f, W, H, fps, q, fade))

    print(f"segments: {len(files)}  (encoding {len(jobs)}, re-using {len(files) - len(jobs)} cached)", flush=True)
    workers = max(1, min(4, (os.cpu_count() or 4) // 3))
    with cf.ThreadPoolExecutor(workers) as ex:
        for i, _ in enumerate(ex.map(encode_segment, jobs), 1):
            if i % 10 == 0 or i == len(jobs):
                print(f"  encoded {i}/{len(jobs)}", flush=True)

    rdir = proj / "render"
    if rdir.exists():
        shutil.rmtree(rdir, ignore_errors=True)
    rdir.mkdir(parents=True, exist_ok=True)
    lst = rdir / "list.txt"
    lst.write_text("".join("file '" + f.resolve().as_posix().replace("'", "'\\''") + "'\n" for f in files),
                   encoding="utf-8")
    joined = rdir / "joined.mkv"
    vc.ff(["-f", "concat", "-safe", "0", "-i", "list.txt", "-c", "copy", "joined.mkv"], cwd=rdir)
    T = vc.total_duration(edl, fps)

    # captions
    cap = st.get("captions", {})
    chunks, schunks, _ = captions_for(ws, proj, edl, st, fps)
    burn = bool(cap.get("enabled", True) and cap.get("burn", False) and chunks)
    if burn:
        (rdir / "captions.ass").write_text(build_ass(chunks, cap, W, H), encoding="utf-8")
        if (ws / "fonts").exists():
            shutil.copytree(ws / "fonts", rdir / "fonts", dirs_exist_ok=True)
        else:
            (rdir / "fonts").mkdir(exist_ok=True)

    # audio graph
    aud = st.get("audio", {})
    lufs = aud.get("loudnorm", -14)
    norm = f"loudnorm=I={lufs}:TP=-1.5:LRA=11,aresample=48000" if lufs is not None else "aresample=48000"
    inputs = ["-i", "joined.mkv"]
    music = edl.get("music")
    if isinstance(music, str):
        music = {"file": music}
    fc = []
    if music and music.get("file"):
        mp = Path(music["file"])
        mp = mp if mp.is_absolute() else ws / mp
        if not mp.exists():
            vc.die(f"music file not found: {mp}")
        inputs += ["-stream_loop", "-1", "-i", str(mp.resolve())]
        mdb = music.get("db", aud.get("music_db", -24))
        mstart = float(music.get("start", 0))
        fo = min(2.0, T / 4)
        fc.append(f"[1:a]atrim=start={mstart},asetpts=PTS-STARTPTS,aresample=48000,aformat=channel_layouts=stereo,"
                  f"volume={mdb}dB,atrim=0:{T:.3f},afade=t=out:st={max(0, T - fo):.3f}:d={fo:.3f}[m]")
        if music.get("duck", aud.get("duck", True)):
            fc.append("[0:a]asplit=2[v1][v2]")
            fc.append("[m][v2]sidechaincompress=threshold=0.02:ratio=8:attack=15:release=350[md]")
            fc.append(f"[v1][md]amix=inputs=2:duration=first:normalize=0,{norm}[aout]")
        else:
            fc.append(f"[0:a][m]amix=inputs=2:duration=first:normalize=0,{norm}[aout]")
    else:
        fc.append(f"[0:a]{norm}[aout]")
    if burn:
        fc.append("[0:v]subtitles=captions.ass:fontsdir=fonts[vout]")
        vmap = ["-map", "[vout]", "-c:v", "libx264", "-preset", q["preset"], "-crf", str(q["crf"]),
                "-pix_fmt", "yuv420p"]
    else:
        vmap = ["-map", "0:v", "-c:v", "copy"]

    vs = vc.versions(proj)
    n = (vs[-1]["n"] + 1) if vs else 1
    export = ws / "export"
    export.mkdir(exist_ok=True)
    base = f"{proj.name}_v{n}" + ("_draft" if a.draft else "")
    out_mp4 = export / f"{base}.mp4"
    vc.ff([*inputs, "-filter_complex", ";".join(fc), *vmap, "-map", "[aout]", "-c:a", "aac", "-b:a", "192k",
           "-t", f"{T:.3f}", "-movflags", "+faststart", str(out_mp4.resolve())], cwd=rdir)

    srt = export / f"{base}.srt"
    if cap.get("enabled", True) and schunks:
        srt.write_text(build_srt(schunks), encoding="utf-8")

    vdir = proj / "versions"
    vdir.mkdir(exist_ok=True)
    vc.save_json(vdir / f"v{n}.edit.json", edl)
    if burn:
        shutil.copy(rdir / "captions.ass", vdir / f"v{n}.ass")
    meta = {"version": n, "file": out_mp4.relative_to(ws).as_posix(),
            "srt": srt.relative_to(ws).as_posix() if srt.exists() else None,
            "duration": round(vc.probe(out_mp4)["duration"], 3), "fps": fps, "width": W, "height": H,
            "format": edl.get("format"), "segments": len(edl["segments"]), "draft": a.draft,
            "captions_burned": burn, "created": time.strftime("%Y-%m-%d %H:%M:%S"), "summary": a.note}
    if not a.no_extras:
        try:
            meta.update(make_extras(out_mp4, vdir, n, meta["duration"], H, W))
        except SystemExit:
            print("warning: could not build filmstrip/waveform (dashboard will still work)")
    vc.save_json(vdir / f"v{n}.json", meta)
    print(f"\nRENDERED v{n}: {out_mp4}")
    if meta["srt"]:
        print(f"captions:    {ws / meta['srt']}")
    print(f"length {vc.fmt_time(meta['duration'])}  ({len(files)} segments, {time.time() - t0:.0f}s)")


if __name__ == "__main__":
    main()
