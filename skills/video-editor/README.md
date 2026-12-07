# video-editor: a Claude Code skill

Edit reels (9:16) and YouTube videos (16:9) by talking to Claude. It learns a style from a model video,
cuts your raw footage, adds captions, zooms and music, renders v1, v2, v3…, and fixes notes like
"3:25 this cut is too early". It comes with a CapCut-style dashboard that has a Claude chat built in.

## Install (one time, about 30 minutes including tools)

1. **Put the skill where Claude Code finds it**: copy this `video-editor` folder to
   - macOS: `~/.claude/skills/video-editor`
   - Windows: `C:\Users\<you>\.claude\skills\video-editor`

   Or open Claude Code in any folder and say:
   *"Download the `skills/video-editor` folder from my GitHub repo muddassir91/abdurrub-com
   (branch `claude/nifty-knuth-xxsix9`) and install it into my personal skills folder."*

2. **Make your editing folder**, e.g. `Documents/My Edits`, and open it in Claude Code (desktop app → Code
   tab → choose the folder, or `cd "My Edits" && claude` in a terminal).

3. Say: **"Set up the video editor."** Claude creates the folders (`references`, `raw footage`, `export`,
   `styles`…) and installs and tests ffmpeg, whisper and yt-dlp for your computer.

## Use

| You say | What happens |
|---|---|
| "Learn this style: <reel link>. Call it punchy." | Downloads it, finds every cut, studies captions, zooms and pacing, writes `styles/punchy.md` (a detailed editing prompt) and `styles/punchy.json` |
| "Learn this YouTube style for long videos: <link>. Call it yt-main." | Same for long-form |
| (drop a clip in `raw footage`) "Edit my new clip as a reel." | Transcribes, cuts pauses/ums/retakes (keeps your last clean take), captions, zooms → `export/<name>_v1.mp4` + `.srt` |
| "Edit the new recording as a long YouTube video." | 16:9, relaxed pacing, `.srt` captions for upload |
| "0:04 cut earlier, I look away. 3:25 this part isn't right. 5:10 caption covers my face." | Looks at the frames at each timestamp, fixes just those spots → v2 |
| "Open the video editor." | Starts the dashboard in your browser |

**Recording tips:** shoot vertical for reels and horizontal for YouTube. Audio matters more than the
camera. Fluffed a line? Pause, then say the whole line again; the last clean take is kept. Never edit the
original file.

## Dashboard

`python ~/.claude/skills/video-editor/scripts/dashboard.py`, run from your editing folder (or just ask
Claude to open it):
- player with frame stepping
- timeline with thumbnails, cuts, captions, waveform and note pins
- press **N** to drop a note at the current moment
- **Send notes to Claude** turns all your notes into the next version
- a chat panel connected to Claude Code (your normal Claude login; no extra API key)

## Honest limits (for now)

It does cuts, punch-in zooms, reframing, burned or `.srt` captions, music with ducking, and loudness. It does
**not** yet do b-roll over your voice, text graphics, sound effects, colour grading or transitions;
Claude will tell you when a reference uses those.
