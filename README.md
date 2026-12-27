# video_automation

Standalone, domain-agnostic engine for producing automated AI avatar educational videos with zero background music, anchored cross-clip consistency, continuous Remotion + Three.js visuals, two-pass FFmpeg audio normalization, and automated QA gates.

Callers (such as `tradetalkapp` or AI agents) pass one self-contained `video_request.v1` JSON payload describing topic context, duration budget, taste preset, presenter adapter, hard constraints, and output targets. Zero imports from `tradetalkapp`.

## Quickstart

```bash
python3 -m entrypoints.cli validate --request examples/stock_teacher_lesson.json
python3 -m entrypoints.cli plan --request examples/stock_teacher_lesson.json
python3 -m entrypoints.cli run --request examples/stock_teacher_lesson.json
python3 -m unittest discover -s tests -v
```

For headless Remotion + Three.js renders inside `studio/`:

```bash
cd studio && npm install
npm run render:mac    # uses --gl=angle --concurrency=2
npm run render:linux  # uses --gl=swangle --concurrency=2
```

## Optional Extras

- `pip install -e ".[schema]"` — strict Draft 2020-12 JSON Schema validation
- `pip install -e ".[api]"` — FastAPI HTTP/webhook job API (`uvicorn entrypoints.http_api:app`)
- `pip install -e ".[mcp]"` — MCP tool server (`python3 -m entrypoints.mcp_server`)

## Push to GitHub

```bash
cd video_automation
git init -b main
git add .
git commit -m "chore: bootstrap standalone video_automation scaffold"
git remote add origin https://github.com/manojsilwal/video_automation.git
git push -u origin main
```
