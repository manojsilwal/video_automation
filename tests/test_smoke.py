from __future__ import annotations

from pathlib import Path
import tempfile
import unittest

from engine.orchestrator import run_job
from engine.planner import build_manifest
from engine.validator import load_json, validate_request

EXAMPLE = Path(__file__).resolve().parent.parent / "examples" / "stock_teacher_lesson.json"


class SmokeTests(unittest.TestCase):
    def test_example_validates(self) -> None:
        payload = load_json(EXAMPLE)
        self.assertEqual(validate_request(payload), [])

    def test_planner_builds_anchored_zero_bgm_beats(self) -> None:
        payload = load_json(EXAMPLE)
        manifest = build_manifest(payload)
        self.assertFalse(manifest.background_music)
        self.assertGreaterEqual(len(manifest.beats), 3)
        self.assertEqual(manifest.beats[0].layout, "fullscreen")
        self.assertIsNone(manifest.beats[0].anchor_ref)
        self.assertEqual(manifest.beats[-1].layout, "fullscreen")
        for beat in manifest.beats[1:-1]:
            self.assertEqual(beat.layout, "pip")
            self.assertEqual(beat.anchor_ref, "IntroStudioAnchor")
            self.assertNotIn("TradeTalk", beat.text)

    def test_dry_run_orchestrator(self) -> None:
        payload = load_json(EXAMPLE)
        with tempfile.TemporaryDirectory() as tmp:
            result = run_job(payload, jobs_dir=tmp, dry_run=True)
            self.assertEqual(result["status"], "dry_run_ok")
            self.assertTrue(result["qa_passed"])
            self.assertTrue(Path(result["manifest_path"]).exists())
            self.assertTrue(Path(result["qa_report_path"]).exists())


if __name__ == "__main__":
    unittest.main()
