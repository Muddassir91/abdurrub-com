#!/usr/bin/env python3
"""Word-level transcription with whisper.cpp (preferred), faster-whisper or openai-whisper.

  python transcribe.py --project NAME            # all sources of the project (skips ones already done)
  python transcribe.py --src "Raw/My Video/clip.mp4" --out a.json
  options: --lang en|auto  --force

Output JSON: {"src", "backend", "lang", "duration", "words": [{"w","s","e"}]}
A readable .txt (one phrase per line with timestamps) is written next to it.
"""
import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import vecommon as vc  # noqa: E402

FILLER_PROMPT = "Umm, so, uh, I mean, like, you know, hmm. Okay, let's go."
NOISE_RE = re.compile(r"^\s*[\[\(].*[\]\)]\s*$|^\s*[♪*]+\s*$")


def extract_wav(src: Path, wav: Path):
    vc.ff(["-i", str(src), "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(wav)])


def via_whisper_cpp(wav: Path, lang: str, cfg: dict) -> list:
    with tempfile.TemporaryDirectory() as td:
        base = Path(td) / "out"
        threads = str(max(2, (os.cpu_count() or 4) - 1))
        cmd = [cfg["whisper_bin"], "-m", cfg["whisper_model"], "-f", str(wav), "-ml", "1", "-sow",
               "-oj", "-of", str(base), "-l", lang, "-t", threads, "--prompt", FILLER_PROMPT]
        res = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
        if res.returncode != 0 or not base.with_suffix(".json").exists():
            vc.die("whisper.cpp failed:\n" + (res.stderr or "")[-2000:])
        data = json.loads(base.with_suffix(".json").read_text(encoding="utf-8", errors="replace"))
    words = []
    for seg in data.get("transcription", []):
        text = seg.get("text", "")
        if not text.strip() or NOISE_RE.match(text):
            continue
        s = seg["offsets"]["from"] / 1000.0
        e = seg["offsets"]["to"] / 1000.0
        if words and not text.startswith(" ") and not text.startswith(" "):
            # sub-word piece: glue onto previous word
            words[-1]["w"] += text.strip()
            words[-1]["e"] = max(words[-1]["e"], e)
            continue
        words.append({"w": text.strip(), "s": s, "e": max(e, s + 0.02)})
    return words


def via_faster_whisper(wav: Path, lang: str, cfg: dict) -> list:
    from faster_whisper import WhisperModel
    model = WhisperModel(cfg.get("faster_whisper_model", "large-v3-turbo"), device="auto",
                         compute_type=cfg.get("faster_whisper_compute", "int8"))
    segs, _ = model.transcribe(str(wav), language=None if lang == "auto" else lang, word_timestamps=True,
                               initial_prompt=FILLER_PROMPT, vad_filter=False)
    words = []
    for s in segs:
        for w in s.words or []:
            if w.word.strip():
                words.append({"w": w.word.strip(), "s": float(w.start), "e": float(w.end)})
    return words


def via_openai_whisper(wav: Path, lang: str, cfg: dict) -> list:
    with tempfile.TemporaryDirectory() as td:
        cmd = ["whisper", str(wav), "--model", cfg.get("openai_whisper_model", "turbo"), "--word_timestamps", "True",
               "--output_format", "json", "--output_dir", td, "--initial_prompt", FILLER_PROMPT]
        if lang != "auto":
            cmd += ["--language", lang]
        vc.run(cmd)
        data = json.loads((Path(td) / (wav.stem + ".json")).read_text(encoding="utf-8"))
    words = []
    for s in data.get("segments", []):
        for w in s.get("words", []):
            if w["word"].strip():
                words.append({"w": w["word"].strip(), "s": float(w["start"]), "e": float(w["end"])})
    return words


def clean(words: list) -> list:
    out = []
    for w in words:
        if NOISE_RE.match(w["w"]):
            continue
        w = {"w": w["w"], "s": round(w["s"], 3), "e": round(w["e"], 3)}
        if out and w["s"] < out[-1]["s"]:
            w["s"] = out[-1]["s"]
        if w["e"] <= w["s"]:
            w["e"] = round(w["s"] + 0.05, 3)
        out.append(w)
    # whisper word ends often overlap the next start; clip them
    for a, b in zip(out, out[1:]):
        if a["e"] > b["s"]:
            a["e"] = max(a["s"] + 0.02, b["s"])
    return out


def phrases_text(words: list, gap: float = 0.6) -> str:
    lines, cur = [], []
    for w in words:
        if cur and (w["s"] - cur[-1]["e"] > gap or re.search(r"[.!?]$", cur[-1]["w"])):
            lines.append(f"[{vc.fmt_time(cur[0]['s'], 1)}-{vc.fmt_time(cur[-1]['e'], 1)}] " + " ".join(x["w"] for x in cur))
            cur = []
        cur.append(w)
    if cur:
        lines.append(f"[{vc.fmt_time(cur[0]['s'], 1)}-{vc.fmt_time(cur[-1]['e'], 1)}] " + " ".join(x["w"] for x in cur))
    return "\n".join(lines) + "\n"


def transcribe_file(src: Path, out_json: Path, lang: str = "auto", force: bool = False) -> dict:
    src = Path(src)
    if out_json.exists() and not force:
        data = vc.load_json(out_json)
        print(f"transcript exists: {out_json} ({len(data.get('words', []))} words)")
        return data
    cfg = vc.load_config()
    backend = cfg.get("whisper_backend")
    if not backend:
        if cfg.get("whisper_bin") and cfg.get("whisper_model"):
            backend = "whisper.cpp"
        else:
            vc.die("no whisper backend configured. Run: python setup_check.py")
    info = vc.probe(src)
    if not info["has_audio"]:
        data = {"src": str(src), "backend": None, "lang": lang, "duration": info["duration"], "words": []}
        vc.save_json(out_json, data)
        return data
    print(f"transcribing {src.name} ({vc.fmt_time(info['duration'])}) with {backend} ...", flush=True)
    with tempfile.TemporaryDirectory() as td:
        wav = Path(td) / "audio.wav"
        extract_wav(src, wav)
        fn = {"whisper.cpp": via_whisper_cpp, "faster-whisper": via_faster_whisper,
              "openai-whisper": via_openai_whisper}[backend]
        words = clean(fn(wav, lang, cfg))
    data = {"src": str(src), "backend": backend, "lang": lang, "duration": info["duration"], "words": words}
    vc.save_json(out_json, data)
    out_json.with_suffix(".txt").write_text(phrases_text(words), encoding="utf-8")
    print(f"  {len(words)} words -> {out_json}")
    return data


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root")
    ap.add_argument("--project")
    ap.add_argument("--src")
    ap.add_argument("--out")
    ap.add_argument("--lang", default="auto")
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args()
    if a.src:
        src = Path(a.src).resolve()
        out = Path(a.out) if a.out else src.with_suffix(".words.json")
        transcribe_file(src, out, a.lang, a.force)
        return
    ws = vc.find_workspace(a.root)
    proj = vc.resolve_project(ws, a.project)
    edl = vc.load_json(proj / "edit.json")
    for key in edl["sources"]:
        sp = vc.src_path(ws, edl, key)
        transcribe_file(sp, vc.transcript_path(proj, sp), a.lang, a.force)


if __name__ == "__main__":
    main()
