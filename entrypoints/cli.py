from __future__ import annotations

import argparse
import json
import sys

from engine.orchestrator import run_job
from engine.planner import build_manifest
from engine.validator import load_json, validate_request


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="video-auto", description="video_automation CLI runner")
    sub = parser.add_subparsers(dest="command", required=True)

    p_val = sub.add_parser("validate", help="Validate a video_request.v1 JSON payload")
    p_val.add_argument("--request", required=True)

    p_plan = sub.add_parser("plan", help="Emit beat_manifest.json for a request payload")
    p_plan.add_argument("--request", required=True)

    p_run = sub.add_parser("run", help="Execute a job (dry-run by default)")
    p_run.add_argument("--request", required=True)
    p_run.add_argument("--jobs-dir", default="jobs")
    p_run.add_argument("--live", action="store_true", help="Disable dry-run and invoke real adapters")
    p_run.add_argument("--skip-generate", action="store_true")

    args = parser.parse_args(argv)
    payload = load_json(args.request)

    if args.command == "validate":
        errors = validate_request(payload)
        if errors:
            for e in errors:
                print(f"ERROR: {e}", file=sys.stderr)
            return 1
        print(f"VALID: {payload['job_id']}")
        return 0

    if args.command == "plan":
        errors = validate_request(payload)
        if errors:
            for e in errors:
                print(f"ERROR: {e}", file=sys.stderr)
            return 1
        print(json.dumps(build_manifest(payload).to_dict(), indent=2))
        return 0

    result = run_job(
        payload,
        jobs_dir=args.jobs_dir,
        dry_run=not args.live,
        skip_generate=args.skip_generate,
    )
    print(json.dumps(result, indent=2))
    return 0 if result["qa_passed"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
