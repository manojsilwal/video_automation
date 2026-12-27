from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from adapters.avatar import get_adapter
from assembly.stitcher import build_assembly_plan
from qa.gates import run_qa_gates

from .planner import build_manifest
from .validator import validate_request


def run_job(
    payload: dict[str, Any],
    jobs_dir: str | Path = "jobs",
    *,
    dry_run: bool = True,
    skip_generate: bool = False,
) -> dict[str, Any]:
    errors = validate_request(payload)
    if errors:
        raise ValueError("Invalid video_request.v1 payload:\n- " + "\n- ".join(errors))

    manifest = build_manifest(payload)
    job_root = Path(jobs_dir) / payload["job_id"]
    job_root.mkdir(parents=True, exist_ok=True)
    manifest_path = job_root / "beat_manifest.json"
    manifest_path.write_text(json.dumps(manifest.to_dict(), indent=2) + "\n", encoding="utf-8")

    adapter = get_adapter(payload["presenter"]["adapter"])
    adapter_results = []
    if not skip_generate:
        for beat in manifest.beats:
            res = adapter.generate_beat(
                beat=beat,
                presenter=payload["presenter"],
                constraints=payload["constraints"],
                output_dir=job_root / "clips",
                dry_run=dry_run,
            )
            adapter_results.append(res)

    assembly_plan = build_assembly_plan(
        manifest=manifest,
        constraints=payload["constraints"],
        output_dir=job_root / "build",
    )
    (job_root / "assembly_plan.json").write_text(
        json.dumps(assembly_plan, indent=2) + "\n", encoding="utf-8"
    )

    qa_report = run_qa_gates(payload=payload, manifest=manifest, dry_run=dry_run)
    qa_path = job_root / "qa_report.json"
    qa_path.write_text(json.dumps(qa_report.to_dict(), indent=2) + "\n", encoding="utf-8")

    return {
        "job_id": payload["job_id"],
        "status": "dry_run_ok" if dry_run else ("qa_passed" if qa_report.passed else "qa_failed"),
        "manifest_path": str(manifest_path),
        "qa_report_path": str(qa_path),
        "beat_count": len(manifest.beats),
        "estimated_total_sec": manifest.estimated_total_sec,
        "generated_clips": len(adapter_results),
        "qa_passed": qa_report.passed,
    }
