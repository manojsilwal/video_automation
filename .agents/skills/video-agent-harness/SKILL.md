---
name: video-agent-harness
description: Autonomous, resumable end-to-end video production harness using Gemini Web App, real FFmpeg broadcast assembly, real Video+Audio QA, and closed-loop self-improvement. Use whenever asked to produce, resume, assemble, or complete an episode from a video_request.v1 JSON payload.
---

# Autonomous Video Agent Harness (`video-agent-harness`)

Drives an entire episode from `video_request.v1` JSON to a broadcast-verified `1920x1080@30fps CFR BT.709` MP4 + `.srt`/`.vtt` captions using the signed-in **Gemini Web App** (`gemini_web`, zero API keys), automatic quota/error recovery, checkpointed resume, real FFmpeg assembly, and closed-loop QA learning.

## Standard Autonomous Workflow

1. **Inspect active lessons & job state**
   ```bash
   python3 -m entrypoints.cli validate --request episodes/ep-101/video_request.json
   python3 -m entrypoints.cli lessons-list --domain investor_academy
   python3 -m entrypoints.cli harness-status --job-id ep-101
   ```
2. **Verify Gemini Web session (one-time if signed out)**
   - Ensure Chrome profile `~/.video-factory/chrome-profiles/gemini-web` is signed in and unlocked (`python3 -m entrypoints.cli gemini-login`).
3. **Run the resumable harness**
   ```bash
   # Safe dry-run plan check
   python3 -m entrypoints.cli harness-run --request episodes/ep-101/video_request.json --verbose

   # Live single-beat test or resumed batch
   python3 -m entrypoints.cli harness-run \
     --request episodes/ep-101/video_request.json \
     --live \
     --resume \
     --limit 5 \
     --verbose
   ```
   - Already `qa_passed` beats are **automatically skipped** on `--resume` (zero duplicate quota spend).
   - If Gemini Web hits its Pro video cooldown (`QUOTA_EXCEEDED`), the harness checkpoints `status: "quota_paused"` with `quota_resume_hint` in `jobs/<job_id>/harness_state.json` and exits cleanly. Re-run the exact same `--resume` command once quota resets.
   - If a beat fails real clip QA (`resolution_upscale_jump`, `freeze_or_black_frame`, `speech_rate_too_fast`, `script_drop_or_hallucination`, `audio_clipping`, `bgm_floor_detected`, `brand_hygiene`), the harness archives the rejected clip under `jobs/<job_id>/rejected/`, routes the lesson into `qa/lessons_generic.json` or `qa/lessons_domains/<domain>.json`, re-applies lessons, and retries with circuit-breaker caps (`--max-retries 2`).
   - Once all selected beats pass, the harness normalizes every clip (`1080p@30fps CFR BT.709`), concatenates A/V, applies two-pass linear EBU R128 loudnorm (`-16 LUFS` / `-1.5 dBTP`), writes `.srt`/`.vtt` captions, and runs full-length `mode="final"` QA (`jobs/<job_id>/qa_final.json`).
4. **Watch the finished video WITH audio (`video-qa-watch`)**
   - Follow `.agents/skills/video-qa-watch/SKILL.md` to watch 100% of `jobs/<job_id>/build/<job_id>_final.mp4` with `frames`, `audio`, and `transcript`.
   - Feed any perceptual issues back via `python3 -m entrypoints.cli qa-feedback --report jobs/<job_id>/qa_final.json --domain <domain> --finding "..." --auto-refine`.
   - If any beat was flagged, re-run `harness-run --live --resume --beats <beat_id>` to regenerate only the failed beat and re-assemble the final MP4.
