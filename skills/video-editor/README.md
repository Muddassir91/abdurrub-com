# video-editor: a Claude Code skill

Edit polished reels (9:16) and YouTube videos (16:9) by talking to Claude. It learns your style from
reference videos and from your own approved videos into a **brand kit**, then:
- cuts your raw footage and cleans your voice
- adds word-by-word captions, animated text, stickers, B-roll, motion graphics, sound effects and music
- shows you a **storyboard** to approve beat by beat
- fixes notes like "3:25 this cut is too early"
- exports only when you approve

Every round of feedback is written into the brand kit, so each video needs fewer notes than the last. It
comes with a CapCut-style dashboard that has a Claude chat built in.

## Install (one time, about 30 minutes including tools)

1. **Put the skill where Claude Code finds it**: copy this `video-editor` folder to
   - macOS: `~/.claude/skills/video-editor`
   - Windows: `C:\Users\<you>\.claude\skills\video-editor`

   Or open Claude Code in any folder and say:
   *"Download the `skills/video-editor` folder from my GitHub repo muddassir91/abdurrub-com
   (branch `claude/nifty-knuth-xxsix9`) and install it into my personal skills folder."*

2. Open Claude Code in your Documents folder and say: **"Set up the video editor in a folder called
   Video Studio."** Claude installs and tests what it needs (ffmpeg, whisper, yt-dlp, Playwright for
   graphics) and creates this:

```
Video Studio/
  References/        videos by others you want to learn from
  Approved Videos/   your own best videos (Claude learns your style from these)
  Brand Kit/         brand-kit.md: your rule book (fonts, colours, rules, everything learned from feedback)
  Raw/               one folder per video: Raw/Day 6 Claude Editor/ with the clip + its screen recordings
  Assets/            Avatars, Stickers, B-rolls, Music, SFX (starter sounds included), Fonts, Logos
  Projects/          Claude's working files and drafts
  Exports/           only the versions you approved
```

3. Fill in the top of `Brand Kit/brand-kit.md` (your handle, audience, font, colours) and put your font file
   in `Assets/Fonts`.

## Use

| You say | What happens |
|---|---|
| "Learn this style: <reel link>. Call it punchy." | Downloads it and **watches** it second by second: cuts, captions, every on-screen text, stickers, B-roll, zooms. It also **listens**: music level, tempo and drops, cuts on the beat, and which sound effects land on which cuts and text. Then it writes a detailed style prompt into the Brand Kit |
| "Learn this style with Gemini: <link>" | Also lets Google Gemini watch and listen to the whole video: music genre and mood, every SFX with its timestamp, transitions and animations. Needs a free Gemini key (see `reference/setup.md`). The video is sent to Google |
| "Learn from my approved videos." | Same for your own videos in `Approved Videos/`; the common parts become brand-kit rules |
| "Edit Day 6 as a reel." | Transcribes, cuts pauses/ums/retakes (keeps your last clean take), cleans the voice, plans 2–4 s beats, builds captions, graphics, B-roll, SFX and music, checks its own work, then renders draft 1 |
| "Edit Day 6 as a long YouTube video." | 16:9; your face in a panel on the right, visuals on the left; `.srt` captions for upload |
| "0:04 cut earlier. 3:25 this isn't right. The sticker at 0:12 covers my face." | Looks at the frames at each timestamp and fixes only those spots → next draft |
| "Approve it." | Final render → `Exports/`, and the lessons from this round go into the brand kit |
| "Write the publish package." | YouTube titles, description with chapters, tags; Instagram caption with hashtags |
| "Open the video editor." | Starts the dashboard in your browser |

**Recording tips:** shoot vertical for reels and horizontal for YouTube. Audio matters more than the
camera. Fluffed a line? Pause, then say the whole line again; the last clean take is kept. Put screen
recordings for that video in the same Raw folder.

**Feedback tips:** say *why* ("too busy, I lose the point"), not only *what*. The reason is what Claude
saves as a rule. Send screenshots of looks you like.

## Dashboard

Ask Claude to "open the video editor", or run `python ~/.claude/skills/video-editor/scripts/dashboard.py`
from your Video Studio folder. It has:
- a player with frame stepping
- a timeline with thumbnails, cuts, captions, graphics, SFX, waveform and note pins
- **Storyboard** cards, each with Approve / Reject / Feedback
- press **N** to leave a note at the current moment
- a QA sheet (one frame per second, with your face area marked)
- **Approve & export**
- a chat panel connected to Claude Code (your normal Claude login; no extra API key)

## Honest limits

It handles:
- cuts, punch-in zooms, reframing and layouts (fill, blurred fit, face panel)
- captions, text animations, stickers, GIFs, images, B-roll and picture-in-picture
- custom HTML motion graphics (lower thirds, counters, cards)
- sound effects, music with ducking and cues, voice cleanup and loudness

It does **not** do colour grading, AI-generated footage, multi-camera angle switching, or graphics that
track a moving face; it uses one fixed face area per video. Remotion and HyperFrames aren't needed:
Claude writes motion graphics as HTML/CSS, and they're rendered frame-exact into the video.
