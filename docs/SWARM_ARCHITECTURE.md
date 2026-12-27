# Closed-Loop Swarm Architecture (`video_automation` v2)

`video_automation` runs each job as a deterministic 6-agent pipeline with a persistent feedback loop so transition, loudness, and framing glitches never repeat across episodes.

## Roles & Handoffs

1. **`PlannerAgent`** — Loads active lessons from `qa/lessons.json`, sanitizes brand terms, splits `source_markdown` into self-contained beats (default 30–38 words, tightened automatically if a prior lesson lowered `max_words`), and writes `beat_manifest.json`.
2. **`AvatarGeneratorAgent`** — Runs the configured adapter (`flow_browser_pool` or `qwen3_latentsync`) with active prompt guards injected from `qa/lessons.json`. Reuses cached clips by content hash so passing beats are never regenerated.
3. **`StageRendererAgent`** — Prepares the continuous Remotion + Three.js render spec (`--gl=angle` on macOS, `--gl=swangle` on Linux, `--concurrency=2`) with zero-flash card swaps.
4. **`AssemblerAgent`** — Builds the zero-overlap PCM breath-padded audio spec, two-pass linear EBU R128 loudness normalization (`-16 LUFS` / `-1.5 dBTP`), and adaptive `1.00× ↔ 1.07×` PiP seam plan.
5. **`QAWatcherAgent`** — Audits join boundaries (`t-0.1s`..`t+0.1s`) for luma/color histogram jumps, freeze/black frames, audio pop/click spikes, silence padding guards (`>=0.10s` lead, `>=0.14s` tail), loudness variance, zero-BGM floor, CFR `30/1`, and exact A/V duration (`sum(durs) - (N-1)*xfade_d` within `0.05s`). Writes structured `qa_report.json`.
6. **`RefinerAgent`** — Maps every failing category in `qa_report.json` to a deterministic prompt or parameter fix, appends deduplicated learnings to `qa/lessons.json`, and returns only the failing `beat_id`s for targeted regeneration.

## Retry & Circuit-Breaker Policy

- Passing beats are pinned in cache and skipped on retry.
- Each failing beat gets at most **`max_retries_per_beat = 2`** targeted regeneration attempts.
- If a beat still fails after 2 retries, the circuit breaker marks it `escalated` and stops the loop cleanly so credits and compute are never burned indefinitely.
