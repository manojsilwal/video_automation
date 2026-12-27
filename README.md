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
