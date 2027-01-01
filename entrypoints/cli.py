from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

from assembly.shorts_vertical import SHORT_RECUT_CONFIGS, recut_episode_to_short
from engine.harness import AgentHarness
from engine.logging_utils import format_debug_summary, summarize_run_log
from engine.orchestrator import run_job
from engine.planner import build_manifest
from engine.swarm import SwarmRunner
from engine.validator import load_json, validate_request
from qa.refiner import QA_DIR, get_request_domain, list_lessons_view, refine_from_report
from qa.video_inspector import append_findings_to_report, inspect_video, parse_finding_spec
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
    p_glogin.add_argument(
        "--profile-dir",
        default="",
        help="Persistent Chrome profile dir (default: ~/.video-factory/chrome-profiles/gemini-web)",
    )

    p_ginsp = sub.add_parser("gemini-inspect", help="Inspect signed-in Gemini Web App DOM controls")
    p_ginsp.add_argument("--cdp-port", type=int, default=0)
    p_ginsp.add_argument("--profile-dir", default="")

    p_wv = sub.add_parser(
        "qa-watch-video",
        help="Run real full-length ffprobe/ffmpeg/PCM/Whisper QA on a video file",
    )
    p_wv.add_argument("--video", required=True)
    p_wv.add_argument("--mode", choices=["clip", "final"], default="clip")
    p_wv.add_argument("--request", default="")
    p_wv.add_argument("--manifest", default="")
    p_wv.add_argument("--beat", default="episode")
    p_wv.add_argument("--expected-script", default="")
    p_wv.add_argument("--domain", default="")
    p_wv.add_argument("--out", default="")
    p_wv.add_argument("--no-whisper", action="store_true")
    p_wv.add_argument("--width", type=int, default=0, help="Expected final width (0 = auto from request or 1920)")
    p_wv.add_argument("--height", type=int, default=0, help="Expected final height (0 = auto from request or 1080)")
    p_wv.add_argument("--auto-refine", action="store_true")
    p_wv.add_argument("--lessons-dir", default=str(QA_DIR))

    p_fb = sub.add_parser(
        "qa-feedback",
        help="Append multimodal QA watch findings to a report and auto-refine lessons",
    )
    p_fb.add_argument("--report", required=True)
    p_fb.add_argument("--domain", default="investor_academy")
    p_fb.add_argument(
        "--finding",
        action="append",
        default=[],
        help="Repeatable finding in format '<ts>|<severity>|<category>|<beat_id>|<detail>'",
    )
    p_fb.add_argument("--mark-visual-checked", action="store_true")
    p_fb.add_argument("--auto-refine", action="store_true")
    p_fb.add_argument("--lessons-dir", default=str(QA_DIR))

    p_hr = sub.add_parser(
        "harness-run",
        help="Run the resumable closed-loop AgentHarness (generate -> QA -> refine -> assemble -> final QA)",
    )
    p_hr.add_argument("--request", required=True)
    p_hr.add_argument("--live", action="store_true", help="Run live adapter + FFmpeg assembly + real QA")
    p_hr.add_argument("--beats", nargs="+", default=None, help="Optional subset of beat_ids to process")
    p_hr.add_argument("--limit", type=int, default=0, help="Max new beat generations in this run (0 = unlimited)")
    p_hr.add_argument("--resume", dest="resume", action="store_true", default=True)
    p_hr.add_argument("--no-resume", dest="resume", action="store_false")
    p_hr.add_argument("--model", default=None, help="Override Gemini Web model selector (e.g. 'Neon High' or 'Helium')")
    p_hr.add_argument(
        "--profile-dir",
        action="append",
        default=[],
        help="Gemini Web Chrome profile dir(s); repeat or comma-separate for ordered failover (default: auto-discover gemini-web*)",
    )
    p_hr.add_argument(
        "--no-profile-failover",
        action="store_true",
        help="Strictly use only the first profile without switching on quota exhaustion",
    )
    p_hr.add_argument("--max-retries", type=int, default=2)
    p_hr.add_argument("--skip-assemble", action="store_true")
    p_hr.add_argument("--no-whisper", action="store_true")
    p_hr.add_argument("--jobs-dir", default="jobs")
    p_hr.add_argument("--runs-dir", default="runs")
    p_hr.add_argument("--lessons-dir", default=str(QA_DIR))
    p_hr.add_argument("--verbose", action="store_true")

    p_hs = sub.add_parser("harness-status", help="Inspect checkpointed harness_state.json for a job")
    p_hs.add_argument("--job-id", required=True)
    p_hs.add_argument("--jobs-dir", default="jobs")

    p_ns = sub.add_parser(
        "neon-scene-gen",
        help="Generate a custom 1920x1080 HTML5 animated pictorial scene via Gemini Neon High (zero Veo video quota)",
    )
    p_ns.add_argument("--request", required=True)
    p_ns.add_argument("--beat", required=True)
    p_ns.add_argument("--out", required=True)
    p_ns.add_argument("--model", default="Neon High")
    p_ns.add_argument("--profile-dir", default="")
    p_ns.add_argument("--jobs-dir", default="jobs")

    p_sr = sub.add_parser(
        "shorts-recut",
        help="Zero-quota recut of completed 16:9 episodes into native 1080x1920 (9:16) Shorts/TikTok/Reels",
    )
    p_sr.add_argument("--all", action="store_true", help="Recut all 9 episodes in SHORT_RECUT_CONFIGS")
    p_sr.add_argument("--episodes", nargs="+", default=[], help="Specific job_ids (e.g. ep-106 ep-109)")
    p_sr.add_argument("--jobs-dir", default="jobs")
    p_sr.add_argument("--run-qa", action="store_true", help="Run real 1080x1920 broadcast QA after each render")
    p_sr.add_argument("--no-whisper", action="store_true", help="Skip Whisper during Shorts recut QA")

    args = parser.parse_args(argv)

    repo_root = Path(__file__).resolve().parent.parent

    if args.command == "gemini-login":
        script = repo_root / "scripts" / "login_gemini_profile.sh"
        cmd = ["bash", str(script)]
        if args.cdp:
            cmd.append("--cdp")
        env = os.environ.copy()
        if args.profile_dir:
            env["VIDEO_AUTO_GEMINI_PROFILE_DIR"] = os.path.expanduser(args.profile_dir)
        return subprocess.run(cmd, env=env, check=False).returncode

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

    if args.command == "neon-scene-gen":
        req_payload = load_json(args.request)
        manifest = build_manifest(req_payload)
        job_dir = Path(args.jobs_dir) / manifest.job_id
        job_dir.mkdir(parents=True, exist_ok=True)
        manifest_path = job_dir / "beat_manifest.json"
        manifest_path.write_text(json.dumps(manifest.to_dict(), indent=2) + "\n", encoding="utf-8")

        worker = repo_root / "scripts" / "gemini_neon_scene_gen.mjs"
        node_bin = os.environ.get("VIDEO_AUTO_GEMINI_NODE_BIN", "node")
        if shutil.which(node_bin) is None:
            print(f"ERROR: Node runtime not found on PATH ({node_bin!r})", file=sys.stderr)
            return 1
        cmd = [
            node_bin,
            str(worker),
            "--manifest",
            str(manifest_path.resolve()),
            "--beat",
            args.beat,
            "--out",
            str(Path(args.out).resolve()),
            "--model",
            args.model,
        ]
        if args.profile_dir:
            cmd.extend(["--profile-dir", os.path.expanduser(args.profile_dir)])
        return subprocess.run(cmd, cwd=str(repo_root / "scripts"), check=False).returncode

    if args.command == "lessons-list":
        print(json.dumps(list_lessons_view(domain=args.domain, lessons_dir=args.lessons_dir), indent=2))
        return 0

    if args.command == "shorts-recut":
        targets = sorted(SHORT_RECUT_CONFIGS.keys()) if args.all else list(args.episodes)
        if not targets:
            print("ERROR: Specify --all or --episodes <ep-101 ...>", file=sys.stderr)
            return 1
        results = []
        any_failed = False
        for jid in targets:
            print(f"[shorts-recut] rendering {jid} -> 1080x1920 9:16 ...", file=sys.stderr, flush=True)
            res = recut_episode_to_short(
                jid,
                jobs_dir=args.jobs_dir,
                run_qa=args.run_qa,
                run_whisper=not args.no_whisper,
            )
            results.append(res)
            if args.run_qa and res["qa_passed"] is False:
                any_failed = True
            print(
                f"[shorts-recut] done {jid}: {res['duration_sec']:.2f}s qa_passed={res['qa_passed']} -> {res['final_video_path']}",
                file=sys.stderr,
                flush=True,
            )
        print(json.dumps({"count": len(results), "all_qa_passed": not any_failed, "results": results}, indent=2))
        return 2 if any_failed else 0

    if args.command == "harness-status":
        harness = AgentHarness(jobs_dir=args.jobs_dir)
        state = harness.load_state(args.job_id)
        if state is None:
            print(f"ERROR: No harness_state.json found for job '{args.job_id}'", file=sys.stderr)
            return 1
        beats = state.get("beats") or {}
        counts: dict[str, int] = {}
        for bs in beats.values():
            st = str(bs.get("status", "unknown"))
            counts[st] = counts.get(st, 0) + 1
        print(json.dumps({"summary_counts": counts, "state": state}, indent=2))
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

    if args.command == "qa-watch-video":
        req_payload = load_json(args.request) if args.request else {}
        domain = args.domain or (get_request_domain(req_payload) if req_payload else "investor_academy")
        job_id = str(req_payload.get("job_id") or Path(args.video).stem)
        forbidden_terms = list((req_payload.get("content") or {}).get("forbidden_terms") or [])
        constraints = req_payload.get("constraints") or {}
        zero_bgm = bool(constraints.get("background_music", False) is False)
        target_lufs = float(constraints.get("loudness_lufs", -16.0))
        target_wpm = float((req_payload.get("duration") or {}).get("target_wpm", 135.0))
        max_wpm = max(168.0, target_wpm + 35.0)

        expected_script = args.expected_script or ""
        role = "intro"
        beat_id = args.beat
        if args.manifest:
            manifest_data = load_json(args.manifest)
            beats = manifest_data.get("beats") or []
            if args.beat and args.beat != "episode":
                match = next((b for b in beats if b.get("beat_id") == args.beat), None)
                if match is not None:
                    if not expected_script:
                        expected_script = str(match.get("text") or "")
                    role = str(match.get("role") or "intro")
            elif not expected_script:
                expected_script = " ".join(str(b.get("text") or "") for b in beats).strip()
        elif not expected_script and req_payload:
            expected_script = str((req_payload.get("content") or {}).get("source_markdown") or "")

        req_video_spec = str((req_payload.get("outputs") or {}).get("video") or "")
        exp_w = args.width or (1080 if req_video_spec.startswith("1080x1920") else 1920)
        exp_h = args.height or (1920 if req_video_spec.startswith("1080x1920") else 1080)

        report = inspect_video(
            args.video,
            mode=args.mode,
            job_id=job_id,
            beat_id=beat_id,
            role=role,
            expected_script=expected_script or None,
            forbidden_terms=forbidden_terms,
            target_lufs=target_lufs,
            zero_bgm=zero_bgm,
            max_wpm=max_wpm,
            run_whisper=not args.no_whisper,
            expected_width=exp_w,
            expected_height=exp_h,
        )
        if args.out:
            out_path = Path(args.out)
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")

        output: dict[str, object] = {"report": report}
        if args.auto_refine and not report["passed"]:
            output["refinement"] = refine_from_report(
                report,
                domain=domain,
                run_id=job_id,
                lessons_dir=args.lessons_dir,
            )
        print(json.dumps(output if args.auto_refine else report, indent=2))
        return 0 if report["passed"] else 2

    if args.command == "qa-feedback":
        parsed = [parse_finding_spec(spec) for spec in args.finding]
        updated = append_findings_to_report(
            args.report,
            parsed,
            mark_visual_checked=bool(args.mark_visual_checked or not parsed or True),
        )
        output = {"report": updated}
        if args.auto_refine and not updated["passed"]:
            output["refinement"] = refine_from_report(
                updated,
                domain=args.domain,
                run_id=str(updated.get("job_id", "feedback")),
                lessons_dir=args.lessons_dir,
            )
        print(json.dumps(output, indent=2))
        return 0 if updated["passed"] else 2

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

    if args.command == "harness-run":
        harness = AgentHarness(
            jobs_dir=args.jobs_dir,
            runs_dir=args.runs_dir,
            lessons_dir=args.lessons_dir,
            max_retries_per_beat=args.max_retries,
            profile_dirs=args.profile_dir or None,
            allow_profile_failover=not args.no_profile_failover,
            run_whisper=not args.no_whisper,
            verbose=args.verbose,
        )
        hres = harness.run(
            payload,
            dry_run=not args.live,
            beats_filter=args.beats,
            limit=args.limit,
            resume=args.resume,
            model=args.model,
            skip_assemble=args.skip_assemble,
        )
        print(json.dumps(hres.to_dict(), indent=2))
        return 0 if hres.status == "passed" else (3 if hres.status in {"quota_paused", "partial_limit_reached"} else 2)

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
