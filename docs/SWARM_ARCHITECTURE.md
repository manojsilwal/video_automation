# Closed-Loop Swarm Architecture (`video_automation` v2)

`video_automation` runs each job as a deterministic 6-agent pipeline with **Scoped Self-Improvement Routing** so engine-wide fixes benefit every video while domain rules never leak across unrelated domains.

## Roles & Handoffs

1. **`PlannerAgent`** — Resolves `domain` from `video_request.v1`, loads active `generic` lessons + *only* matching `domain` lessons, sanitizes brand terms, splits `source_markdown` into self-contained beats, and logs `lesson_applied`.
2. **`AvatarGeneratorAgent`** — Runs the configured adapter (`gemini_web` default, or legacy `flow_browser_pool` / `qwen3_latentsync`) with active prompt guards injected. Reuses cached clips so passing beats are never regenerated.
3. **`StageRendererAgent`** — Prepares the continuous Remotion + Three.js render spec (`--gl=angle` on macOS, `--gl=swangle` on Linux, `--concurrency=2`).
4. **`AssemblerAgent`** — Builds zero-overlap PCM breath-padded audio, two-pass linear EBU R128 loudness (`-16 LUFS` / `-1.5 dBTP`), and adaptive `1.00× ↔ 1.07×` PiP seam plans.
5. **`QAWatcherAgent`** — Audits join boundaries (`t-0.1s`..`t+0.1s`) for luma/color jumps, freeze/black frames, pop/click spikes, silence pads, loudness variance, zero-BGM floor, CFR `30/1`, and exact duration (`sum(durs) - (N-1)*xfade_d` within `0.05s`).
6. **`RefinerAgent`** — Classifies every QA error into `scope: "generic"` or `scope: "domain"`, logs `scope_classified` to `events.jsonl` and `refiner_diffs.jsonl`, persists the lesson to the matching store, and returns only failing `beat_id`s for targeted retry.

## Scope-Routing Decision Matrix

| Issue category / reason | Scope | Store | Target layer |
| --- | --- | --- | --- |
| `av_sync_or_cfr_mismatch`, `audio_pop_click`, `insufficient_silence_pad`, `freeze_or_black_frame`, `luma_color_jump`, `loudness_drift`, `crossfade_curve`, `policy_or_ref_block` | `generic` | `qa/lessons_generic.json` | `generic_engine` |
| `brand_hygiene` (e.g., TradeTalk → StockMarketBench), `bgm_floor_detected`, `finance_chart_density`, `pip_caption_clearance`, `domain_wpm_cadence`, or domain keyword matches | `domain` | `qa/lessons_domains/<domain>.json` | `domain_profile` |

## Retry & Circuit-Breaker Policy

- Passing beats stay cached and are skipped on retry.
- Each failing beat gets at most **`max_retries_per_beat = 2`** targeted attempts before escalating cleanly.
- Inspect lessons anytime with `python3 -m entrypoints.cli lessons-list [--domain investor_academy]`.
