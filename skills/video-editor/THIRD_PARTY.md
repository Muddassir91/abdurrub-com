# Credits

`scripts/watch.py` (the "watch the video" part of reference analysis) was written for this skill. Its
approach follows these MIT-licensed projects, which are the most popular open-source tools for letting
Claude watch videos. No code from them is bundled here.

- **claude-eyes** by Moritz Kremb, MIT, https://github.com/moritzkremb/claude-eyes. The ideas used: an
  audio map from spectral flux (tempo by autocorrelation, a beat grid, cuts on the beat), and on-screen
  text read by OCR and split into captions and overlays by matching it against the speech.
- **claude-video** by Bradley Bonanno, MIT, https://github.com/bradautomates/claude-video. The ideas used:
  an optional Gemini engine that uploads the video through the Files API, so a model watches and hears
  it, and deletes the upload afterwards; skipping near-identical frames.
- **claude-real-video** by LeoAido, MIT, https://github.com/HUANGCHIHHUNGLeo/claude-real-video. The idea
  used: frames carry real source timestamps.

Optional runtime dependencies are installed by the user and keep their own licences: ffmpeg, numpy,
RapidOCR (Apache-2.0), Playwright, faster-whisper or whisper.cpp, and yt-dlp.
