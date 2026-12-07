# Graphics layer: text, stickers, B-roll, motion graphics, SFX

Everything that sits on top of the A-roll is an **overlay** in `edit.json` → `"overlays"`. Add them with
`edl.py overlay add` (it converts the output time you give into a source anchor), or write them directly.

```bash
E="python SKILL/scripts/edl.py --project P"
$E overlay add --at 4.2 --dur 1.6 type=text 'text=3 *free* tools' pos=upper anim=pop
$E overlay add --at 6.0 --dur 1.2 type=sticker text=🔥 pos=upper-right anim=bounce idle=wiggle
$E overlay add --at 8.5 --dur 2.5 type=broll file=screenrec.mp4 mode=full from=12
$E overlay add --at 0 --dur 2 --fixed --json '{"type":"html","html":"<div class=\"card\">day 6/30</div>","css":".card{...}"}'
$E overlay list          # resolved output times + warnings (face, hook, caption line)
$E overlay set --id o3 --at 9.1 pos=lower      # move / restyle (key=null removes a key)
$E overlay rm --id o3
python SKILL/scripts/graphics.py preview --project P --id o1   # PNG of one graphic mid-animation: LOOK at it
```

## Timing

- `src` + `at` (source seconds) = the anchor. The overlay starts where that source moment plays, so it stays
  on its word after re-cuts. If that moment gets cut out, the overlay is skipped with a warning.
- `t` (output seconds) instead of `src`/`at` pins it to the timeline (intros, outros, end cards): `--fixed`.
- `dur` seconds on screen (default 1.5). Put text **on the word it illustrates**: look up the word's time in
  `edl.py show` and start ~0.05 s before it.

## Types

| type | what | key fields |
|---|---|---|
| `text` | animated words (HTML) | `text` (`*word*` = highlighted in `--hl`, `\n` = new line), `size` px, `case` upper/lower, `box` true or a colour, `max_w` (fraction) |
| `sticker` | emoji/text sticker, or an image from Assets/Stickers | `text` (emoji) or `file`, `w` (fraction of width) |
| `image` / `avatar` / `logo` | PNG/JPG/SVG/WebP from Assets (avatar → Assets/Avatars etc.) | `file`, `w`, `radius`, `shadow` |
| `html` | any HTML/CSS you write: lower thirds, counters, cards, progress bars, charts, arrows | `html` or `file` (.html), `css`, `fullscreen` (default when no pos/x) |
| `broll` | video or image over/instead of the A-roll; the A-roll audio continues | `file`, `mode` full / pip / panel, `from` (start inside the clip), `fit` cover / contain, `audio_db` (mix the clip's own audio), `kenburns` (images), `anim=slide` |
| `sfx` | a sound only | `file` (name in Assets/SFX, e.g. `whoosh`), `db` |

GIF stickers (`file: x.gif`) are composited by ffmpeg so they keep animating. Everything HTML is rendered by
headless Chromium into a transparent clip (cached in `Projects/P/cache/graphics/`, rebuilt only when it changes).

## Placement

- `pos`: `top` `upper` `center` `lower` `bottom` `upper-left` `upper-right` `lower-left` `lower-right`
  `left` `right` `left-panel` `right-panel`, or exact centre `x`, `y` (fractions). `rotate` degrees.
- In `panel-right`/`panel-left` layouts, anything without an explicit `x` is centred in the free area
  automatically (captions too).
- **Never cover the face.** Set the face box once (`edl.py grid --at T` → look → `edl.py face ...`); render
  and `overlay list` warn when a graphic overlaps it, sits on the caption line, or appears inside the
  captions-only hook (`graphics.hook_clear` seconds; `allow_in_hook: true` to override on purpose).
- Reels safe zone: keep important things between y 0.12 and 0.78 and x 0.06 to 0.88 (platform UI covers the rest).

## Animation

- `anim` (in): `pop` (default) `zoom` `fade` `slide-up` `slide-down` `slide-left` `slide-right` `bounce`
  `wipe` `spin` `words` (word-by-word, `stagger` s) `typewriter` (`cps`) `none`. `in_dur` seconds.
- `out`: `fade` (default) `pop` `slide-down` `zoom` `none`. `out_dur`.
- `idle` (while on screen): `float` `wiggle` `pulse` `shake`, `idle_period` s.
- Custom HTML may use its own CSS `@keyframes`: they are seeked frame by frame, so they render exactly.
  For JS-driven graphics define `window.__seek = t => {...}` (t = seconds since the overlay started); it is
  called for every frame. No network: inline everything; use files from Assets via `file`.

## Look (comes from the brand kit)

CSS variables available in every graphic: `--primary --secondary --accent --text --dark` (from
`brand-kit.json` → `brand.colors`), `--font` (`brand.font`; font files in Assets/Fonts are loaded
automatically, family = the first word of the file name, e.g. `Inter-Bold.ttf` → `Inter`), `--weight`,
`--hl` (highlight colour), `--box`, `--W`, `--H`. Per-overlay `style`: `color`, `highlight`, `box`,
`radius`, `stroke`, `stroke_width`, `shadow`, `weight`, `font`, `spacing`, `case`, `size`.
Project-wide text defaults: settings `graphics.text` (same keys), `graphics.text_size`.

Example custom HTML (lower third):
```json
{"type":"html","src":"A","at":31.2,"dur":3,"pos":"lower-left","anim":"slide-right",
 "html":"<div class='lt'><b>Gaurav Kumar</b><span>builds AI tools</span></div>",
 "css":".lt{background:var(--primary);color:#fff;font:800 54px var(--font);padding:18px 30px;border-radius:20px}.lt span{display:block;font-weight:500;font-size:34px;opacity:.9}"}
```

## Sound effects

Automatic per settings `sfx` (brand kit or style): `on_text` (default `pop`), `on_sticker` (`pop`),
`on_graphic` (`click`, custom HTML), `on_broll` (`whoosh`), `on_zoom` (none), `db` (−8). Per overlay:
`"sfx": "ding"` or `"sfx": null` (silence it), `sfx_db`. Identical sounds within 0.15 s are played once.
Files: `Assets/SFX` (pop, click, whoosh, ding, riser are generated at init; add your own by name).

## Music

`edl.py music set --file "lofi bed" --db -24 --hook-db 4 --hook-seconds 5` (file from Assets/Music; louder
during the hook, then ducked under the voice automatically). `edl.py music cue --at 1:12 --dur 2 --db 6` lifts
(or lowers, negative) the music for a moment: a reveal, a drop, the CTA. Never use music the user doesn't have
the rights to; suggest royalty-free sources if they have none.
