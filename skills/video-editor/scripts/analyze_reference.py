#!/usr/bin/env python3
"""Reverse-engineer a reference (model) video so Claude can write a detailed style prompt from it.

  python analyze_reference.py URL_OR_FILE [--name NAME] [--threshold 0.3] [--max-pairs 36]
                              [--cookies-from-browser chrome] [--no-transcribe]

Produces references/NAME/analysis/:
  analysis.md          numbers to read first (cuts, pacing, speech rate, loudness, music bed)
  analysis.json        same, machine readable (all cut timestamps)
  overview.jpg         24 frames across the whole video
  hook.jpg             first 3 seconds, every 0.5 s (how the video opens)
  seconds_01.jpg ...   1 frame per second (1 per N s for long videos), timestamp on each frame: what is on
                       screen when (text, stickers, B-roll, zooms). The main sheets for a scene-by-scene read.
  cuts_01.jpg ...      frame BEFORE | AFTER for each sampled cut, 2 cuts per row, in time order
  transcript.json/.txt words with timings (if whisper is set up)
  sound.md / onscreen.md / gemini.md   from watch.py: what it HEARS (music bed, tempo, SFX at cuts and
                       text), every on-screen TEXT (time, position, size, colour), and with --gemini an
                       editor's breakdown by a model that watched + listened to the whole video
A file inside "Approved Videos/" is analysed in place (Approved Videos/NAME/analysis/), as your own
polished example: learn from it into the brand kit.
Then LOOK at every image and write Brand Kit/styles/NAME.md + .json (see reference/analyze-reference.md).
"""
import argparse
import json
import re
import shutil
import statistics
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import vecommon as vc  # noqa: E402

PTS_RE = re.compile(r"pts_time:([\d.]+)")
SCORE_RE = re.compile(r"lavfi\.scene_score=([\d.]+)")


def download(url: str, dest_dir: Path, name: str, cookies: str | None) -> Path:
    ytdlp = vc.find_tool("yt-dlp")
    if not ytdlp:
        vc.die("yt-dlp not found. Run setup_check.py")
    dest_dir.mkdir(parents=True, exist_ok=True)
    tmpl = str(dest_dir / f"{name}.%(ext)s")
    cmd = [ytdlp, "-f", "bv*[height<=1920]+ba/b", "--merge-output-format", "mp4", "--no-playlist",
           "-o", tmpl, url]
    if cookies:
        cmd[1:1] = ["--cookies-from-browser", cookies]
    print("downloading reference ...", flush=True)
    res = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if res.returncode != 0:
        msg = (res.stderr or "")[-1500:]
        hint = ("\nInstagram/TikTok often need you to be logged in: retry with --cookies-from-browser chrome "
                "(or safari/firefox/edge).")
        vc.die("yt-dlp failed:\n" + msg + hint)
    files = sorted(dest_dir.glob(f"{name}.*"), key=lambda p: p.stat().st_mtime, reverse=True)
    files = [f for f in files if f.suffix.lower() in vc.VIDEO_EXT]
    if not files:
        vc.die("download finished but no video file found")
    return files[0]


def scene_scores(path: Path):
    res = vc.run([vc.ffmpeg_bin(), "-hide_banner", "-nostdin", "-nostats", "-i", str(path), "-an",
                  "-vf", "scale=240:-2,select='gte(scene,0)',metadata=print", "-f", "null", "-"], capture=True)
    out, t = [], None
    for line in res.stderr.splitlines():
        m = PTS_RE.search(line)
        if m:
            t = float(m.group(1))
        m = SCORE_RE.search(line)
        if m and t is not None:
            out.append((t, float(m.group(1))))
    return out


def detect_cuts(scores, hard: float):
    cuts = []
    vals = [s for _, s in scores]
    for i, (t, s) in enumerate(scores):
        if i == 0:
            continue
        kind = None
        if s >= hard:
            kind = "hard"
        elif s >= 0.08:
            win = vals[max(0, i - 6):i] + vals[i + 1:i + 7]
            med = statistics.median(win) if win else 0
            if s > max(0.06, 4 * med) and s == max(vals[max(0, i - 2):i + 3]):
                kind = "soft"  # jump cut / punch-in / same-angle cut
        if kind:
            if cuts and t - cuts[-1]["t"] < 0.12:
                if s > cuts[-1]["score"]:
                    cuts[-1].update(t=t, score=s, kind=kind)
                cuts[-1]["flash"] = True
                continue
            cuts.append({"t": round(t, 3), "score": round(s, 3), "kind": kind})
    return cuts


