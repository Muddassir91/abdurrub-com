# Fixing timestamped notes

The user watches on their phone and sends notes like:
```
0:04 cut half a second earlier, I look away.
0:12 the caption covers my face, move it lower.
0:20 music is too loud under my voice.
3:25 this part is not right
Make a v2.
```

## Procedure

1. Work out which version the notes refer to (the latest, unless stated; the dashboard says so explicitly).
   If edit.json has unrendered changes (`project.py status` / dashboard shows "unrendered changes"), say so.
2. `edl.py inspect --at T --version N` for every note. Read both sheets:
   - `*_output.jpg`: the rendered video at T−1.0, −0.5, −0.2, T, +0.2, +0.5, +1.0 s
   - `*_source.jpg`: the raw clip at [0.6 s before this segment's in] [in] [T] [out] [0.6 s after out].
     This shows what was cut away on each side.
   The text output gives the segment, source time, distance to the previous and next cut, the words around T
   (`<<` marks the word under T) and the caption on screen.
3. Diagnose, choose the smallest fix (table below), apply from the **latest note to the earliest**.
4. One render: `render.py --project P --draft --note "v4: <one line per fix>"`, then check the warnings and
   the QA sheet before replying.
5. Reply with one line per note: `0:04 → ended s006 0.5 s earlier (you looked away)`. Flag anything you
   interpreted, so the user can correct you.

Vague note ("3:25 not right")? Inspect it anyway, then propose what you think is wrong ("the cut lands
mid-word: 'tool-' is clipped. I'll end the previous segment 0.2 s later"), apply your best guess, and say
so. If nothing is visibly or audibly wrong, ask.

## Note → fix

| note says | check in inspect | fix |
|---|---|---|
| cut earlier / I look away / dead air at end of a shot | which cut is nearest T (`before next cut`) | `edl.py nudge --at T --out -0.5` |
| cut later / word clipped at the end | word at the end of the segment, source frames after out | `nudge --at T --out +0.2` |
| first word clipped / starts too abruptly | segment starts at T | `nudge --at T --in -0.15` |
| remove this part / boring / mistake from A to B | words in range | `cut --from A --to B` (snap A and B to the gaps between words in the word list) |
| this line got cut, bring it back | the source sheet shows the content before in / after out | `nudge` to extend, or `insert --src A --in X --out Y --after sNNN` |
| a retake slipped through | the same words twice in `show --around T` | `cut` the earlier take |
| caption covers face / text / UI | caption on screen + frames | `caption --from A --to B --position-y 0.75` for that stretch, or `caption --set position_y=0.72` globally if it happens everywhere |
| caption wrong word | word list | `word --at T --text "Claude"`; if it recurs: `caption --replace cloud Claude` |
| caption too fast / too many words | | `caption --set words=2` (global) |
| captions too big / small | | `caption --set size=72` |
| no caption here / remove caption | | `caption --from A --to B --hide` |
| zoom in here / too much zoom | segment zoom | `zoom --from A --to B --level 1.15` (or `--level 1.0` to remove) |
| framing off / crop my face (vertical crop of horizontal footage) | frames | `set --at T crop_x=0.35` (0 = left edge, 1 = right edge) |
| too loud / quiet here | | `set --at T volume_db=-3` |
| music too loud / quiet | | `music set --db -26` (−4 dB is a clear step) |
| jump cut too jarring | same framing before and after | add a punch-in on the second segment: `set --seg sNNN zoom=1.12` |
| pacing too slow overall | | edit.json `"cut": {"max_gap": 0.2}` then re-run `auto_cut.py`. **Warning: this rebuilds every segment and loses manual edits**, so prefer targeted `cut`s on long-form |

| text/sticker covers my face | `overlay list` warnings, frames | `overlay set --id oN pos=upper-left` (or `y=0.2`), or fix the face box (`face ...`) if it's wrong |
| move this text to when I say X | `show --around T` for the word time | `overlay set --id oN --at <word time - 0.05>` |
| text too small / big / wrong colour | | `overlay set --id oN size=120` / `style` via `--json '{"style":{"highlight":"#1B2CF5"}}'`; if it's every text: settings `graphics.text` or the brand kit |
| too many graphics / too busy | storyboard beat | remove the weakest (`overlay rm`), leave the beat clean |
| add B-roll / my screen recording here | Raw/<video> and Assets/B-rolls | `overlay add --at T --dur 3 type=broll file=<name> mode=full` |
| sound effect too loud / annoying | | `overlay set --id oN sfx_db=-14` or `sfx=null`; globally settings `sfx.db` |
| music too loud in the intro / drop here | | `music set --hook-db 2`, `music cue --at T --dur 2 --db 6` |
| voice sounds robotic / thin / muffled | | settings `audio.voice`: lower `denoise`/`presence_db`, or raise `presence_db` for muffled |

## Storyboard feedback

Notes with `beat` come from the cards: `reject` = rethink that beat (different visual, or clean), `feedback`
= do what the text says, `approve` = freeze it (don't touch its overlays/cuts). `storyboard.py show` prints
each beat's time range in the current edit; work on that range with the same commands as above.

Undo a mistake: `edl.py undo` (one level), or `edl.py reset --version N` to start again from a rendered
version.
