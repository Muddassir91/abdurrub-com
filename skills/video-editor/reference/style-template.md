# Style template (styles/<name>.md)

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

## Audio
- Voice normalised to <-14> LUFS
- Music: <none / bed at -24 dB under voice, ducked>; style of music: <guess / unknown>
- SFX: <whooshes on punch-ins (not reproducible yet)>

## Ending
- <cut right on the last word / CTA line "follow for part 2" / loops to the start>

## Not reproducible yet (tell the user)
- <b-roll over voice at 0:07, 0:15 …; emoji pops; colour grade (warm, high contrast)>

## Editor's checklist for this style
1. <the 5–8 things to verify before rendering, e.g. "no shot longer than 3 s in the first 10 s">
```