def grab(path: Path, t: float, out: Path, width: int):
    vc.ff(["-ss", f"{max(0.0, t):.3f}", "-i", str(path), "-frames:v", "1", "-vf", f"scale={width}:-2",
           "-q:v", "4", str(out)])


def volumedetect(path: Path, start=None, dur=None) -> float | None:
    args = [vc.ffmpeg_bin(), "-hide_banner", "-nostdin", "-nostats"]
    if start is not None:
        args += ["-ss", f"{start:.3f}", "-t", f"{dur:.3f}"]
    args += ["-i", str(path), "-vn", "-af", "volumedetect", "-f", "null", "-"]
    res = subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="replace")
    m = re.search(r"mean_volume:\s*(-?[\d.]+) dB", res.stderr)
    return float(m.group(1)) if m else None


def lufs(path: Path):
    res = subprocess.run([vc.ffmpeg_bin(), "-hide_banner", "-nostdin", "-nostats", "-i", str(path), "-vn",
                          "-af", "ebur128", "-f", "null", "-"], capture_output=True, text=True,
                         encoding="utf-8", errors="replace")
    m = re.findall(r"I:\s*(-?[\d.]+) LUFS", res.stderr)
    return float(m[-1]) if m else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("source")
    ap.add_argument("--root")
    ap.add_argument("--name")
    ap.add_argument("--threshold", type=float, default=0.3)
    ap.add_argument("--max-pairs", type=int, default=36)
    ap.add_argument("--cookies-from-browser")
    ap.add_argument("--no-transcribe", action="store_true")
    ap.add_argument("--lang", default="auto")
    ap.add_argument("--no-watch", action="store_true", help="skip watch.py (sound map, on-screen text, Gemini)")
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--gemini", action="store_true", default=None,
                   help="also let Gemini watch + listen (uploads the video to Google; needs GEMINI_API_KEY)")
    g.add_argument("--no-gemini", dest="gemini", action="store_false")
    a = ap.parse_args()

    ws = vc.find_workspace(a.root)
    refs = vc.wdir(ws, "references")
    is_url = re.match(r"^https?://", a.source)
    name = vc.safe_name(a.name or ("ref-" + re.sub(r"\W+", "-", a.source.split("?")[0].rstrip("/").split("/")[-1])
                                   if is_url else Path(a.source).stem))
    if is_url:
        video = download(a.source, refs, name, a.cookies_from_browser)
    else:
        video = Path(a.source).resolve()
        if not video.exists():
            vc.die(f"not found: {video}")
    approved = vc.wdir(ws, "approved").resolve()
    out = ((approved if approved in video.parents else refs) / name / "analysis")
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)

    info = vc.probe(video)
    dur = info["duration"]
    vertical = info["orientation"] == "vertical"
    print(f"analysing {video.name}: {vc.fmt_time(dur)} {info['width']}x{info['height']} {info['fps']:.2f}fps", flush=True)

    # --- cuts
    print("  detecting cuts ...", flush=True)
    cuts = detect_cuts(scene_scores(video), a.threshold)
    bounds = [0.0] + [c["t"] for c in cuts] + [dur]
    shots = [round(b - a_, 3) for a_, b in zip(bounds, bounds[1:]) if b - a_ > 0.02]
    buckets = [0] * 10
    for c in cuts:
        buckets[min(9, int(c["t"] / max(dur, 0.01) * 10))] += 1

    # --- frames
    tw = 270 if vertical else 384
    print("  extracting frames ...", flush=True)
    vc.ff(["-i", str(video), "-vf", f"fps=24/{max(dur, 1):.3f},scale={tw}:-2,tile={'6x4' if vertical else '4x6'}",
           "-frames:v", "1", "-q:v", "4", str(out / "overview.jpg")])
    tmp = out / "_tmp"
    tmp.mkdir()
    hook_ts = [x * 0.5 for x in range(7) if x * 0.5 < dur]
    for i, t in enumerate(hook_ts):
        grab(video, t, tmp / f"h{i:04d}.jpg", tw)
    vc.ff(["-framerate", "1", "-i", str(tmp / "h%04d.jpg"), "-vf", f"tile={len(hook_ts)}x1:padding=4:color=white",
           "-frames:v", "1", "-q:v", "4", str(out / "hook.jpg")])
    # 1 fps sheets with a timestamp burned on each frame
    step = 1 if dur <= 240 else int(-(-dur // 240))
    cols, rows = (8, 4) if vertical else (6, 5)
    stamp = ("drawtext=text='%{pts\\:hms}':x=6:y=6:fontsize=h/14:fontcolor=white:box=1:boxcolor=black@0.65"
             f",scale={int(tw * 0.8)}:-2")
    try:
        vc.ff(["-i", str(video), "-vf", f"fps=1/{step},setpts=N*{step}/TB,{stamp},tile={cols}x{rows}:padding=4:color=white",
               "-q:v", "4", str(out / "seconds_%02d.jpg")])
    except SystemExit:  # ffmpeg without drawtext: same sheets, no timestamps
        vc.ff(["-i", str(video), "-vf", f"fps=1/{step},scale={int(tw * 0.8)}:-2,tile={cols}x{rows}:padding=4:color=white",
               "-q:v", "4", str(out / "seconds_%02d.jpg")])
    seconds = sorted(p.name for p in out.glob("seconds_*.jpg"))
    sample = cuts
    if len(cuts) > a.max_pairs:
        every = len(cuts) / a.max_pairs
        sample = [cuts[int(i * every)] for i in range(a.max_pairs)]
    k = 0
    for c in sample:
        grab(video, c["t"] - 0.12, tmp / f"p{k:04d}.jpg", tw)
        grab(video, c["t"] + 0.08, tmp / f"p{k + 1:04d}.jpg", tw)
        k += 2
    sheets = []
    if k:
        vc.ff(["-framerate", "1", "-i", str(tmp / "p%04d.jpg"), "-vf", "tile=4x3:padding=6:color=white",
               "-q:v", "4", str(out / "cuts_%02d.jpg")])
        sheets = sorted(p.name for p in out.glob("cuts_*.jpg"))
    shutil.rmtree(tmp, ignore_errors=True)

    # --- audio / speech
    print("  measuring audio ...", flush=True)
    speech = {}
    loud = lufs(video) if info["has_audio"] else None
    words = []
    if info["has_audio"] and not a.no_transcribe:
        cfg = vc.load_config()
        if cfg.get("whisper_backend") or (cfg.get("whisper_bin") and cfg.get("whisper_model")):
            from transcribe import transcribe_file
            words = transcribe_file(video, out / "transcript.json", a.lang).get("words", [])
        else:
            print("  (whisper not configured: skipping transcript)")
    if words:
        span = words[-1]["e"] - words[0]["s"]
        gaps = [b["s"] - a_["e"] for a_, b in zip(words, words[1:])]
        long_gaps = [(a_["e"], b["s"]) for a_, b in zip(words, words[1:]) if b["s"] - a_["e"] >= 0.35]
        speech = {"words": len(words), "wpm": round(len(words) / max(span, 1) * 60),
                  "speech_starts_at": round(words[0]["s"], 2),
                  "pauses_over_0.3s": sum(1 for g in gaps if g > 0.3),
                  "median_gap": round(statistics.median(gaps), 3) if gaps else 0}
        mv = volumedetect(video)
        gap_levels = [volumedetect(video, s + 0.05, min(e - s - 0.1, 1.0)) for s, e in long_gaps[:12]]
        gap_levels = [g for g in gap_levels if g is not None]
        if mv is not None and gap_levels:
            speech["overall_mean_db"] = mv
            speech["between_words_mean_db"] = round(statistics.median(gap_levels), 1)
            diff = mv - speech["between_words_mean_db"]
            speech["music_bed_guess"] = ("likely music/ambience bed ~%.0f dB under the voice" % diff
                                         if diff < 25 else "near silence between words (no music bed, or ducked hard)")

    data = {"file": str(video), "duration": dur, "width": info["width"], "height": info["height"],
            "fps": info["fps"], "orientation": info["orientation"], "integrated_lufs": loud,
            "cuts": cuts, "shots": {"count": len(shots), "avg": round(statistics.mean(shots), 2) if shots else dur,
                                    "median": round(statistics.median(shots), 2) if shots else dur,
                                    "min": min(shots) if shots else dur, "max": max(shots) if shots else dur},
            "cuts_per_minute": round(len(cuts) / max(dur, 1) * 60, 1), "cuts_per_tenth": buckets,
            "speech": speech, "sheets": {"overview": "overview.jpg", "hook": "hook.jpg", "cuts": sheets, "seconds": seconds,
                       "seconds_step": step, "seconds_per_sheet": cols * rows},
            "sampled_cuts": [c["t"] for c in sample]}
    vc.save_json(out / "analysis.json", data)

    md = [f"# Reference analysis: {name}", "",
          f"- file: {video}",
          f"- {vc.fmt_time(dur)}  {info['width']}x{info['height']}  {info['fps']:.2f} fps  ({info['orientation']})",
          f"- cuts: {len(cuts)} ({data['cuts_per_minute']}/min)  hard={sum(c['kind'] == 'hard' for c in cuts)} "
          f"soft(jump/punch-in)={sum(c['kind'] == 'soft' for c in cuts)}  flash/transition clusters={sum(1 for c in cuts if c.get('flash'))}",
          f"- shot length: avg {data['shots']['avg']}s, median {data['shots']['median']}s, "
          f"min {data['shots']['min']}s, max {data['shots']['max']}s",
          f"- cuts per 10% of runtime (pacing curve): {buckets}",
          f"- loudness: {loud} LUFS integrated" if loud is not None else "- loudness: n/a"]
    if speech:
        md += [f"- speech: {speech['words']} words, {speech['wpm']} wpm, starts at {speech['speech_starts_at']}s, "
               f"{speech['pauses_over_0.3s']} pauses >0.3s, median word gap {speech['median_gap']}s"]
        if "music_bed_guess" in speech:
            md.append(f"- audio bed: {speech['music_bed_guess']} (voice {speech['overall_mean_db']} dB, "
                      f"between words {speech['between_words_mean_db']} dB)")
    md += ["", "## Images to look at (in this order)", "", "- hook.jpg: 0.0s to 3.0s every 0.5s",
           "- overview.jpg: 24 evenly spaced frames, left-to-right, top-to-bottom",
           f"- {', '.join(seconds)}: 1 frame every {step}s ({cols * rows} per sheet, timestamp top-left). "
           "Use these for the scene-by-scene plan: what text/sticker/B-roll/zoom is on screen each second.",
           f"- {', '.join(sheets) or '(no cuts)'}: each row = 2 cuts, each cut = [before | after]; "
           "6 cuts per sheet in time order. Cut times below."]
    md += ["", "## Sampled cuts (sheet order)", ""]
    for i, c in enumerate(sample):
        md.append(f"- #{i + 1} sheet {i // 6 + 1}: {vc.fmt_time(c['t'])} ({c['kind']}, score {c['score']})")
    md += ["", "## All cut times", "", ", ".join(vc.fmt_time(c["t"], 1) for c in cuts) or "(none)"]
    if words:
        md += ["", "Transcript with timings: transcript.txt"]
    if not a.no_watch:
        import watch
        print("  watching (sound + on-screen text) ...", flush=True)
        w = watch.watch(video, out, words, [c["t"] for c in cuts], gemini=a.gemini)
        data["watch"] = w
        vc.save_json(out / "analysis.json", data)
        md += ["", "## Watched (read these too)", ""]
        snd = vc.load_json(out / "sound.json", {})
        if snd and not snd.get("note"):
            tp = snd.get("tempo") or {}
            hc = snd.get("hits_at_cuts") or []
            ht = snd.get("hits_at_text") or []
            md.append(f"- sound.md: music bed {snd.get('bed_under_voice_db')} dB under voice, hook boost "
                      f"{snd.get('hook_boost_db')} dB, tempo {tp.get('bpm')} BPM"
                      f"{' (steady)' if tp.get('steady_pulse') else ''}, cuts on beat {tp.get('cuts_on_beat')}, "
                      f"sound hits on {sum(h['hit'] for h in hc)}/{len(hc)} cuts and {sum(h['hit'] for h in ht)}/{len(ht)} "
                      f"text graphics, {len(snd.get('events') or [])} SFX candidates")
        elif snd:
            md.append(f"- sound.md: {snd['note']}")
        ons = vc.load_json(out / "onscreen.json", {})
        if ons:
            md.append(f"- onscreen.md: {len(ons.get('spans', []))} on-screen texts with time, position, size, colour"
                      if not ons.get("note") else f"- onscreen.md: {ons['note']}")
        if (out / "gemini.md").exists():
            md.append("- gemini.md: Gemini watched AND listened: music, every SFX, transitions, animations (verify on frames)")
        elif isinstance(w.get("gemini"), str):
            md.append(f"- Gemini: {w['gemini']}")
        else:
            md.append("- Gemini: off (Claude can't hear music/SFX type directly; turn on with --gemini for a full audio read)")
    (out / "analysis.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    print("\n".join(md[:12]))
    print(f"\nanalysis written to {out}\nNEXT: read analysis.md, sound.md, onscreen.md (and gemini.md if present), then look at "
          "hook.jpg, overview.jpg, every seconds_*.jpg and every cuts_*.jpg")


if __name__ == "__main__":
    main()
