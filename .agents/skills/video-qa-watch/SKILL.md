---
name: video-qa-watch
description: Full-length multimodal video and audio QA watcher with closed-loop auto-improvement. Use whenever checking a generated avatar clip or full rendered episode MP4 for visual quality, audio clarity, pacing, lip-sync, script accuracy, brand leaks, or cut seams — and feeding any found defects back into the scoped QA lesson stores.
---

# Full-Length Video + Audio QA Watch (`video-qa-watch`)

Closed-loop quality review that combines **real signal analysis** (`ffprobe`, `ffmpeg`, PCM waveform, offline `whisper-cli`) with **full-length multimodal watching WITH audio** (`read_file`), then feeds every confirmed issue back into `qa/lessons_generic.json` or `qa/lessons_domains/<domain>.json`.

## 4-Step Closed-Loop Procedure

### Step 1: Run signal-level full-video QA
Run `qa-watch-video` on the clip (`--mode clip`) or full assembled episode (`--mode final`):

```bash
# Single avatar clip
python3 -m entrypoints.cli qa-watch-video \
  --video jobs/ep-101/clips/ep-101_001.mp4 \
  --mode clip \
  --request episodes/ep-101/video_request.json \
  --manifest jobs/ep-101/beat_manifest.json \
  --beat ep-101_001 \
  --out jobs/ep-101/qa_ep-101_001.json

# Full-length rendered episode
python3 -m entrypoints.cli qa-watch-video \
  --video jobs/ep-101/build/final.mp4 \
  --mode final \
  --request episodes/ep-101/video_request.json \
  --manifest jobs/ep-101/beat_manifest.json \
  --out jobs/ep-101/qa_final.json
```

### Step 2: Watch 100% of the video WITH audio
Use `read_file` with `VideoOptions` containing `["frames", "audio", "transcript"]` across **contiguous windows covering the entire duration** (never skip the middle or ending):
- For short clips (`<= 60s`): `FPS: 1.0`, `MediaResolution: "medium"`, `StartTime: 0`.
- For full episodes (`> 60s`): walk in contiguous windows (e.g., `FPS: 0.5` -> `120s` per window at 60 frames, or up to `600` frames at a lower FPS), then zoom in at `FPS: 2.0` around any cut seam or timestamp flagged in Step 1.

### Step 3: Verify all 8 perceptual QA dimensions
Check every dimension against the actual frames + heard audio + transcript:
1. **Voice pace, clarity & zero-BGM**: Calm, natural, unhurried delivery (`~130–135 WPM` target), crisp studio vocal, zero background music/hum/sound effects, no clipping or pops.
2. **Lip-sync & expression**: Natural mouth movement matching spoken words, steady blinking, no warped teeth/mouth or frozen stare.
3. **Script fidelity & brand hygiene**: Every scripted word spoken cleanly, zero trailing hallucinations, zero forbidden codenames (e.g. `TradeTalk` instead of `StockMarketBench`).
4. **Likeness, studio & behind-the-mic framing**: Consistent presenter face/glasses/wardrobe/studio lighting; desk microphone sits cleanly below chin level without blocking the mouth or face.
5. **Visual artifacts**: Zero flickering, ghosting, melted hands/objects, sudden zooms, or garbled AI-burned captions/text.
6. **Cut seams & luma consistency** (full episode): Smooth transitions with no luma flashes, color shifts, or black/frozen frames.
7. **PiP & caption clearance** (full episode): Bottom `14%` clear for captions; labels readable and concise (`5–8` words).
8. **Clean opening & closing pause**: Smooth start without clipped syllables, calm closing eye-contact pause before cut.

### Step 4: Feed defects back into the closed-loop auto-improvement store
Every confirmed defect MUST be appended to the QA report and routed through `RefinerAgent` so future runs automatically apply the fix:

```bash
python3 -m entrypoints.cli qa-feedback \
  --report jobs/ep-101/qa_ep-101_001.json \
  --domain investor_academy \
  --finding "00:04.2|error|speech_rate_too_fast|ep-101_001|Delivery felt rushed mid-sentence" \
  --auto-refine
```

Allowed finding format: `<timestamp>|<severity>|<category>|<beat_id>|<detail>` (`timestamp` accepts `MM:SS` or float seconds; `severity` is `error`, `warning`, or `info`).

If **zero** perceptual defects were found, still close the review loop explicitly:

```bash
python3 -m entrypoints.cli qa-feedback \
  --report jobs/ep-101/qa_ep-101_001.json \
  --mark-visual-checked
```

### Scoped Lesson Routing
- **Generic engine categories** (`speech_rate_too_fast`, `script_drop_or_hallucination`, `lip_sync_or_visual_artifact`, `framing_or_mic_obstruction`, `audio_clipping`, `audio_pop_click`, `freeze_or_black_frame`, `luma_color_jump`, `loudness_drift`, `resolution_upscale_jump`, `color_tag_mismatch`, `av_sync_or_cfr_mismatch`, `word_count_overflow`) persist ONLY in `qa/lessons_generic.json`.
- **Domain profile categories** (`brand_hygiene`, `bgm_floor_detected`, `finance_chart_density`, `pip_caption_clearance`, `domain_wpm_cadence`) persist ONLY in `qa/lessons_domains/<domain>.json`.

Inspect active learned lessons anytime with:

```bash
python3 -m entrypoints.cli lessons-list --domain investor_academy
```
