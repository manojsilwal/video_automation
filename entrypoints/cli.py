from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

from engine.logging_utils import format_debug_summary, summarize_run_log
from engine.orchestrator import run_job
from engine.planner import build_manifest
from engine.swarm import SwarmRunner
from engine.validator import load_json, validate_request
from qa.refiner import QA_DIR, list_lessons_view, refine_from_report
from qa.watcher import synthetic_healthy_samples, watch_boundaries


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="video-auto", description="video_automation CLI runner")
    sub = parser.add_subparsers(dest="command", required=True)

    p_val = sub.add_parser("validate", help="Validate a video_request.v1 JSON payload")
    p_val.add_argument("--request", required=True)

    p_plan = sub.add_parser("plan", help="Emit beat_manifest.json for a request payload")
    p_plan.add_argument("--request", required=True)

    p_run = sub.add_parser("run", help="Execute a single-pass job (dry-run by default)")
    p_run.add_argument("--request", required=True)
    p_run.add_argument("--jobs-dir", default="jobs")
    p_run.add_argument("--live", action="store_true", help="Disable dry-run and invoke real adapters")
    p_run.add_argument("--skip-generate", action="store_true")

    p_swarm = sub.add_parser("swarm-run", help="Run the closed-loop 6-agent swarm pipeline")
    p_swarm.add_argument("--request", required=True)
    p_swarm.add_argument("--jobs-dir", default="jobs")
    p_swarm.add_argument("--runs-dir", default="runs")
    p_swarm.add_argument("--lessons-dir", default=str(QA_DIR))
    p_swarm.add_argument("--max-retries", type=int, default=2)
    p_swarm.add_argument("--verbose", action="store_true")
    p_swarm.add_argument("--live", action="store_true")

    p_watch = sub.add_parser("qa-watch", help="Audit join boundaries and output qa_report.json")
    p_watch.add_argument("--request", required=True)
    p_watch.add_argument("--out", default="")

    p_refine = sub.add_parser("refine", help="Classify and persist lessons from a qa_report.json file")
    p_refine.add_argument("--report", required=True)
    p_refine.add_argument("--domain", default="investor_academy")
    p_refine.add_argument("--lessons-dir", default=str(QA_DIR))

    p_list = sub.add_parser("lessons-list", help="Inspect generic and domain-scoped lessons")
    p_list.add_argument("--domain", default=None)
    p_list.add_argument("--lessons-dir", default=str(QA_DIR))

    p_dbg = sub.add_parser("debug-log", help="Inspect structured JSONL logs for a run")
    p_dbg.add_argument("run_id")
    p_dbg.add_argument("--runs-dir", default="runs")
    p_dbg.add_argument("--only-errors", action="store_true")
    p_dbg.add_argument("--slow-ms", type=float, default=500.0)

    p_glogin = sub.add_parser("gemini-login", help="Launch Desktop Chrome to sign into Gemini Web App once")
    p_glogin.add_argument("--cdp", action="store_true", help="Expose local CDP port (default 9223)")

    p_ginsp = sub.add_parser("gemini-inspect", help="Inspect signed-in Gemini Web App DOM controls")
    p_ginsp.add_argument("--cdp-port", type=int, default=0)
    p_ginsp.add_argument("--profile-dir", default="")

    args = parser.parse_args(argv)

    repo_root = Path(__file__).resolve().parent.parent

    if args.command == "gemini-login":
        script = repo_root / "scripts" / "login_gemini_profile.sh"
        cmd = ["bash", str(script)]
        if args.cdp:
            cmd.append("--cdp")
        return subprocess.run(cmd, check=False).returncode

    if args.command == "gemini-inspect":
        worker = repo_root / "scripts" / "gemini_web_worker.mjs"
        node_bin = os.environ.get("VIDEO_AUTO_GEMINI_NODE_BIN", "node")
        if shutil.which(node_bin) is None:
            print(f"ERROR: Node runtime not found on PATH ({node_bin!r})", file=sys.stderr)
            return 1
        cmd = [node_bin, str(worker), "inspect"]
        if args.cdp_port:
            cmd.extend(["--cdp-port", str(args.cdp_port)])
        if args.profile_dir:
            cmd.extend(["--profile-dir", args.profile_dir])
        return subprocess.run(cmd, check=False).returncode

    if args.command == "lessons-list":
        print(json.dumps(list_lessons_view(domain=args.domain, lessons_dir=args.lessons_dir), indent=2))
        return 0

    if args.command == "debug-log":
        summary = summarize_run_log(args.run_id, runs_dir=args.runs_dir, slow_ms=args.slow_ms)
        print(format_debug_summary(summary, only_errors=args.only_errors))
        return 0

    if args.command == "refine":
        report = load_json(args.report)
        out = refine_from_report(report, domain=args.domain, lessons_dir=args.lessons_dir)
        print(json.dumps(out, indent=2))
        return 0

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

    if args.command == "qa-watch":
        manifest = build_manifest(payload)
        samples = synthetic_healthy_samples(manifest)
        report = watch_boundaries(
            manifest,
            samples,
            target_lufs=float(payload["constraints"]["loudness_lufs"]),
            zero_bgm=(payload["constraints"]["background_music"] is False),
        )
        data = report.to_dict()
        if args.out:
            out_path = Path(args.out)
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(data, indent=2))
        return 0 if report.passed else 2

    if args.command == "swarm-run":
        runner = SwarmRunner(
            jobs_dir=args.jobs_dir,
            runs_dir=args.runs_dir,
            lessons_dir=args.lessons_dir,
            max_retries_per_beat=args.max_retries,
            verbose=args.verbose,
        )
        res = runner.run(payload, dry_run=not args.live)
        print(json.dumps(res.to_dict(), indent=2))
        return 0 if res.status == "passed" else 2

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
