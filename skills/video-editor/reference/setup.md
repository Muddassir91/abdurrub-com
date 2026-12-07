# Setup details

`python SKILL/scripts/setup_check.py` reports what is missing and saves the paths it found to
`~/.video-editor/config.json` (keys: `ffmpeg`, `ffprobe`, `yt-dlp`, `whisper_bin`, `whisper_model`,
`whisper_backend`, `claude`, optional `chromium_path`). Override any of them with `--set key=value`.

Graphics (text animations, stickers, motion graphics) need Playwright and a Chromium:
`pip install playwright && python -m playwright install chromium`.

**Watching references** (`watch.py`, run by analyze_reference): `pip install numpy rapidocr-onnxruntime`
(hearing: music bed, BPM, SFX; reading: on-screen text). Both are optional; without them those parts are
skipped with a note. Optional **Gemini** (watches AND listens, so it can name the music style and every
SFX): get a free key at https://aistudio.google.com/apikey and save it as one line,
`GEMINI_API_KEY=...`, in `~/.video-editor/.env` (on macOS/Linux, then `chmod 600 ~/.video-editor/.env`).
Never paste the key into the chat. Videos analysed with `--gemini` are uploaded to Google and deleted again
after the answer. Optional settings in `~/.video-editor/config.json`: `"watch_gemini": true` (always use
it), `"gemini_model": "..."` (default: a current Flash model; it falls back to the newest one automatically). An installed Google Chrome / Edge also
works (found automatically, or `--set chromium_path=...`). Without it everything else still works; overlays of
HTML types fail with a clear message.

## macOS (Homebrew)
```
brew install ffmpeg yt-dlp whisper-cpp
python3 SKILL/scripts/setup_check.py --download-model     # ~1.6 GB, into ~/.video-editor/models
```
Homebrew's ffmpeg includes libass (needed to burn captions).

## Windows
```
winget install Gyan.FFmpeg          # the full build: includes libass
winget install yt-dlp.yt-dlp
```
Transcription, either:
- **faster-whisper** (simplest): `pip install faster-whisper`. Uses the `large-v3-turbo` model, downloaded
  automatically on first use.
- **whisper.cpp**: download `whisper-bin-x64.zip` from the whisper.cpp GitHub releases, unzip, then
  `python SKILL\scripts\setup_check.py --set whisper_bin=C:\path\whisper-cli.exe --download-model`

Open a NEW terminal after winget installs so PATH updates, then re-run setup_check.

## Linux
`sudo apt install ffmpeg`, `pip install -U yt-dlp faster-whisper` (or build whisper.cpp).

## Languages
`large-v3-turbo` is multilingual (Hindi, Urdu, Hinglish, Arabic, ...). Pass `--lang hi` (etc.) to
transcribe.py when auto-detect picks the wrong language. Whisper writes Hindi in Devanagari; for Roman-script
Hinglish captions, rewrite the words in `Projects/P/transcripts/*.json` (keep the timings) or use
`edl.py word`, and write the rule into the brand kit.

## Dashboard chat
Needs the `claude` CLI (Claude Code) on PATH and logged in. The desktop app's Code tab and the terminal
version share the login. Check: `claude -p "hi"`.

## Speed notes
- whisper.cpp large-v3-turbo on Apple Silicon: about 1 minute per 10 minutes of audio. CPU-only Windows is
  slower; faster-whisper with `int8` is a good fallback. Set `faster_whisper_model` to `small` in the config
  for speed if accuracy is OK.
- Rendering a 15-minute 1080p video: a few minutes the first time. Revisions only re-encode changed
  segments.
