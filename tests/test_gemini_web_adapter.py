from __future__ import annotations

from pathlib import Path
import tempfile
import unittest

from adapters.avatar import GeminiWebAdapter, get_adapter
from engine.planner import build_manifest
from engine.swarm import SwarmRunner
from engine.validator import load_json, validate_request

REPO_ROOT = Path(__file__).resolve().parent.parent
EXAMPLE = REPO_ROOT / "examples" / "stock_teacher_lesson.json"
EP000 = REPO_ROOT / "episodes" / "ep-000" / "video_request.json"
EP101 = REPO_ROOT / "episodes" / "ep-101" / "video_request.json"
EP102 = REPO_ROOT / "episodes" / "ep-102" / "video_request.json"
EP103 = REPO_ROOT / "episodes" / "ep-103" / "video_request.json"
EP104 = REPO_ROOT / "episodes" / "ep-104" / "video_request.json"
EP105 = REPO_ROOT / "episodes" / "ep-105" / "video_request.json"
EP106 = REPO_ROOT / "episodes" / "ep-106" / "video_request.json"
EP107 = REPO_ROOT / "episodes" / "ep-107" / "video_request.json"
EP108 = REPO_ROOT / "episodes" / "ep-108" / "video_request.json"
EP109 = REPO_ROOT / "episodes" / "ep-109" / "video_request.json"


