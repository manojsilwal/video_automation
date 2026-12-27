# Episode 1.1 Pilot Runbook (`ep-101` · StockMarketBench Investor Academy)

Lesson: **Price vs. Intrinsic Value: One Bakery Example + Live Demo** (`22` self-contained beats, `~5m 15s` at `150 WPM`, zero background music, `domain: "investor_academy"`).

Structure (enforced by domain lesson `domain-ia-single-topic-example-live-demo`):
- **Single key topic**: Price vs. Intrinsic Value (and Margin of Safety).
- **One concrete numerical example**: Oak Street Bakery (`1,000` shares, `$40` price = `$40,000`, `$6,000/yr` FCF × `10` = `$60,000` value = `$60/share`, `$20` gap = `33%` margin of safety; stress test at `$5,000/yr` FCF = `$50/share` = `20%` buffer).
- **Live demo walkthrough**: Beats `ep-101_015`–`ep-101_020` walk step-by-step on **`stockmarketbench.com`** (ticker search → market price → modeled intrinsic value → margin of safety gap → sensitivity/assumptions stress test → watchlist interpretation).

## Primary Workflow: Gemini Web App (`gemini_web`)

`ep-101` now defaults to the **Gemini Web App** (`https://gemini.google.com/app`, `adapter: "gemini_web"` in `episodes/ep-101/video_request.json`) — zero API keys and zero Google Flow credits. The Google Flow (`flow-mcp`) steps below are kept as a legacy/optional fallback.

```bash
# 1. One-time manual Chrome login (saves ~/.video-factory/chrome-profiles/gemini-web)
python3 -m entrypoints.cli gemini-login

# 2. Generate Beat 1 (ep-101_001) using the saved avatar anchor frame (optionally add --ref-video avatars/manoj/motion_ref_3s.mp4)
node scripts/gemini_web_worker.mjs run-manifest \
  --manifest jobs/ep-101/beat_manifest.json \
  --beat ep-101_001 \
  --ref-image avatars/manoj/studio_mic_anchor.png

# 3. Or run the full episode live through the CLI
python3 -m entrypoints.cli run --request episodes/ep-101/video_request.json --live
```

---

## 1. Pre-flight check (local Mac Terminal)

```bash
python3 -m entrypoints.cli validate --request episodes/ep-101/video_request.json
python3 -m entrypoints.cli lessons-list --domain investor_academy
python3 -m entrypoints.cli swarm-run --request episodes/ep-101/video_request.json --verbose
```

## 2. Generate Beat 1 Intro (720p) & lock master anchor

1. Confirm `flow-mcp` session is logged in (`flow_status`, `flow_characters`, `flow_voices`).
2. Generate row 1 (`ep-101_001`) from `episodes/ep-101/flow_prompts.csv` at `720p` using your saved `@MentorAvatar` + saved Flow Voice reference (zero background music).
3. Review framing, exposure, wardrobe, and voice tone, then extract the anchor frame:

```bash
ffmpeg -ss 1.0 -i jobs/ep-101/clips/ep-101_001.mp4 -frames:v 1 jobs/ep-101/intro_anchor.png
```

4. Upload `jobs/ep-101/intro_anchor.png` into the active Google Flow project via `flow_assets` (`upload`) as **`IntroStudioAnchor`**.

## 3. Spot-check Beats 2–4 before batching

- Generate `ep-101_002`, `ep-101_003`, and `ep-101_004` at `360p` (corner PiP) passing **both** `@MentorAvatar` **and** `IntroStudioAnchor` + the exact saved Flow Voice reference.
- Verify background, lighting, framing, and vocal cadence match Beat 1 cleanly before queuing `ep-101_005` through `ep-101_021` (`360p`) and `ep-101_022` outro (`720p`).
- Record clean `1920x1080` screen-capture clips of `stockmarketbench.com` for live demo beats `ep-101_015`–`ep-101_020` (save under `jobs/ep-101/demo/`).
- If Flow drops near your `20`-credit reserve, route overflow beats to `gemini_web` or image-only `aistudio_web`.

## 4. Render continuous Remotion + Three.js stage

```bash
cd studio && npm install
npm run render:mac   # --gl=angle --concurrency=2 (use render:linux on CI)
```

- Beat 1 (`ep-101_001`) and Beat 22 (`ep-101_022`): full-screen presenter.
- Beats 2–14 and 21: bottom-right circular PiP (`264px`, `#38bdf8` ring, bottom `14%` clear for captions) over full-screen animated 2D/3D bakery visuals (`5–8` word labels only).
- Beats 15–20: bottom-right circular PiP (`264px`, `#38bdf8` ring, bottom `14%` clear for captions) over the `stockmarketbench.com` live demo screen capture with subtle highlight callouts.

## 5. Stitch, QA Watch, Self-Refine & Debug

```bash
# Two-pass linear EBU R128 (-16 LUFS / -1.5 dBTP / 48 kHz stereo), zero-overlap PCM breath padding,
# adaptive 1.00x<->1.07x broadcast cut on high-delta seams, CFR 30fps yuv420p
python3 -m entrypoints.cli qa-watch --request episodes/ep-101/video_request.json --out jobs/ep-101/qa_report.json
python3 -m entrypoints.cli refine --report jobs/ep-101/qa_report.json --domain investor_academy
python3 -m entrypoints.cli debug-log <run_id>
```

Keep raw clips, demo captures, anchor PNGs, and rendered MP4s under `jobs/ep-101/` (gitignored).
