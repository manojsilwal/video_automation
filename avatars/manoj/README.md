# Manoj Avatar Reference & Training Assets

Source and derived media assets for building and anchoring Manoj's explainer-video avatar across Gemini Web (`gemini_web`), Google Flow (`flow_browser_pool`), and future local GPU backends (`qwen3_latentsync`).

## Files

| File | Specs | Purpose |
| --- | --- | --- |
| `avatar_video.mov` | `1280x720@30fps` H.264, `48 kHz` mono AAC, `~24.76s`, `~31.8 MB` | Original recorded avatar/explainer source video (copied from `~/Downloads/avatar_video.mov`). |
| `anchor_neutral.png` | `1280x720` PNG (extracted at `t=2.0s`) | Visual anchor image passed to Gemini Web (`--ref-image`) for studio background, lighting, framing, and likeness consistency. |
| `voice_ref.wav` | `48 kHz` mono 16-bit PCM WAV | Clean extracted voice track for voice cloning / Qwen3-TTS reference training. |
| `motion_ref_3s.mp4` | `1280x720@30fps` H.264 + `48 kHz` stereo AAC (`3.0s`, `1.5s–4.5s`) | Optional short video+audio reference clip passed via `--ref-video` in Gemini Web. |
