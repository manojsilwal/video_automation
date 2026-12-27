# Manoj Avatar Reference & Training Assets

Source and derived media assets for building and anchoring Manoj's explainer-video avatar across Gemini Web (`gemini_web`), Google Flow (`flow_browser_pool`), and future local GPU backends (`qwen3_latentsync`).

## Files

| File | Specs | Purpose |
| --- | --- | --- |
| `avatar_video.mov` | `1280x720@30fps` H.264, `48 kHz` mono AAC, `~24.76s`, `~31.8 MB` | Original recorded avatar/explainer source video (copied from `~/Downloads/avatar_video.mov`). |
| `anchor_neutral.png` | `1280x720` PNG (extracted at `t=2.0s`) | Clean likeness frame extracted from `avatar_video.mov`. |
| `ref_studio_style.png` | `640x360` PNG (extracted at `t=2.0s`) | Studio lighting, wardrobe, and background style reference frame from the approved `ep-402` example clip. |
| `studio_mic_anchor.png` | `1280x720` PNG (16:9) | **Primary Gemini Web visual anchor (`--ref-image`)**: Manoj seated calmly behind a sleek matte-black broadcast mic in the warm minimalist studio. |
| `voice_ref.wav` | `48 kHz` mono 16-bit PCM WAV | Clean extracted voice track for voice cloning / Qwen3-TTS reference training. |
| `motion_ref_3s.mp4` | `1280x720@30fps` H.264 + `48 kHz` stereo AAC (`3.0s`, `1.5s–4.5s`) | Optional short video+audio reference clip passed via `--ref-video` in Gemini Web. |

## Pacing Standard (Gemini Web `10s` Clips)

- **Target speech rate:** `130–135 WPM` (slow, calm, unhurried conversational teacher cadence with natural pauses between sentences).
- **Word cap per beat:** `<= 22` words (`max_clip_sec: 10`, `max_beat_words: 22`) so every beat finishes cleanly with a `~1.1s` closing pause inside Gemini Web's `~10.0s` render cap without rushing or dropping words.
