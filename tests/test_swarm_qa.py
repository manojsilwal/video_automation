from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest

from engine.planner import build_manifest
from engine.swarm import SwarmRunner
from engine.validator import load_json
from qa.refiner import load_active_lessons, refine_from_report
from qa.watcher import (
    JoinBoundarySample,
    check_ffprobe_schema,
    expected_merged_duration,
    watch_boundaries,
)

EXAMPLE = Path(__file__).resolve().parent.parent / "examples" / "stock_teacher_lesson.json"


class SwarmAndQATests(unittest.TestCase):
    def test_expected_duration_and_ffprobe_schema(self) -> None:
        self.assertAlmostEqual(expected_merged_duration([10.0, 10.0, 10.0], xfade_sec=0.12), 29.76, places=4)
        good_probe = {
            "streams": [
                {"codec_type": "video", "width": 1920, "height": 1080, "r_frame_rate": "30/1", "avg_frame_rate": "30/1", "pix_fmt": "yuv420p"},
                {"codec_type": "audio", "sample_rate": "48000", "channels": 2},
            ]
        }
        self.assertEqual(check_ffprobe_schema(good_probe), [])
        bad_probe = {
            "streams": [
                {"codec_type": "video", "width": 1280, "height": 720, "r_frame_rate": "29.97/1", "avg_frame_rate": "30/1", "pix_fmt": "yuv420p"},
            ]
        }
        self.assertGreaterEqual(len(check_ffprobe_schema(bad_probe)), 2)

    def test_detect_log_lesson_and_targeted_retry(self) -> None:
        payload = load_json(EXAMPLE)
        with tempfile.TemporaryDirectory() as tmp:
            lessons_file = Path(tmp) / "lessons.json"
            lessons_file.write_text(json.dumps({"schema": "qa_lessons.v1", "lessons": []}), encoding="utf-8")

            def provider(manifest, attempt: int):
                b0, b1 = manifest.beats[0], manifest.beats[1]
                if attempt == 1:
                    # Inject a luma jump + audio pop on beat 2 only
                    return [
                        JoinBoundarySample(
                            beat_id=b0.beat_id,
                            next_beat_id=b1.beat_id,
                            timestamp_sec=b0.estimated_sec,
                            luma_before=100.0,
                            luma_after=145.0,
                            hist_delta=0.35,
                            boundary_peak_delta_db=18.0,
                            lead_pad_sec=0.05,
                            tail_pad_sec=0.08,
                            integrated_lufs=-13.5,
                            noise_floor_db=-38.0,
                        )
                    ]
                # Second attempt passes cleanly
                return [
                    JoinBoundarySample(
                        beat_id=b0.beat_id,
                        next_beat_id=b1.beat_id,
                        timestamp_sec=b0.estimated_sec,
                    )
                ]

            runner = SwarmRunner(
                jobs_dir=Path(tmp) / "jobs",
                lessons_path=lessons_file,
                max_retries_per_beat=2,
                sample_provider=provider,
            )
            res = runner.run(payload, dry_run=True)

            self.assertEqual(res.status, "passed")
            self.assertEqual(res.attempts, 2)
            # Initial pass generated all 4 beats; retry regenerated ONLY the failing beats (b0, b1)
            self.assertEqual(len(res.regenerated_beat_ids), 6)
            self.assertIn("learned-luma_color_jump", res.lessons_learned)
            self.assertIn("learned-audio_pop_click", res.lessons_learned)
            self.assertIn("learned-bgm_floor_detected", res.lessons_learned)
            active = load_active_lessons(lessons_file)
            self.assertGreaterEqual(len(active), 4)

    def test_circuit_breaker_escalates_after_max_retries(self) -> None:
        payload = load_json(EXAMPLE)
        with tempfile.TemporaryDirectory() as tmp:
            lessons_file = Path(tmp) / "lessons.json"
            lessons_file.write_text(json.dumps({"schema": "qa_lessons.v1", "lessons": []}), encoding="utf-8")

            def always_fail(manifest, attempt: int):
                b0, b1 = manifest.beats[0], manifest.beats[1]
                return [
                    JoinBoundarySample(
                        beat_id=b0.beat_id,
                        next_beat_id=b1.beat_id,
                        timestamp_sec=b0.estimated_sec,
                        luma_before=100.0,
                        luma_after=150.0,
                        hist_delta=0.40,
                    )
                ]

            runner = SwarmRunner(
                jobs_dir=Path(tmp) / "jobs",
                lessons_path=lessons_file,
                max_retries_per_beat=2,
                sample_provider=always_fail,
            )
            res = runner.run(payload, dry_run=True)
            self.assertEqual(res.status, "escalated")
            self.assertEqual(res.attempts, 3)  # 1 initial + 2 targeted retries
            self.assertEqual(len(res.escalated_beat_ids), 1)

    def test_manual_refine_updates_lessons(self) -> None:
        payload = load_json(EXAMPLE)
        manifest = build_manifest(payload)
        b0, b1 = manifest.beats[0], manifest.beats[1]
        report = watch_boundaries(
            manifest,
            [
                JoinBoundarySample(
                    beat_id=b0.beat_id,
                    next_beat_id=b1.beat_id,
                    timestamp_sec=b0.estimated_sec,
                    frame_diff=0.0001,
                )
            ],
        )
        self.assertFalse(report.passed)
        with tempfile.TemporaryDirectory() as tmp:
            lf = Path(tmp) / "lessons.json"
            out = refine_from_report(report.to_dict(), lessons_path=lf)
            self.assertIn("learned-freeze_or_black_frame", out["lesson_ids_updated"])


if __name__ == "__main__":
    unittest.main()
