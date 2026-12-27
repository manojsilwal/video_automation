from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest

from engine.logging_utils import (
    RunLogger,
    format_debug_summary,
    load_run_events,
    redact_secrets,
    summarize_run_log,
)
from engine.swarm import SwarmRunner
from engine.validator import load_json
from qa.watcher import JoinBoundarySample

EXAMPLE = Path(__file__).resolve().parent.parent / "examples" / "stock_teacher_lesson.json"


class LoggingTests(unittest.TestCase):
    def test_secret_redaction(self) -> None:
        raw = {
            "token": "github_pat_ABCDEF1234567890",
            "note": "Authorization: Bearer my_secret_token_value_12345",
            "nested": ["sk-abcdefghijklmnopqrstuvwxyz1234", "api_key=supersecret99"],
        }
        redacted = redact_secrets(raw)
        dumped = json.dumps(redacted)
        self.assertNotIn("github_pat_", dumped)
        self.assertNotIn("my_secret_token_value_12345", dumped)
        self.assertNotIn("sk-abcdefghijklmnopqrstuvwxyz1234", dumped)
        self.assertNotIn("supersecret99", dumped)
        self.assertIn("[REDACTED]", dumped)

    def test_jsonl_schema_subprocess_and_failure_trace(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            logger = RunLogger(runs_dir=tmp, episode_id="ep-101", run_id="run-test-1")
            logger.record_subprocess(
                agent_role="AssemblerAgent",
                stage="ffmpeg_loudnorm",
                cmd=["ffmpeg", "-i", "in.wav", "token=secret123"],
                returncode=1,
                duration_ms=725.5,
                stdout="progress=end",
                stderr="Error: invalid sample rate Bearer abcd1234efgh5678",
                beat_id="ep-101_002",
            )
            logger.record_refiner_diff(
                lesson_applied=["learned-audio_pop_click"],
                prompt_override_diff={"before": "calm", "after": "calm; micro-pause"},
                failing_beat_ids=["ep-101_002"],
            )

            events = load_run_events("run-test-1", runs_dir=tmp)
            self.assertGreaterEqual(len(events), 2)
            required_keys = {
                "run_id",
                "episode_id",
                "beat_id",
                "agent_role",
                "stage",
                "event",
                "duration_ms",
                "status",
                "error",
                "metadata",
            }
            for ev in events:
                self.assertTrue(required_keys.issubset(ev.keys()))
            raw_text = logger.events_path.read_text(encoding="utf-8")
            self.assertNotIn("secret123", raw_text)
            self.assertNotIn("abcd1234efgh5678", raw_text)
            self.assertTrue(logger.tool_traces_path.exists())
            self.assertTrue(logger.refiner_diffs_path.exists())

            summary = summarize_run_log("run-test-1", runs_dir=tmp, slow_ms=500.0)
            self.assertEqual(summary["failure_count"], 1)
            self.assertEqual(len(summary["slow_stages"]), 1)
            text = format_debug_summary(summary)
            self.assertIn("run-test-1", text)
            self.assertIn("ffmpeg_loudnorm", text)

    def test_swarm_writes_plan_qa_events_and_retries(self) -> None:
        payload = load_json(EXAMPLE)
        with tempfile.TemporaryDirectory() as tmp:
            lessons_file = Path(tmp) / "lessons.json"
            lessons_file.write_text(json.dumps({"schema": "qa_lessons.v1", "lessons": []}), encoding="utf-8")
            runs_dir = Path(tmp) / "runs"

            def provider(manifest, attempt: int):
                b0, b1 = manifest.beats[0], manifest.beats[1]
                if attempt == 1:
                    return [
                        JoinBoundarySample(
                            beat_id=b0.beat_id,
                            next_beat_id=b1.beat_id,
                            timestamp_sec=b0.estimated_sec,
                            boundary_peak_delta_db=20.0,
                        )
                    ]
                return [
                    JoinBoundarySample(
                        beat_id=b0.beat_id,
                        next_beat_id=b1.beat_id,
                        timestamp_sec=b0.estimated_sec,
                    )
                ]

            runner = SwarmRunner(
                jobs_dir=Path(tmp) / "jobs",
                runs_dir=runs_dir,
                lessons_path=lessons_file,
                sample_provider=provider,
            )
            res = runner.run(payload, dry_run=True, run_id="run-swarm-dbg")
            self.assertEqual(res.status, "passed")
            rdir = runs_dir / "run-swarm-dbg"
            self.assertTrue((rdir / "events.jsonl").exists())
            self.assertTrue((rdir / "plan.json").exists())
            self.assertTrue((rdir / "qa_report.json").exists())
            self.assertTrue((rdir / "refiner_diffs.jsonl").exists())

            summary = summarize_run_log("run-swarm-dbg", runs_dir=runs_dir)
            self.assertEqual(summary["retried_beats"], [f"{payload['job_id']}_002"])
            self.assertEqual(summary["failure_count"], 1)


if __name__ == "__main__":
    unittest.main()
