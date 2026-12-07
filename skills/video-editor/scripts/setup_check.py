#!/usr/bin/env python3
"""Check (and remember) the tools the video-editor skill needs.

  python setup_check.py                 # check everything, save found paths to ~/.video-editor/config.json
  python setup_check.py --download-model   # download whisper.cpp large-v3-turbo model (~1.6 GB)
  python setup_check.py --set whisper_model=/path/to/ggml-large-v3-turbo.bin
"""
import argparse
import platform
import shutil
import subprocess
import sys
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import vecommon as vc  # noqa: E402

MODEL_URL = "https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-large-v3-turbo.bin"
MODEL_NAME = "ggml-large-v3-turbo.bin"

HINTS = {
    "Darwin": {
        "ffmpeg": "brew install ffmpeg",
        "yt-dlp": "brew install yt-dlp",
        "whisper": "brew install whisper-cpp   then: python setup_check.py --download-model",
    },
    "Windows": {
        "ffmpeg": "winget install Gyan.FFmpeg   (full build, includes libass for burned captions)",
        "yt-dlp": "winget install yt-dlp.yt-dlp",
        "whisper": "Download whisper-bin-x64.zip from github.com/ggml-org/whisper.cpp/releases, unzip, then:\n"
                   "      python setup_check.py --set whisper_bin=C:\\path\\to\\whisper-cli.exe --download-model\n"
                   "      (or simpler: pip install faster-whisper)",
    },
    "Linux": {
        "ffmpeg": "sudo apt install ffmpeg",
        "yt-dlp": "pip install -U yt-dlp",
        "whisper": "build whisper.cpp (github.com/ggml-org/whisper.cpp) or: pip install faster-whisper",
    },
}


def ok(label, detail=""):
    print(f"  [OK]   {label} {detail}")


def bad(label, hint):
    print(f"  [MISS] {label}\n         -> {hint}")


def find_whisper_bin(cfg):
    if cfg.get("whisper_bin") and Path(cfg["whisper_bin"]).exists():
        return cfg["whisper_bin"]
    for name in ("whisper-cli", "whisper-cpp", "whisper-cli.exe"):
        p = shutil.which(name)
        if p:
            return p
    return None


def find_model(cfg):
    cands = []
    if cfg.get("whisper_model"):
        cands.append(Path(cfg["whisper_model"]))
    home = Path.home()
    for d in [vc.CONFIG_DIR / "models", home / ".cache" / "whisper", home / "whisper.cpp" / "models",
              Path("/opt/homebrew/share/whisper-cpp/models"), Path("/usr/local/share/whisper-cpp/models")]:
        cands += [d / MODEL_NAME, d / "ggml-large-v3.bin", d / "ggml-medium.bin", d / "ggml-small.bin"]
    for c in cands:
        if c.exists() and c.stat().st_size > 10_000_000:
            return str(c)
    return None


