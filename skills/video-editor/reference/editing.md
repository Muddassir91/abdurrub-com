# edit.json and settings reference

## edit.json

```json
{
  "project": "my-reel",
  "format": "short",                 // short | long
  "style": "my-style",               // Brand Kit/styles/<name>.json merged over SKILL/styles/<format>-default.json
  "target_seconds": 60, "raw_folder": "Raw/Day 6 Claude Editor",
  "sources": { "A": "Raw/Day 6 Claude Editor/talking.mp4" },
  "segments": [
    { "id": "s001", "src": "A", "in": 0.54, "out": 2.12, "zoom": 1.0, "note": "hello and welcome" },
    { "id": "s002", "src": "A", "in": 6.54, "out": 8.12, "zoom": 1.12, "cx": 0.5, "cy": 0.42 }
  ],
  "captions": { ...overrides of the style's captions... },
  "overlays": [ { "id": "o1", "type": "text", "src": "A", "at": 4.2, "dur": 1.6, "text": "3 *free* tools",
                  "pos": "upper", "anim": "pop" } ],                         // reference/graphics.md
  "beats": [ { "id": "b1", "title": "hook", "plan": "captions only",
               "a": {"src": "A", "at": 0.5}, "b": {"src": "A", "at": 3.4} } ], // storyboard.py
  "face_box": { "x": 0.3, "y": 0.12, "w": 0.4, "h": 0.4 },                   // fractions of the output frame
  "music": { "file": "Assets/Music/bed.mp3", "db": -24, "duck": true, "start": 0,
             "hook_boost": {"db": 4, "seconds": 5},
             "cues": [ {"src": "A", "at": 41.0, "dur": 2, "db": 6} ] },       // db relative to the base level
  "cut": {...}, "zoom": {...}, "audio": {...}, "output": {...}, "frame": {...}, "graphics": {...}, "sfx": {...}
                                                                            // optional per-project overrides
}
```

Segments play in array order. `in`/`out` are SOURCE seconds. Output time is the running sum of segment
lengths, snapped to whole frames (use `edl.py show` instead of computing it by hand).

Optional per-segment keys:
- `zoom` (1.0 = none), `cx` and `cy` (zoom centre, 0–1)
- `crop_x` and `crop_y` (where to crop when the source aspect differs from the output, 0–1, default 0.5)
- `volume_db`
- `flip` (mirror)

Segment ids are labels only; they aren't positions.

Caption overrides are anchored to SOURCE time, so they survive later re-cuts. `edl.py caption` writes them:
```json
"captions": { "overrides": [ {"src": "A", "from": 12.3, "to": 14.0, "position_y": 0.8},
                             {"src": "A", "from": 30.0, "to": 31.2, "hide": true} ],
              "replace": { "cloud": "Claude" } }
```

## Settings

Precedence (later wins): `SKILL/styles/<format>-default.json` → `Brand Kit/styles/<style>.json` →
`Brand Kit/brand-kit.json` → the same keys at the top level of `edit.json`.

| key | meaning |
|---|---|
| output.width/height/fps/crf/preset | render size; fps `"source"` keeps the clip's frame rate |
| cut.max_gap | pauses longer than this between words are cut (s) |
| cut.lead / cut.tail | breathing room kept before the first and after the last word of each segment |
| cut.remove_fillers / remove_retakes / retake_similarity / phrase_gap | auto_cut behaviour |
| cut.silence_db | silence threshold used to snap cut points (−35 dB; raise to −30 for noisy rooms) |
| cut.trim_ends | drop silence before the first and after the last word |
| zoom.pattern | `alternate` (cycle `levels` every `every` segments), `hook` (first segment only), `none` |
| captions.enabled / burn | burn = draw into the picture (reels); otherwise .srt only (YouTube) |
| captions.words / max_chars / gap_break / min_duration | grouping of words into on-screen captions |
| captions.font / size / bold / uppercase / spacing | look (size in px at output resolution) |
| captions.color / highlight / outline_color / outline / shadow / box / box_color | colours as `#RRGGBB`; `highlight: null` disables active-word colouring |
| captions.position_y | caption centre as a fraction of the height (0 = top) |
| captions.animation | `pop`, `fade`, `none` |
| captions.keywords / keyword_color | words always shown in the keyword colour (list, or `a,b,c`); default colour = highlight |
| captions.case / x | `upper` / `lower`; horizontal centre (auto-centred in the free area for panel layouts) |
| captions.srt_words / srt_max_chars | grouping for the .srt file |
| audio.loudnorm | target LUFS (−14 is good for both YouTube and Instagram), `null` to skip |
| audio.fade_ms | micro-fade at every cut to avoid clicks |
| audio.music_db / duck / music_hook_boost | default music level, ducking, `{db, seconds}` louder at the start |
| audio.voice | `clean` true/false, `highpass` Hz, `denoise` (0–30), `mud_hz`/`mud_cut_db`, `presence_hz`/`presence_db`, `deess`, `compress` |
| frame.layout | `fill` (crop to fill), `fit-blur` (whole picture over a blurred copy), `panel-right` / `panel-left` (A-roll in a panel, free area for visuals) |
| frame.panel_width / margin / bg / bg_image / panel_fill | panel size (fraction of width), margin (fraction of the short side), background colour or an image from Assets, crop the panel to fill |
| graphics.text_size / hook_clear / text / font | default text overlay size px, captions-only seconds at the start (warning), default text style, font |
| sfx.db / on_text / on_sticker / on_graphic / on_broll / on_zoom | automatic sound effects (names in Assets/SFX; null = none) |
| brand.font / font_weight / case / colors | identity used by graphics (CSS variables); set in brand-kit.json |

## Formats and safe zones

- Reels, TikTok and Shorts: 1080×1920. The bottom ~20% and right ~12% are covered by UI; keep captions with
  `position_y` between 0.20 and 0.75. Faces usually sit around 0.30–0.45.
- Landscape with a portrait A-roll: `frame.layout: panel-right` keeps the face unzoomed on the right and gives
  the left ~55% to text and B-roll (`mode: panel` B-roll fills exactly that area).
- YouTube: 1920×1080 (or 3840×2160 if the source is 4K: set `output.width/height`), source fps. Upload the
  `.srt` as subtitles.
- Horizontal footage for a vertical reel is centre-cropped; steer the crop with `crop_x` per segment.

## How rendering works (for debugging)

1. Each segment is encoded to `Projects/P/cache/seg_<hash>.mkv` (H.264 + PCM, exact frame count, layout
   applied). Unchanged segments are reused, which keeps long-form revisions fast.
2. Concat (stream copy) → `render/joined.mkv`.
3. HTML overlays → transparent clips (`cache/graphics/`, cached by content).
4. Final pass (`render/graph.txt` is the ffmpeg filter graph, handy for debugging): B-roll → GIF stickers →
   HTML graphics → captions (libass, fonts from Assets/Fonts); voice chain + SFX + music (hook boost, cues,
   ducking) → loudnorm → `Projects/P/versions/vN.mp4` (+ `.srt`, `.ass`).
5. `vN.edit.json` (snapshot for `inspect --version N`), `vN.json` (metadata: overlays, sfx, warnings),
   filmstrip, waveform, QA sheets `vN_qa_NN.jpg`.
6. Nothing reaches `Exports/` until `project.py approve`.

Delete `Projects/P/cache/` to reclaim disk space; it is rebuilt when needed.
