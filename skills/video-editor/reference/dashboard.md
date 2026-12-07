# Dashboard

Start it from the workspace root, in the background (it keeps running):

```
python SKILL/scripts/dashboard.py            # opens http://127.0.0.1:8765 (next free port if busy)
python SKILL/scripts/dashboard.py --no-browser --port 8800
```

Local only (binds to 127.0.0.1). Stop it with Ctrl+C, or by killing the process.

## What the user sees
- **Left**: project info, versions (click to switch), raw footage / references / exports (click to
  preview), styles.
- **Centre**: the player. Space = play/pause, ←/→ = one frame, Shift+←/→ = 1 s, CC toggle (shows .srt
  captions over long-form versions where they aren't burned in).
- **Timeline**: filmstrip, cut segments (hover shows source in/out and text; ⤢ marks a zoom), captions,
  waveform, note pins. Click or drag to scrub, Ctrl+wheel or the slider to zoom.
- **Notes**: pause, press **N**, type, Enter. "Send open notes to Claude" sends them all in one message with
  the version and timestamps, so Claude follows the revision workflow and renders the next version.
- **Chat**: a headless `claude -p` session in the workspace (`--permission-mode acceptEdits`, allowed to run
  python/ffmpeg/yt-dlp/whisper; resumes the same session per project; "fresh session" checkbox to start
  over). Every message carries the active project, the version being viewed and the playhead time.
  Timestamps in replies are clickable.
- **Header**: Render draft / Render final (runs render.py directly), the cut report, an "unrendered changes"
  badge when edit.json differs from the latest version.

It polls every 2.5 s, so renders done from a terminal Claude session show up automatically, with a toast when
a new version is ready.

## Files it writes
`projects/P/notes.json` (notes: id, version, t, text, status open|sent|done), `projects/P/dashboard.json`
(the chat session id), `projects/P/dashboard_chat.json` (chat history shown in the panel).

## Troubleshooting
- "claude CLI missing": install Claude Code, make sure `claude` runs in a terminal, re-run setup_check.
- Chat fails right away with a resume error: it clears the stale session id automatically; send again.
- Video won't seek: the server supports HTTP range requests; try a hard refresh.