def download_model():
    dest = vc.CONFIG_DIR / "models" / MODEL_NAME
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists() and dest.stat().st_size > 1_000_000_000:
        print(f"model already present: {dest}")
        return str(dest)
    print(f"downloading {MODEL_URL}\n  -> {dest}")
    tmp = dest.with_suffix(".part")

    def hook(blocks, bs, total):
        if total > 0:
            pct = min(100, blocks * bs * 100 // total)
            print(f"\r  {pct}%", end="", flush=True)

    urllib.request.urlretrieve(MODEL_URL, tmp, hook)
    print()
    tmp.replace(dest)
    return str(dest)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--download-model", action="store_true")
    ap.add_argument("--set", action="append", default=[], help="key=value to store in config")
    a = ap.parse_args()

    cfg = vc.load_config()
    for kv in a.set:
        k, v = kv.split("=", 1)
        cfg[k.strip()] = v.strip()
    if a.download_model:
        cfg["whisper_model"] = download_model()

    osname = platform.system()
    hints = HINTS.get(osname, HINTS["Linux"])
    print(f"video-editor setup check ({osname})\n")
    all_ok = True

    for tool in ("ffmpeg", "ffprobe"):
        p = cfg.get(tool) if cfg.get(tool) and Path(cfg[tool]).exists() else shutil.which(tool)
        if p:
            cfg[tool] = p
            ok(tool, p)
        else:
            all_ok = False
            bad(tool, hints["ffmpeg"])

    if cfg.get("ffmpeg"):
        filters = subprocess.run([cfg["ffmpeg"], "-hide_banner", "-filters"], capture_output=True, text=True).stdout
        if " subtitles " in filters:
            ok("ffmpeg libass", "(can burn captions)")
        else:
            all_ok = False
            bad("ffmpeg libass (burned captions)", "install the FULL ffmpeg build. " + hints["ffmpeg"])

    p = cfg.get("yt-dlp") if cfg.get("yt-dlp") and Path(cfg["yt-dlp"]).exists() else shutil.which("yt-dlp")
    if p:
        cfg["yt-dlp"] = p
        ok("yt-dlp", p)
    else:
        all_ok = False
        bad("yt-dlp (download reference videos)", hints["yt-dlp"])

    wb, wm = find_whisper_bin(cfg), find_model(cfg)
    backend = None
    if wb and wm:
        cfg["whisper_bin"], cfg["whisper_model"] = wb, wm
        backend = "whisper.cpp"
        ok("whisper.cpp", f"{wb}\n         model: {wm}")
    else:
        try:
            import faster_whisper  # noqa: F401
            backend = "faster-whisper"
            ok("faster-whisper (python)", "")
        except Exception:
            if shutil.which("whisper"):
                backend = "openai-whisper"
                ok("openai-whisper CLI", shutil.which("whisper"))
    if not backend:
        all_ok = False
        if wb and not wm:
            bad("whisper model", "python setup_check.py --download-model")
        else:
            bad("whisper (transcription + captions)", hints["whisper"])
    cfg["whisper_backend"] = backend

    p = shutil.which("claude")
    if p:
        cfg["claude"] = p
        ok("claude CLI", f"{p}  (powers the dashboard chat)")
    else:
        print("  [info] claude CLI not on PATH: dashboard chat disabled (notes still work).\n"
              "         Install: npm install -g @anthropic-ai/claude-code")

    # graphics layer: Playwright + a Chromium it can launch
    try:
        import playwright  # noqa: F401
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import graphics as gx
        from playwright.sync_api import sync_playwright
        launched = None
        with sync_playwright() as pw:
            for opts in gx.launch_options():
                try:
                    b = pw.chromium.launch(**opts)
                    b.close()
                    launched = opts.get("executable_path", "playwright chromium")
                    break
                except Exception:
                    continue
        if launched:
            ok("graphics (Playwright + Chromium)", str(launched))
        else:
            bad("graphics: Chromium", "python -m playwright install chromium")
    except ImportError:
        bad("graphics (text animations, stickers, motion graphics)",
            "pip install playwright && python -m playwright install chromium")

    # watching references (optional: skipped with a note when missing)
    try:
        import numpy  # noqa: F401
        ok("watch: hearing (numpy)", "music bed, BPM, SFX at cuts/text")
    except ImportError:
        print("  [optional] watch: hearing skipped until: pip install numpy")
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import watch
    eng = watch.ocr_engine()
    if eng:
        ok("watch: reading on-screen text", eng)
    else:
        print("  [optional] watch: on-screen text skipped until: pip install rapidocr-onnxruntime")
    if watch.gemini_key():
        ok("watch: Gemini key found", "used with --gemini" + (" and by default" if cfg.get("watch_gemini") else ""))
    else:
        print("  [optional] watch: no Gemini key. For a full audio read (music style, every SFX) put\n"
              f"             GEMINI_API_KEY=... in {vc.CONFIG_PATH.parent / '.env'} (free: https://aistudio.google.com/apikey)")

    vc.save_config(cfg)
    print(f"\nconfig saved: {vc.CONFIG_PATH}")
    print("READY" if all_ok else "NOT READY: install the missing pieces above, then run this again.")
    sys.exit(0 if all_ok else 2)


if __name__ == "__main__":
    main()
