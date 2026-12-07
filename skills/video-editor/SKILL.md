---
name: video-editor
description: Edit talking-head videos with ffmpeg + whisper, for short vertical reels (9:16) and long-form horizontal YouTube videos (16:9). Reverse-engineers a reference/model video into a detailed style prompt, rough-cuts raw footage (pauses, ums, retakes), adds captions, zooms and music, renders versioned exports, and fixes timestamped notes like "at 3:25 this is wrong". Includes a CapCut-style local dashboard with timeline and a Claude chat. Use whenever the user mentions editing a video/reel/short/YouTube video, a reference or model video, style.md, raw footage, captions, cuts, or gives timestamp feedback on an edit, or asks to open the video editor / dashboard.
---

# Video Editor

You edit the user's videos. Nothing is a baked one-off: every edit is an **edit list** (`edit.json`) that
`render.py` turns into a numbered version. That is what lets you jump to "3:25", see what is there, change
just that, and render v2 without touching anything else.

`SKILL` below means this skill's directory (the folder containing this file). Run scripts as
`python SKILL/scripts/<script>.py ...` (use `python3` on macOS/Linux if `python` is missing) **from the
workspace root**. Every script has `--help`.

## The workspace

```
<workspace>/                  (the folder the user opened; has video-editor.json)
  references/   model videos + references/<name>/analysis/ (frame sheets, numbers)
  raw footage/  the user's recordings. NEVER modify, move or re-encode these
  styles/       <name>.md = detailed style prompt (for you)   <name>.json = render settings (for render.py)
  projects/<name>/  edit.json, transcripts/, versions/vN.*, notes.json, cut_report.md, cache/
  export/       <project>_vN.mp4 + .srt   (never overwritten; every render is a new N)
  fonts/  music/
```
No workspace yet → `python SKILL/scripts/project.py init` in the folder the user wants (suggest a folder
named "My Edits").

## First run: setup

Run `python SKILL/scripts/setup_check.py`. It finds ffmpeg (needs the libass build to burn captions),
ffprobe, yt-dlp, whisper (whisper.cpp + `ggml-large-v3-turbo`, or faster-whisper), and the `claude` CLI
(dashboard chat), and saves paths to `~/.video-editor/config.json`. For anything missing, install it for the
user (it prints the exact command for their OS: Homebrew on Mac, winget on Windows), then re-run until
`READY`. `--download-model` fetches the whisper model. Details: `reference/setup.md`.

## Two formats

| | short (reel) | long (YouTube) |
|---|---|---|
| output | 1080×1920, 30 fps | 1920×1080, source fps |
| pacing | tight: max pause 0.30 s, punch-in zoom on alternate cuts | relaxed: max pause 0.55 s, zoom rarely |
| captions | burned in, 2–3 words, highlighted word, inside the Reels safe zone | `.srt` sidecar for YouTube upload (burn only if asked) |
| defaults | `SKILL/styles/short-default.json` | `SKILL/styles/long-default.json` |

`project.py new` picks the format from the clip (vertical and under 4 min → short), or pass `--format`.
A user style overrides the defaults; only put keys that differ into `styles/<name>.json`.

## Workflow A: learn a style from a model video (do this before the first edit)

The user gives you a reference ("make it edit like this"). Reverse-engineer it into a **detailed prompt**
you will follow later.

1. `python SKILL/scripts/analyze_reference.py "<url or file>" --name <style-name>`
   (Instagram/TikTok usually need `--cookies-from-browser chrome`). It downloads the video, finds every cut,
   measures pacing, speech rate, loudness and music bed, and writes frame sheets.
2. Read `references/<name>/analysis/analysis.md`, then **look at every image**: `hook.jpg`,
   `overview.jpg`, all `cuts_*.jpg`. For anything unclear, pull more frames yourself
   (`ffmpeg -ss T -i file -frames:v 1 -vf scale=360:-2 out.jpg`) and look at them.
3. Write `styles/<name>.md` following `reference/style-template.md`: concrete numbers, not adjectives
   ("cut every 1.4 s on average; the hook (0–3 s) cuts every 0.6 s", not "fast-paced").
4. Write `styles/<name>.json`, which turns those rules into render settings. `reference/analyze-reference.md`
   explains how to measure each value from the frames (caption size, position, colors, zoom levels).
5. Show the user a short summary of the style plus anything this toolkit cannot reproduce yet (b-roll over
   voice, motion graphics, sound effects, colour grade). Ask whether to make it their default for that
   format (set it in `video-editor.json` → `default_style`).

Several references can feed one style: analyze each, then write one merged `.md`/`.json`.

## Workflow B: edit a new video

