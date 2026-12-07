# Setup details

`python SKILL/scripts/setup_check.py` reports what is missing and saves the paths it found to
`~/.video-editor/config.json` (keys: `ffmpeg`, `ffprobe`, `yt-dlp`, `whisper_bin`, `whisper_model`,
`whisper_backend`, `claude`). Override any of them with `--set key=value`.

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

## Dashboard chat
Needs the `claude` CLI (Claude Code) on PATH and logged in. The desktop app's Code tab and the terminal
version share the login. Check: `claude -p "hi"`.

## Speed notes
- whisper.cpp large-v3-turbo on Apple Silicon: about 1 minute per 10 minutes of audio. CPU-only Windows is
  slower; faster-whisper with `int8` is a good fallback. Set `faster_whisper_model` to `small` in the config
  for speed if accuracy is OK.
- Rendering a 15-minute 1080p video: a few minutes the first time. Revisions only re-encode changed
  segments.
