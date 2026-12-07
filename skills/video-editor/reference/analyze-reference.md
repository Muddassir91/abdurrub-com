# Reverse-engineering a reference video

Goal: turn "edit it like this" into rules precise enough that two editors following them would produce
nearly the same cut, visuals AND sound. You can't hear the video yourself, so the analysis watches and listens
for you: numbers (analysis.md), the sound map (sound.md), every on-screen text (onscreen.md), a transcript
with word timings, frames, and optionally a breakdown by Gemini, which can hear (gemini.md). Use all of them.

## Reading the outputs

- **analysis.md**: duration, resolution, cut count, cuts/min, shot-length stats, a pacing curve (cuts per 10%
  of runtime), integrated loudness, speech rate (wpm), pauses, and a guess at a music bed (loudness between
  words compared with the voice).
- **hook.jpg**: 0.0 to 3.0 s every 0.5 s, left to right. How does it open? Text on screen at frame 1? Already
  talking? A punch-in?
- **overview.jpg**: 24 frames across the whole video, left to right then top to bottom. Framing, b-roll
  frequency, caption consistency, colour, ending.
- **seconds_NN.jpg**: one frame per second (one per N s for videos over 4 min), timestamp top-left. This is
  the scene-by-scene read: for every second note what is on screen besides the speaker (text, which words,
  sticker, B-roll, screen recording, zoom, layout). From it derive: how often a new visual appears, how long
  text stays, where graphics sit relative to the face, what the first 3 s show.
- **cuts_NN.jpg**: each row has two cuts; each cut is a pair `[before | after]`. 6 cuts per sheet, in the
  order listed under "Sampled cuts". Classify every pair:
  - **jump cut**: same framing, head or hands moved, i.e. a pause was removed
  - **punch-in / punch-out**: same shot, scaled. Estimate the factor from the size of the face: if the face
    width goes from 30% to 34% of frame width, the zoom is 1.13
  - **angle change**: a second camera
  - **b-roll / screen recording / image**: different content
  - **graphic or text card**
  - "soft" cuts are low-confidence detections. If before and after look identical, it's a false positive:
    ignore it.
- **sound.md** (measured, no AI): level of the music/ambience bed between words and how far under the voice it
  sits; hook boost (bed louder in the first 5 s?); tempo in BPM with "steady pulse" when there is music with a
  beat; % of cuts on the beat vs chance (much higher = cut to the music); bed jumps (music comes in, drops,
  stops); for every cut and every text graphic whether a non-speech sound hit lands there and its rough type
  (pop/tap, click/tick, whoosh/swish, riser/swell, boom, hit); other sounds that stand out (SFX candidates).
  Types are guesses. To check one, render a spectrogram:
  `ffmpeg -ss T -t 1 -i FILE -lavfi showspectrumpic=s=800x300 /tmp/s.png` and look at it. A whoosh is a
  broad noise band that swells; a pop or click is a thin vertical line; a riser climbs; a boom is low and wide.
- **onscreen.md** (OCR): every text with start–end time, position (x, y as fractions), approximate size in px
  at the video's resolution, colour, and whether it's a caption (matches the speech, sits in the caption
  band) or a text graphic. Use it for exact words, timing, how long text stays, and how often a graphic
  appears. Emoji and stickers are not read: get those from the frames.
- **gemini.md** (only with `--gemini`): a model that watched and listened to the whole video describes the
  hook, a beat-by-beat timeline, transitions, text animations, music (genre, mood, BPM, entries/drops,
  ducking), every SFX with a timestamp, voice processing, and a recipe. It is good at audio and motion, which
  frames can't show; it can be wrong about exact times and numbers. Verify against the frames and sound.md,
  and prefer measured numbers.
- **transcript.txt**: wpm, how long the pauses are (tight edits leave about 0.1–0.2 s between phrases), whether
  sentences start right at a cut.

If the sheets aren't enough, extract specific frames:
`ffmpeg -ss 12.4 -i References/x.mp4 -frames:v 1 -vf scale=540:-2 /tmp/f.jpg`, then look at the image.

## What to measure (fill every line of the style template)

**Pacing**
- Average and median shot length, and the hook's shot length (first 3 s) separately.
- Pattern: is there a punch-in on every other cut? Every 3rd? Only on emphasis words?
- How tight are pauses: estimate from the transcript gaps → `cut.max_gap`, `cut.tail`.

**Zoom**
- Levels used (e.g. 1.0 ↔ 1.15), and the centre (face position: `cy` around 0.35–0.45 for a talking head).
- Pattern → `zoom.pattern` (`alternate` / `hook` / `none`), `zoom.levels`, `zoom.every`.

**Captions** (measure on a 1080×1920 or 1920×1080 frame; scale your measurement if the frame is smaller)
- Words per caption (count across several frames) → `captions.words`, `max_chars`.
- Position: the caption's vertical centre ÷ frame height → `position_y` (Reels safe zone: keep it between
  0.20 and 0.75 on vertical; the bottom ~20% is covered by the app UI).
