from __future__ import annotations

from typing import Any

from engine.orchestrator import run_job
from engine.validator import validate_request

try:
    from fastapi import FastAPI, HTTPException
except ImportError:  # pragma: no cover - optional extra
    FastAPI = None  # type: ignore[assignment]
    HTTPException = Exception  # type: ignore[assignment,misc]

app = FastAPI(title="video_automation API", version="0.1.0") if FastAPI else None
_JOBS: dict[str, dict[str, Any]] = {}

if app is not None:

    @app.get("/healthz")
    def healthz() -> dict[str, str]:
        return {"status": "ok"}

    @app.post("/v1/jobs", status_code=202)
    def create_job(payload: dict[str, Any], dry_run: bool = True) -> dict[str, Any]:
        errors = validate_request(payload)
        if errors:
            raise HTTPException(status_code=422, detail=errors)
        result = run_job(payload, dry_run=dry_run)
        _JOBS[result["job_id"]] = result
        return result

    @app.get("/v1/jobs/{job_id}")
    def get_job(job_id: str) -> dict[str, Any]:
        if job_id not in _JOBS:
            raise HTTPException(status_code=404, detail="job not found")
        return _JOBS[job_id]
