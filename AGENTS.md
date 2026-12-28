# AGENTS.md — `video_automation`

Standalone, domain-agnostic automated explainer-video engine powered by a **resumable closed-loop Agent Harness** using the signed-in **Gemini Web App** (`gemini_web`), real FFmpeg broadcast assembly, real Video+Audio QA, and scoped self-improvement.

## Core Invariants
- **Zero `tradetalkapp` imports**: keep this repository 100% self-contained.
- **Browser-login-only Gemini App (`gemini_web`)**: zero API keys; reuse `~/.video-factory/chrome-profiles/gemini-web`. Never launch concurrent Playwright sessions against the same Chrome profile.
- **Scoped self-improvement**: engine/media/sync fixes persist ONLY in `qa/lessons_generic.json`; brand/pedagogy/domain rules persist ONLY in `qa/lessons_domains/<domain>.json`.
- **Broadcast final spec**: `1920x1080@30/1 CFR yuv420p BT.709`, `48 kHz` stereo, two-pass linear EBU R128 `-16.0 LUFS` / `-1.5 dBTP`, zero background music when `constraints.background_music == false`.
- **10s Gemini Web pacing standard**: `<= 22` words / `130–135 WPM` with calm closing pause; presenter anchor defaults to `avatars/manoj/studio_mic_anchor.png` (behind the mic, mic below chin).

## Key Commands
- `python3 -m entrypoints.cli harness-run --request episodes/ep-101/video_request.json --live --resume --verbose`
- `python3 -m entrypoints.cli harness-status --job-id ep-101`
- `python3 -m entrypoints.cli qa-watch-video --video <mp4> --mode clip|final --request <req.json> --manifest <manifest.json> --out <qa.json> --auto-refine`
- `python3 -m entrypoints.cli qa-feedback --report <qa.json> --domain <domain> --finding "<ts>|<sev>|<cat>|<beat>|<detail>" --auto-refine`
- `python3 -m entrypoints.cli lessons-list --domain investor_academy`
- `python3 -m unittest discover -s tests -v`

## Workspace Skills
- `.agents/skills/video-agent-harness/SKILL.md` — full end-to-end resumable production workflow.
- `.agents/skills/video-qa-watch/SKILL.md` — full-length multimodal video + audio QA watch & feedback loop.
