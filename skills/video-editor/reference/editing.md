# edit.json and settings reference

## edit.json

```json
{
  "project": "my-reel",
  "format": "short",                 // short | long
  "style": "my-style",               // styles/<name>.json merged over the <format>-default.json
  "sources": { "A": "raw footage/clip1.mp4", "B": "raw footage/clip2.mp4" },
  "segments": [
    { "id": "s001", "src": "A", "in": 0.54, "out": 2.12, "zoom": 1.0, "note": "hello and welcome" },
    { "id": "s002", "src": "A", "in": 6.54, "out": 8.12, "zoom": 1.12, "cx": 0.5, "cy": 0.42 }
  ],
  "captions": { ...overrides of the style's captions... },
  "music": { "file": "music/bed.mp3", "db": -24, "duck": true, "start": 0 },
  "cut": {...}, "zoom": {...}, "audio": {...}, "output": {...}   // optional per-project overrides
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

## Settings (styles/*.json and edit.json overrides)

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
| captions.srt_words / srt_max_chars | grouping for the .srt file |
| audio.loudnorm | target LUFS (−14 is good for both YouTube and Instagram), `null` to skip |
| audio.fade_ms | micro-fade at every cut to avoid clicks |
| audio.music_db / duck | default music level and whether it ducks under the voice |

## Formats and safe zones

- Reels, TikTok and Shorts: 1080×1920. The bottom ~20% and right ~12% are covered by UI; keep captions with
  `position_y` between 0.20 and 0.75. Faces usually sit around 0.30–0.45.
- YouTube: 1920×1080 (or 3840×2160 if the source is 4K: set `output.width/height`), source fps. Upload the
  `.srt` as subtitles.
- Horizontal footage for a vertical reel is centre-cropped; steer the crop with `crop_x` per segment.

## How rendering works (for debugging)

1. Each segment is encoded to `projects/P/cache/seg_<hash>.mkv` (H.264 + PCM, exact frame count).
   Unchanged segments are reused, which keeps long-form revisions fast.
2. Concat (stream copy) → `render/joined.mkv`.
3. Final pass: optional caption burn (libass, fonts from `fonts/`), music + sidechain ducking, loudnorm →
   AAC → `export/P_vN.mp4` (+ `.srt`).
4. `versions/vN.edit.json` (a snapshot used by `inspect --version N`), `vN.json` (metadata), filmstrip and
   waveform images for the dashboard.

Delete `projects/P/cache/` to reclaim disk space; it is rebuilt when needed.