- Size: the height of a capital letter in px. libass font size ≈ cap height × 1.4 at PlayRes. For example, a
  cap height of 60 px on 1920 → `size` 84.
- Font look: geometric heavy sans (Montserrat ExtraBold / Arial Black), condensed (Bebas / Anton),
  rounded, serif. Suggest a free font to put in `Assets/Fonts/` and name it in `font`.
- Colour, highlight colour (the active word), stroke colour and thickness (`outline` px at PlayRes), shadow,
  box background (`box: true`, `box_color`), UPPERCASE or not, animation (`pop` / `fade` / `none`).

**Audio** (sound.md, gemini.md)
- Integrated loudness (most reels are −14 to −9 LUFS; we normalise to `audio.loudnorm`).
- Music bed: sound.md's bed level vs voice → `music.db` (bed 12–18 dB under the voice ≈ `-22` to `-26`).
  Hook boost ≥ 2.5 dB → `music.hook_boost`. Bed jumps → music cues (`edl.py music cue`) at the matching
  moments in the new edit (a drop on the reveal, louder on the CTA).
- Music style: genre/mood/BPM from gemini.md; otherwise BPM + "steady pulse" from sound.md and say the genre is
  unknown. Write it as a brief the user can search royalty-free libraries with ("upbeat lo-fi hip-hop, ~90 BPM,
  no vocals"). You can't identify the track and must never download it.
- Cutting to the beat: cuts on the beat well above chance → note it as a rule and line cuts up with the beat
  of the chosen track.
- SFX rules: from "Sound at cuts" and "Sound when on-screen text appears" (e.g. 9/10 text pops have a pop →
  `sfx.on_text: pop`; most cuts to B-roll have a whoosh → `sfx.on_broll: whoosh`), plus gemini.md's SFX list.
  Note any SFX type we don't have in `Assets/SFX` so the user can add it (ding, cash register, camera
  shutter, typing...).

**Structure**
- Hook: first line, on-screen text, how fast the first cut comes.
- Body: rhythm changes (the pacing curve shows whether it speeds up or slows down).
- Ending: CTA, loop back to the start, cut on the last word?

**Graphics** (all reproducible with the graphics layer, `reference/graphics.md`): text pops (font, size,
case, colours, box, where, how long, which animation), stickers/emoji (style, size, how often), B-roll (full,
picture-in-picture, panel; how long), lower thirds and custom graphics, the landscape layout (panel?), SFX
you can infer from the visuals (a pop with every text is the norm). Write them as rules with numbers: "a
1–3 word lowercase text pop every ~3 s, 110 px, white with the key word in red, upper third, pop in,
1.2 s on screen".

**Not reproducible** (say so): colour grade, multi-cam angles, AI/3D footage, tracked graphics that follow
a moving subject.

## Long-form (YouTube) references

The same ideas over a longer arc: cuts per minute per section, how often b-roll or zooms appear (e.g. a
punch-in every 20–40 s to reset attention), whether there are burned captions or just CC, chapter-like
structure, intro length before the first real content line, pause tightness (usually looser than reels).

## Mapping to Brand Kit/styles/<name>.json

Only include keys that differ from the defaults (`SKILL/styles/<format>-default.json`). Example:

```json
{
  "format": "short",
  "cut": { "max_gap": 0.22, "tail": 0.08 },
  "zoom": { "pattern": "alternate", "levels": [1.0, 1.18], "every": 1, "cy": 0.4 },
  "captions": { "words": 2, "font": "Montserrat ExtraBold", "size": 96, "uppercase": true,
                "color": "#FFFFFF", "highlight": "#7CFF4F", "outline": 8, "position_y": 0.62 },
  "audio": { "music_db": -22 },
  "frame": { "layout": "fill" },
  "graphics": { "text_size": 110, "hook_clear": 3, "text": { "case": "lower", "highlight": "#D7262B" } },
  "sfx": { "on_text": "pop", "on_broll": "whoosh" }
}
```

The user's identity (font, colours) belongs in `Brand Kit/brand-kit.json`, which is applied on top of every
style:
```json
{ "brand": { "font": "Inter", "font_weight": 800, "case": "lower",
             "colors": { "primary": "#D7262B", "secondary": "#1B2CF5", "accent": "#E8601C", "text": "#FFFFFF", "dark": "#111111" } },
  "captions": { "font": "Inter", "highlight": "#D7262B", "keywords": [] } }
```

## Learning from the user's own Approved Videos

Same analysis, different weight: these show what the user already likes. Compare them with each other and
with the brand kit. What's common to all of them becomes brand-kit rules; differences become questions for
the user ("in Day 3 the captions are yellow, in Day 5 red: which is right?").
