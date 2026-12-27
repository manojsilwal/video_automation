from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest

from engine.planner import build_manifest
from engine.swarm import SwarmRunner
from engine.validator import load_json
from qa.refiner import load_scoped_lessons, refine_from_report
from assembly.stitcher import build_assembly_plan, stage1_normalize_cmd
from qa.watcher import (
    JoinBoundarySample,
    check_color_tags,
    check_ffprobe_schema,
    check_fullscreen_clip_resolution,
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

    def test_scoped_routing_generic_vs_domain_isolation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            qadir = Path(tmp) / "qa"
            # 1) Generic glitch routes ONLY to lessons_generic.json
            gen_report = {
                "job_id": "ep-101-test",
                "findings": [
                    {
                        "severity": "error",
                        "category": "audio_pop_click",
                        "detail": "pop spike 17.5 dB at cut boundary",
                    }
                ],
                "failing_beat_ids": ["ep-101-test_002"],
            }
            out_gen = refine_from_report(gen_report, domain="investor_academy", run_id="run-g1", lessons_dir=qadir)
            self.assertEqual(out_gen["lesson_ids_updated"], ["generic-audio_pop_click"])
            self.assertTrue((qadir / "lessons_generic.json").exists())
            self.assertFalse((qadir / "lessons_domains" / "investor_academy.json").exists())

            # Generic lesson applies to BOTH investor_academy and product_demo
            ia_lessons = [l["id"] for l in load_scoped_lessons("investor_academy", lessons_dir=qadir)]
            pd_lessons = [l["id"] for l in load_scoped_lessons("product_demo", lessons_dir=qadir)]
            self.assertIn("generic-audio_pop_click", ia_lessons)
            self.assertIn("generic-audio_pop_click", pd_lessons)

            # 2) Domain glitch routes ONLY to lessons_domains/investor_academy.json
            dom_report = {
                "job_id": "ep-102-test",
                "findings": [
                    {
                        "severity": "error",
                        "category": "brand_hygiene",
                        "detail": "StockMarketBench card leaked legacy TradeTalk codename",
                    },
                    {
                        "severity": "error",
                        "category": "finance_chart_density",
                        "detail": "Finance chart label exceeded 8 words on compounding slide",
                    },
                ],
                "failing_beat_ids": ["ep-102-test_003"],
            }
            out_dom = refine_from_report(dom_report, domain="investor_academy", run_id="run-d1", lessons_dir=qadir)
            self.assertIn("domain-investor_academy-brand_hygiene", out_dom["lesson_ids_updated"])
            self.assertIn("domain-investor_academy-finance_chart_density", out_dom["lesson_ids_updated"])
            self.assertTrue((qadir / "lessons_domains" / "investor_academy.json").exists())

            # Domain lessons apply to investor_academy ONLY — zero leak into product_demo
            ia_after = [l["id"] for l in load_scoped_lessons("investor_academy", lessons_dir=qadir)]
            pd_after = [l["id"] for l in load_scoped_lessons("product_demo", lessons_dir=qadir)]
            self.assertIn("domain-investor_academy-brand_hygiene", ia_after)
            self.assertIn("domain-investor_academy-finance_chart_density", ia_after)
            self.assertNotIn("domain-investor_academy-brand_hygiene", pd_after)
            self.assertNotIn("domain-investor_academy-finance_chart_density", pd_after)

    def test_detect_log_lesson_and_targeted_retry(self) -> None:
        payload = load_json(EXAMPLE)
        with tempfile.TemporaryDirectory() as tmp:
            qadir = Path(tmp) / "qa"

            def provider(manifest, attempt: int):
                b0, b1 = manifest.beats[0], manifest.beats[1]
                if attempt == 1:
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
                return [
                    JoinBoundarySample(
                        beat_id=b0.beat_id,
                        next_beat_id=b1.beat_id,
                        timestamp_sec=b0.estimated_sec,
                    )
                ]

            runner = SwarmRunner(
                jobs_dir=Path(tmp) / "jobs",
                runs_dir=Path(tmp) / "runs",
                lessons_dir=qadir,
                max_retries_per_beat=2,
                sample_provider=provider,
            )
            res = runner.run(payload, dry_run=True, run_id="run-scoped-1")

            self.assertEqual(res.status, "passed")
            self.assertEqual(res.domain, "investor_academy")
            self.assertEqual(res.attempts, 2)
            self.assertEqual(len(res.regenerated_beat_ids), 6)
            self.assertIn("generic-luma_color_jump", res.lessons_learned)
            self.assertIn("generic-audio_pop_click", res.lessons_learned)
            self.assertIn("domain-investor_academy-bgm_floor_detected", res.lessons_learned)

            events_text = (Path(tmp) / "runs" / "run-scoped-1" / "events.jsonl").read_text(encoding="utf-8")
            self.assertIn("scope_classified", events_text)
            self.assertIn("generic_engine", events_text)
            self.assertIn("domain_profile", events_text)

    def test_circuit_breaker_escalates_after_max_retries(self) -> None:
        payload = load_json(EXAMPLE)
        with tempfile.TemporaryDirectory() as tmp:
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
                runs_dir=Path(tmp) / "runs",
                lessons_dir=Path(tmp) / "qa",
                max_retries_per_beat=2,
                sample_provider=always_fail,
            )
            res = runner.run(payload, dry_run=True)
            self.assertEqual(res.status, "escalated")
            self.assertEqual(res.attempts, 3)
            self.assertEqual(len(res.escalated_beat_ids), 1)

    def test_manual_refine_updates_generic_store(self) -> None:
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
            out = refine_from_report(report.to_dict(), domain="investor_academy", lessons_dir=Path(tmp) / "qa")
            self.assertIn("generic-freeze_or_black_frame", out["lesson_ids_updated"])


    def test_stage1_normalization_and_generic_ffprobe_guards(self) -> None:
        cmd = stage1_normalize_cmd("raw.mp4", "norm.mp4")
        joined = " ".join(cmd)
        self.assertIn("fps=30,settb=1/30000", joined)
        self.assertIn("zscale=t=bt709:m=bt709:p=bt709:r=tv", joined)
        self.assertIn("-colorspace bt709", joined)

        payload = load_json(EXAMPLE)
        manifest = build_manifest(payload)
        with tempfile.TemporaryDirectory() as tmp:
            plan = build_assembly_plan(manifest, payload["constraints"], Path(tmp))
            self.assertEqual(plan["fullscreen_min_resolution"], "1280x720")
            self.assertIn("fps=30,settb=1/30000", plan["stage1_normalize_filter"])
            self.assertEqual(plan["color_spec"]["colorspace"], "bt709")

        # 640x360 fullscreen intro fails; 1280x720 passes; 360p PiP body passes
        bad_intro = check_fullscreen_clip_resolution("ep-101_001", 640, 360, "intro")
        self.assertEqual(len(bad_intro), 1)
        self.assertEqual(bad_intro[0].category, "resolution_upscale_jump")
        self.assertEqual(check_fullscreen_clip_resolution("ep-101_001", 1280, 720, "intro"), [])
        self.assertEqual(check_fullscreen_clip_resolution("ep-101_002", 640, 360, "body"), [])

        # Mixed Flow color tags fail; locked bt709 tags pass
        mixed_probe = {
            "streams": [
                {
                    "codec_type": "video",
                    "width": 1920,
                    "height": 1080,
                    "r_frame_rate": "30/1",
                    "avg_frame_rate": "30/1",
                    "pix_fmt": "yuv420p",
                    "color_space": "smpte170m",
                    "color_primaries": "bt709",
                    "color_transfer": "iec61966-2-1",
                },
                {"codec_type": "audio", "sample_rate": "48000", "channels": 2},
            ]
        }
        color_issues = check_color_tags(mixed_probe)
        self.assertEqual(len(color_issues), 2)
        self.assertTrue(all(f.category == "color_tag_mismatch" for f in color_issues))
        self.assertTrue(any(f.category == "color_tag_mismatch" for f in check_ffprobe_schema(mixed_probe)))

        bt709_probe = {
            "streams": [
                {
                    "codec_type": "video",
                    "width": 1920,
                    "height": 1080,
                    "r_frame_rate": "30/1",
                    "avg_frame_rate": "30/1",
                    "pix_fmt": "yuv420p",
                    "color_space": "bt709",
                    "color_primaries": "bt709",
                    "color_transfer": "bt709",
                },
                {"codec_type": "audio", "sample_rate": "48000", "channels": 2},
            ]
        }
        self.assertEqual(check_color_tags(bt709_probe), [])
        self.assertEqual(check_ffprobe_schema(bt709_probe), [])

if __name__ == "__main__":
    unittest.main()
