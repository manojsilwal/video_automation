# Migration Checklist: `tradetalkapp` → `video_automation`

Keep `tradetalkapp` as a thin client that emits `video_request.v1.json` payloads and stores returned media URLs in PostgreSQL/Blob Storage. Move reusable media/rendering code into this repository with zero app imports.

- [ ] **Schema & domain config**: Replace `configs/domains/template_domain.json` with `schemas/video_request.v1.json` and preset files under `presets/`.
- [ ] **Beat splitter**: Move reusable WPM sentence-grouping logic from `scripts/academy_flow_pipeline.py` into `engine/planner.py`, keeping brand hygiene driven by `content.brand_replacements`.
- [ ] **Browser-login-only media router**: Port `scripts/browser_media_router.py` and `scripts/browser_media_worker.mjs` behind `adapters/avatar/flow_browser_pool.py` (preserving the 20-credit Flow reserve and image-only `aistudio_web` fallback).
- [ ] **Remotion + Three.js studio**: Move `academy_studio/src/scenes/EpisodeTimeline.tsx`, `StoryScene.tsx`, `ThreeObjects.tsx`, and `StageShell.tsx` into `studio/src/` and strip hardcoded course copy.
- [ ] **Audio & seam assembly**: Port `scripts/smooth_pip_builder.py` (FFT head-pose centering, adaptive `1.00× ↔ 1.07×` broadcast cut, zero-overlap PCM breath padding) into `assembly/`.
- [ ] **Whisper sync & QA**: Port `scripts/build_episode_cues.py` and `scripts/video_factory_qa.py` into `qa/` and wire them into `qa/gates.py`.
- [ ] **Agent plugin prompts**: Rewrite `.agents/plugins/academy-producer/` into domain-agnostic prompts that submit `video_request.v1` jobs via `entrypoints/mcp_server.py`.
- [ ] **Smoke-test before retiring old scripts**: Run `video-auto run --request examples/stock_teacher_lesson.json --skip-generate` against cached `ep-101` clips before removing duplicated code from `tradetalkapp`.
