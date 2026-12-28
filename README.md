# video_automation

Standalone, domain-agnostic engine for producing automated AI avatar educational videos with zero background music, anchored cross-clip consistency, continuous Remotion + Three.js visuals, two-pass FFmpeg audio normalization, structured JSONL debug logging, and a closed-loop 6-agent QA & Self-Refinement swarm.

Callers (such as `tradetalkapp` or AI agents) pass one self-contained `video_request.v1` JSON payload describing topic context, duration budget, taste preset, presenter adapter, hard constraints, and output targets. Zero imports from `tradetalkapp`.

## Quickstart

```bash
python3 -m entrypoints.cli validate --request examples/stock_teacher_lesson.json
python3 -m entrypoints.cli plan --request examples/stock_teacher_lesson.json
python3 -m entrypoints.cli swarm-run --request examples/stock_teacher_lesson.json --verbose
python3 -m entrypoints.cli debug-log <run_id>
python3 -m entrypoints.cli qa-watch --request examples/stock_teacher_lesson.json --out jobs/qa_report.json
python3 -m entrypoints.cli refine --report jobs/qa_report.json
python3 -m unittest discover -s tests -v
```

### Autonomous Agent Harness (`harness-run`, end-to-end)

Resumable closed-loop harness connecting Gemini Web generation, real per-clip QA, automatic scoped self-improvement, real FFmpeg broadcast assembly (`1080p@30fps CFR BT.709`, two-pass `-16 LUFS`, `.srt`/`.vtt`), and full-length final QA:

```bash
# Dry-run plan check
python3 -m entrypoints.cli harness-run --request episodes/ep-101/video_request.json --verbose

# Live resumable run (skips already qa_passed beats, pauses cleanly on quota cooldown)
python3 -m entrypoints.cli harness-run \
  --request episodes/ep-101/video_request.json \
  --live --resume --limit 5 --verbose

# Inspect checkpointed job progress
python3 -m entrypoints.cli harness-status --job-id ep-101
```

See `AGENTS.md` and `.agents/skills/video-agent-harness/SKILL.md` for agent execution guidance.

### Gemini Web App Backend (`gemini_web`, default)

Videos are generated via the signed-in **Gemini Web App** (`https://gemini.google.com/app`) using a persistent Desktop Chrome profile (`~/.video-factory/chrome-profiles/gemini-web`) — zero API keys and zero Google Flow credits. `flow_browser_pool` and `qwen3_latentsync` remain available for backward compatibility.

```bash
cd scripts && PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD=1 npm install
cd ..
python3 -m entrypoints.cli gemini-login          # sign in once, then Cmd+Q
python3 -m entrypoints.cli gemini-inspect        # optional DOM check
node scripts/gemini_web_worker.mjs run-manifest \
  --manifest jobs/ep-101/beat_manifest.json \
  --beat ep-101_001 \
  --ref-image avatars/manoj/studio_mic_anchor.png
# Optional: append --ref-video avatars/manoj/motion_ref_3s.mp4
```

```bash
# Full-length video + audio QA (ffprobe, black/freeze, PCM pops/BGM, Whisper transcript/WPM)
python3 -m entrypoints.cli qa-watch-video \
  --video jobs/ep-101/clips/ep-101_001.mp4 \
  --mode clip \
  --request episodes/ep-101/video_request.json \
  --manifest jobs/ep-101/beat_manifest.json \
  --beat ep-101_001 \
  --out jobs/ep-101/qa_ep-101_001.json \
  --auto-refine

# Feed multimodal watch findings back into scoped self-improvement stores
python3 -m entrypoints.cli qa-feedback \
  --report jobs/ep-101/qa_ep-101_001.json \
  --domain investor_academy \
  --finding "00:04.2|error|framing_or_mic_obstruction|ep-101_001|Mic slightly high" \
  --auto-refine
```

See `.agents/skills/video-qa-watch/SKILL.md` for the full-length multimodal watch-and-refine workflow.

Every `swarm-run` writes `runs/<run_id>/events.jsonl`, `plan.json`, `qa_report.json`, and `refiner_diffs.jsonl` (when fixes apply) with automatic secret/token redaction. See `docs/SWARM_ARCHITECTURE.md` for role handoffs and circuit-breaker retries.

## Optional Extras

- `pip install -e ".[schema]"` — strict Draft 2020-12 JSON Schema validation
- `pip install -e ".[api]"` — FastAPI HTTP/webhook job API (`uvicorn entrypoints.http_api:app`)
- `pip install -e ".[mcp]"` — MCP tool server (`python3 -m entrypoints.mcp_server`)

## Push to GitHub

```bash
cd video_automation
git init -b main
git add .
git commit -m "feat: add swarm, QA watcher, refiner loop, and JSONL debug logging"
git remote add origin https://github.com/manojsilwal/video_automation.git
git push -u origin main
```
