# Polish: how to make a draft look and sound finished

The brand kit wins over everything here. These are the defaults when the kit is silent.

## Editing rules

1. **Hook first, simple first.** First 3 s: the strongest line, captions only. Long-form: the payoff is
   promised in the first 10–20 s. Cut any greeting before the first strong line.
2. **Never cover the face.** Graphics go in free space (face box + warnings). In landscape the face sits
   unzoomed in a panel on the right (`frame.layout: panel-right`), visuals on the left.
3. **Smooth voice.** Pauses over 0.3 s (reels) / 0.5 s (long) cut to a breath; every retake removed, keeping
   the last clean take; ums, uhs and false starts gone; never cut mid-word (cuts snap to silence).
4. **One idea per beat, a new visual every 2–4 s** after the hook (reels): text pop, sticker, B-roll, zoom
   change. Never two new things in the same 0.5 s. Long-form: every 5–15 s, more during lists and demos.
5. **Sound on every visual.** Pop/click when text or a sticker appears, whoosh on B-roll and transitions,
   riser into a reveal, ding on a number or a result. Quiet (−8 dB), never louder than the voice.
6. **One sticker style per video** (e.g. Fluent flat emoji + the user's avatar). Bright flat brand colours,
   big lowercase words for the key point. No gradients or drop shadows unless the brand kit has them.
7. **Captions:** word by word (2–3 words on screen for reels), active word highlighted, key words in the
   brand primary colour (`captions.keywords`). Hide captions while a full-screen text graphic says the same
   thing (`edl.py caption --from --to --hide`).
8. **Ending:** cut on the last word of the CTA; no "bye" tail. Loop-friendly reels end on a line that
   leads back into the hook.

## Planning beats (storyboard)

For each beat (2–4 s, one thought), decide:
- **says**: the words (from the transcript; the storyboard fills this in)
- **on screen**: nothing / text (the key 1–4 words, not the whole sentence) / sticker / B-roll / screen
  recording / custom graphic / punch-in zoom
- **captions**: on, or hidden because a graphic carries the words
- **SFX**: which sound, if any
- **why**: what the visual adds. If it adds nothing, leave the beat clean. Clean beats make busy beats land.

Good visual choices: numbers and lists → counters/checklists; a tool or app name → its logo or a screen
recording from the video's Raw folder; a before/after → split screen (two B-rolls in pip); a strong claim →
big lowercase text with one word in the primary colour; an emotion → one emoji sticker.
Write the plan in the beat (`storyboard.py set --id b4 plan="..."`) before building it, so the user can
review the plan on the cards.

## Audio (applied by render.py; settings `audio`)

Voice chain (`audio.voice`, on by default): high-pass 80 Hz (rumble) → light denoise (`denoise` 10; raise to
20 for noisy rooms, 0 to disable) → −3 dB at 250 Hz (mud) → +3 dB at 3.5 kHz (clarity) → de-ess → gentle
compression → whole mix normalised to −14 LUFS (`audio.loudnorm`). Keep it natural: if the voice sounds thin
or robotic, lower `presence_db` and `denoise` before anything else.
Music: about 15 dB under the voice (`music.db` −22 to −26 with ducking), +3 to +4 dB in the first 5 s
(`hook_boost`), cues for drops/reveals, fades out over the last 2 s. Match the music's energy to the
video; no lyrics under speech.

## Self-check before showing the user

Read the render's WARNINGS, then the QA sheet(s) `versions/vN_qa_*.jpg` (1 frame per second, red box = face):
- text or sticker over the face, or text over text
- captions colliding with graphics, words cut off at the edges, text outside the safe zone
- a graphic in the first 3 s (unless planned), more than one new visual at once
- long stretches (> 4 s in a reel) where nothing changes
- the first frame: would it stop a scroll?
Then `edl.py inspect --at T` for anything suspicious. Fix, re-render, then show.

## Giving and taking feedback

- When you report a draft: what you did per beat in one line each, what you weren't sure about, and the
  questions only the user can answer.
- When the user's note has no reason, ask "what bothered you about it?" once if the fix is ambiguous: the
  reason is what goes into the brand kit.
- Ask for screenshots/reference frames when a note is about a look ("like this").

## Publish package (`Exports/<project>.publish.md`)

YouTube:
- 4 title options under 70 characters (curiosity, number, outcome, direct); recommend one
- description: 2-line hook, what they'll learn, chapters (`0:00 Intro`, then each section from the beats or
  transcript; at least 3, each ≥ 10 s), links placeholder, 3 hashtags
- tags: comma-separated, under 500 characters, most specific first
Instagram / TikTok caption:
- first line = the hook (it's what shows before "more"); 2–4 short lines of value; a CTA (comment a word,
  save, follow for part N; "DAY X/30" if it's a series); 5 hashtags (2 broad, 3 niche)
Match the language and tone of the video (Hinglish video → Hinglish caption in Roman script).