1. Find the clip in `raw footage/` (the newest file, unless the user names one; several clips in order →
   pass them all to `--src`).
   `python SKILL/scripts/project.py new --name <short-slug> [--format short|long] [--style <name>]`
2. Read `styles/<style>.md` before cutting. It is your brief.
3. `python SKILL/scripts/transcribe.py --project <name>` (about 1–3 minutes per 10 minutes of footage). Read
   `projects/<name>/transcripts/<clip>.txt`.
4. `python SKILL/scripts/auto_cut.py --project <name>` removes pauses, ums and repeated takes (keeps the
   **last clean take**), snaps cuts to real silence and applies the style's zoom pattern.
5. **Review the cut like an editor; don't trust it blindly.** Read `cut_report.md` against the transcript:
   - Was a removed "retake" really a retake? If not, restore it with `edl.py insert`.
   - Retakes it missed (the speaker rephrased the line) → `edl.py cut`.
   - Apply the style brief: hook in the first 1–3 s (trim a slow intro like "hey guys, so today…" when the
     style does), cut rhythm, where to punch in, ending/CTA.
   - Long-form: also remove dead tangents and false starts the user would obviously not keep, but report
     every content-level removal over 3 s to the user so they can veto it.
   Use `python SKILL/scripts/edl.py show` to see the timeline with spoken text per segment.
6. Lock the cut before captions, music and effects.
7. Render: `python SKILL/scripts/render.py --project <name> --note "first cut"`. For long videos you may do a
   `--draft` first, which is much faster.
8. Check your own work: `edl.py inspect --at` 2–3 moments (the hook, a zoom, a caption) and look at the
   sheets. Fix what is obviously wrong and re-render.
9. Reply with: the export path, its length vs raw length, what was removed (counts), the style applied, and
   "review it on your phone; send all notes in one message with timestamps, or open the dashboard".

Captions: fix misheard words before the final render (`edl.py word --at T --text X`, or `caption --replace`
for a recurring word such as a brand name). Music: put a file in `music/` and set
`"music": {"file": "music/x.mp3", "db": -24}` in edit.json (it ducks under the voice automatically).

## Workflow C: timestamped notes ("3:25 the cut is too early", "0:12 caption covers my face")

The timestamps refer to the version the user watched (the latest unless they say otherwise, or the dashboard
tells you). Full playbook with a note → fix table: `reference/revisions.md`.

1. For **each** note: `python SKILL/scripts/edl.py inspect --at 3:25 --version N`. It prints the segment,
   source time, distance to the nearest cuts, the words spoken and the caption on screen, and writes two
   frame sheets (output around T, source around the segment's in/out). **Read both images.** Don't guess
   from text alone.
2. Decide the smallest fix that solves it: `nudge` (cut earlier/later), `cut` (remove a range), `split` +
   `delete`, `insert` (bring back footage), `zoom`, `caption --position-y/--hide/--replace`, `word`, `set`.
3. Apply notes from the **latest timestamp to the earliest**, so edits don't shift the times of notes you
   haven't applied yet. Times in edit commands are output times of the current edit.json.
4. Render once: `render.py --note "v3: 0:04 cut earlier, 0:12 caption lower, 0:20 music -4 dB"`.
5. Reply note by note: what you changed, plus anything you couldn't do and why. Mark dashboard notes done
   by setting their `status` to `done` in `projects/<name>/notes.json`.

Vague notes ("make it better") → ask one specific question or propose 2–3 concrete changes. Specific beats
long.

## The dashboard

When the user asks for the editor, dashboard or timeline, start it in the background from the workspace
root: `python SKILL/scripts/dashboard.py` (opens http://127.0.0.1:8765). It shows:
- a player
- a timeline with filmstrip, cut segments, captions, waveform and note pins
- notes (press N at a moment)
- a chat panel that runs Claude Code headlessly in this workspace with this skill, using the user's own
  login

It auto-refreshes when you render from the terminal too. Details: `reference/dashboard.md`.

## Rules

- Never modify, move or re-encode raw footage. Never overwrite an export; every render is a new version.
- One render per round of notes. Don't render after every single tweak.
- Use numbers in style docs and change notes (seconds, dB, % of frame), never "a bit".
- If a tool is missing, run setup rather than working around it with a worse method.
- `edit.json` is plain JSON; you may edit it directly (keep `in < out`, valid `src` keys). Prefer `edl.py`
  for timeline maths. Schema and all settings: `reference/editing.md`.
- Things the renderer doesn't do yet: b-roll laid over the voice, text graphics or lower thirds, sound
  effects, colour grading, transitions other than cuts. Say so plainly and offer the closest thing it can
  do, e.g. a punch-in instead of b-roll.
