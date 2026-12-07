# Style template (Brand Kit/styles/<name>.md)

Copy this structure. Every bullet gets a concrete number or a concrete instruction. This file is the
"detailed prompt" you follow on every edit in this style, so write it to your future self.

```markdown
# Style: <name>
Format: short (1080x1920) | long (1920x1080)
Reference(s): <url/file>, analysed <date>
One-line summary: <e.g. "fast, punchy talking-head reel: jump cut every ~1.3 s, punch-in on every other cut, 2-word bold captions with lime highlight">

## Hook (0–3 s)
- First frame: <talking immediately / text card / ...>
- Shot length in hook: <x s>; zoom at start: <1.0 / 1.15>
- Rule: start on the first strong line; cut any greeting or "so today…" before it.

## Pacing & cuts
- Average shot <x s>, median <x s>, range <a–b s>; pacing curve: <speeds up / steady / slows at the end>
- Pauses between phrases kept to <~0.15 s> → cut.max_gap <0.25>, tail <0.1>
- Retakes: keep the last clean take. Breaths: <remove / keep>.
- Cut types seen: <jump cuts N%, punch-ins N%, b-roll N%>

## Zoom / framing
- Levels <1.0 ↔ 1.15>, pattern <alternate every cut / on emphasis words / hook only>, centre <cx 0.5, cy 0.4>
- Framing: <head and shoulders, eyes at ~35% height>

## Captions
- <2–3> words per caption, max <18> chars; <UPPERCASE / sentence case>
- Font <name> (weight <heavy>), size <96> at 1080x1920, colour <#FFFFFF>, active word <#7CFF4F>
- Stroke <8 px black>, shadow <0/2>, box <none>
- Position: centre at <62%> of height (inside the safe zone), animation <pop / none>
- Emphasis words: <how they're treated, if at all>

## Graphics (seconds_NN.jpg)
- New visual every <x s>; first graphic at <x s> (hook clean?)
- Text pops: <1–3 words>, <lowercase>, <110 px>, <white, key word #D7262B>, <box?>, position <upper third>, anim <pop>, on screen <1.2 s>
- Stickers: <style: flat emoji / 3D / avatar>, <w 0.22>, how often <~1 per 8 s>, where <beside the head, never on it>
- B-roll: <full / pip / panel>, <x per minute>, <2–3 s each>; screen recordings for demos
- Custom graphics: <lower third on first mention of a name, counters for lists, ...>
- Layout (landscape): <fill / panel-right, panel width 0.42>

## Audio
- Voice normalised to <-14> LUFS; voice tone <natural / bright / heavily compressed>
- Music: <none / bed ~15 dB under voice, louder in the first 5 s>; style: <genre, mood, ~BPM, vocals or not>
  (a search brief for royalty-free libraries); changes: <drops on the reveal at ~40%, louder on the CTA>
- Cuts to the beat: <yes, ~70% on the beat / no>
- SFX: <pop on 9/10 text pops, whoosh into every B-roll, riser before the reveal, ding on numbers>;
  level <quiet, under the voice>; types we still need in Assets/SFX: <...>

## Ending
- <cut right on the last word / CTA line "follow for part 2" / loops to the start>

## Not reproducible (tell the user)
- <colour grade (warm, high contrast); second camera angle; tracked graphics>

## Editor's checklist for this style
1. <the 5–8 things to verify before rendering, e.g. "no shot longer than 3 s in the first 10 s">
```