class GeminiWebAdapterTests(unittest.TestCase):
    def test_requests_validate_with_gemini_web(self) -> None:
        for req_path in (EXAMPLE, EP000, EP101, EP102, EP103, EP104, EP105, EP106, EP107, EP108, EP109):
            payload = load_json(req_path)
            self.assertEqual(payload["presenter"]["adapter"], "gemini_web")
            self.assertEqual(validate_request(payload), [], f"validation failed for {req_path}")
        self.assertEqual(load_json(EP000)["taste"]["layout"], "fullscreen_only")
        for lesson_ep in (EP101, EP102, EP103, EP104, EP105, EP106, EP107, EP108, EP109):
            self.assertEqual(load_json(lesson_ep)["taste"]["layout"], "pip_only")

    def test_adapter_registry_returns_gemini_web(self) -> None:
        adapter = get_adapter("gemini_web")
        self.assertIsInstance(adapter, GeminiWebAdapter)
        self.assertEqual(adapter.name, "gemini_web")

    def test_build_prompt_intro_and_anchored_pip(self) -> None:
        payload = load_json(EP101)
        manifest = build_manifest(payload)
        adapter = GeminiWebAdapter()

        intro_prompt = adapter.build_prompt(
            manifest.beats[0],
            payload["presenter"],
            payload["constraints"],
        )
        self.assertIn("microphone", intro_prompt.lower())
        self.assertIn("slow", intro_prompt.lower())
        self.assertIn("unhurried", intro_prompt.lower())
        self.assertIn("Generate a ", intro_prompt)
        self.assertIn("16:9 video", intro_prompt)
        self.assertIn("attached image", intro_prompt)
        self.assertIn("zero background music, zero sound effects", intro_prompt)
        self.assertIn(manifest.beats[0].text.replace('"', ""), intro_prompt)

        body_prompt = adapter.build_prompt(
            manifest.beats[1],
            payload["presenter"],
            payload["constraints"],
        )
        self.assertIn("microphone", body_prompt.lower())
        self.assertIn("attached image", body_prompt)
        self.assertIn("hands resting calmly below frame", body_prompt.lower())
        self.assertIn("zero background music, zero sound effects", body_prompt)
        self.assertIn(manifest.beats[1].text.replace('"', ""), body_prompt)

    def test_build_prompt_stays_concise_after_lessons_applied(self) -> None:
        from qa.refiner import apply_lessons_to_payload, load_scoped_lessons

        payload = load_json(EP101)
        tuned = apply_lessons_to_payload(payload, load_scoped_lessons("investor_academy"))
        manifest = build_manifest(tuned)
        adapter = GeminiWebAdapter()
        prompt = adapter.build_prompt(manifest.beats[1], tuned["presenter"], tuned["constraints"])
        self.assertLessEqual(len(prompt), 820, f"prompt bloated ({len(prompt)} chars): {prompt}")
        self.assertNotIn("IntroStudioAnchor", prompt)
        self.assertNotIn("720p", prompt)
        self.assertNotIn("teach 1 to 2", prompt)
        self.assertNotIn("refer exclusively", prompt)
        self.assertEqual(prompt.count("zero background music, zero sound effects"), 1)

    def test_build_worker_command_options(self) -> None:
        payload = load_json(EP101)
        manifest = build_manifest(payload)
        beat = manifest.beats[0]
        adapter = GeminiWebAdapter()
        out_path = Path("/tmp/ep-101_001.mp4")
        anchor_path = Path("/tmp/intro_anchor.png")

        cmd_profile = adapter.build_worker_command(
            beat,
            "prompt text",
            out_path,
            anchor_path,
            profile_dir="/tmp/gemini-profile",
            headless=True,
            timeout_sec=180,
        )
        self.assertIn("generate", cmd_profile)
        self.assertIn("--out", cmd_profile)
        self.assertIn(str(out_path), cmd_profile)
        self.assertIn("--prompt", cmd_profile)
        self.assertIn("--duration", cmd_profile)
        self.assertIn("--model", cmd_profile)
        self.assertIn("Helium", cmd_profile)
        self.assertIn("--ref-image", cmd_profile)
        self.assertIn(str(anchor_path), cmd_profile)
        self.assertIn("--profile-dir", cmd_profile)
        self.assertIn("/tmp/gemini-profile", cmd_profile)
        self.assertIn("--headless", cmd_profile)
        self.assertNotIn("--cdp-port", cmd_profile)

        cmd_cdp = adapter.build_worker_command(
            beat,
            "prompt text",
            out_path,
            None,
            cdp_port=9223,
            headless=False,
        )
        self.assertIn("--cdp-port", cmd_cdp)
        self.assertIn("9223", cmd_cdp)
        self.assertNotIn("--profile-dir", cmd_cdp)
        self.assertNotIn("--ref-image", cmd_cdp)
        self.assertNotIn("--headless", cmd_cdp)

    def test_resolve_anchor_image_uses_avatars_manoj(self) -> None:
        payload = load_json(EP101)
        adapter = GeminiWebAdapter()
        resolved = adapter.resolve_anchor_image(payload["presenter"], Path("jobs/ep-101/clips"))
        self.assertIsNotNone(resolved)
        self.assertEqual(resolved, (REPO_ROOT / "avatars" / "manoj" / "studio_mic_anchor.png").resolve())

    def test_dry_run_and_cache_detection(self) -> None:
        payload = load_json(EP101)
        manifest = build_manifest(payload)
        adapter = GeminiWebAdapter()

        with tempfile.TemporaryDirectory() as tmp:
            clips_dir = Path(tmp) / "clips"
            b0 = manifest.beats[0]
            b1 = manifest.beats[1]

            res = adapter.generate_beat(b0, payload["presenter"], payload["constraints"], clips_dir, dry_run=True)
            self.assertEqual(res.provider, "gemini_web")
            self.assertFalse(res.cached)
            self.assertTrue(res.video_path.endswith(f"{b0.beat_id}.mp4"))
            self.assertIn("gemini.google.com/app", res.notes)

            canonical = clips_dir / f"{b0.beat_id}.mp4"
            canonical.write_bytes(b"fake-mp4")
            res_hit_canonical = adapter.generate_beat(
                b0, payload["presenter"], payload["constraints"], clips_dir, dry_run=True
            )
            self.assertTrue(res_hit_canonical.cached)
            self.assertEqual(res_hit_canonical.video_path, str(canonical))

            hashed = clips_dir / f"{b1.beat_id}_{b1.content_hash[:8]}.mp4"
            hashed.write_bytes(b"fake-hashed-mp4")
            res_hit_hashed = adapter.generate_beat(
                b1, payload["presenter"], payload["constraints"], clips_dir, dry_run=True
            )
            self.assertTrue(res_hit_hashed.cached)
            self.assertEqual(res_hit_hashed.video_path, str(hashed))

    def test_swarm_runner_dry_run_ep101(self) -> None:
        for req_path in (EP101, EP102, EP103):
            payload = load_json(req_path)
            with tempfile.TemporaryDirectory() as tmp:
                runner = SwarmRunner(
                    jobs_dir=Path(tmp) / "jobs",
                    runs_dir=Path(tmp) / "runs",
                    lessons_dir=REPO_ROOT / "qa",
                )
                res = runner.run(payload, dry_run=True, run_id=f"test-gemini-{payload['job_id']}")
                self.assertEqual(res.status, "passed")
                self.assertEqual(res.domain, "investor_academy")
                manifest = build_manifest(payload)
                self.assertGreaterEqual(len(manifest.beats), 6, f"{req_path} too few beats")
                self.assertLessEqual(len(manifest.beats), 12, f"{req_path} too many beats")
                self.assertGreaterEqual(manifest.estimated_total_sec, 60.0, f"{req_path} too short")
                self.assertLessEqual(manifest.estimated_total_sec, 120.0, f"{req_path} too long")
                self.assertEqual(len(res.regenerated_beat_ids), len(manifest.beats))
                for beat in manifest.beats:
                    self.assertLessEqual(beat.word_count, 20, f"{beat.beat_id} too long: {beat.word_count}")
                    self.assertLessEqual(beat.estimated_sec, 10.0, f"{beat.beat_id} exceeds 10s: {beat.estimated_sec}")


if __name__ == "__main__":
    unittest.main()
