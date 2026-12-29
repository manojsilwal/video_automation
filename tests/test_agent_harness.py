from __future__ import annotations

from pathlib import Path
import subprocess
import tempfile
import unittest

from adapters.avatar.base import AvatarAdapter
from engine.harness import AgentHarness
from engine.models import AdapterResult, Beat
from engine.validator import load_json
from qa.refiner import load_scoped_lessons

REPO_ROOT = Path(__file__).resolve().parent.parent
EP101 = REPO_ROOT / "episodes" / "ep-101" / "video_request.json"


def _make_clip(out_path: Path, *, size: str = "1280x720", fps: str = "24", duration: str = "2") -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            "ffmpeg",
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            f"testsrc=size={size}:rate={fps}:duration={duration}",
            "-f",
            "lavfi",
            "-i",
            f"sine=frequency=440:duration={duration}",
            "-af",
            "volume=1.2,afade=t=in:st=0:d=0.1,afade=t=out:st=1.7:d=0.3",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-ar",
            "48000",
            "-ac",
            "2",
            str(out_path),
        ],
        check=True,
    )


class _QuotaThenPassAdapter(AvatarAdapter):
    name = "mock_quota"

    def __init__(self) -> None:
        self.calls: list[str] = []
        self.pause_once = True

    def generate_beat(self, beat: Beat, presenter, constraints, output_dir: Path, *, dry_run: bool = True) -> AdapterResult:
        self.calls.append(beat.beat_id)
        out = output_dir / f"{beat.beat_id}.mp4"
        if beat.beat_id.endswith("_002") and self.pause_once:
            self.pause_once = False
            raise RuntimeError(
                "Gemini Web generation failed.\n"
                "Stderr:\n"
                "[ERROR] Error: QUOTA_EXCEEDED: Videos will be available again on Dec 27 at 5:23 PM"
            )
        _make_clip(out, size="1280x720", fps="24", duration="2")
        return AdapterResult(beat_id=beat.beat_id, provider=self.name, video_path=str(out), duration_sec=2.0, cached=False)


class _LowResThenGoodAdapter(AvatarAdapter):
    name = "mock_retry"

    def __init__(self) -> None:
        self.attempt_by_beat: dict[str, int] = {}

    def generate_beat(self, beat: Beat, presenter, constraints, output_dir: Path, *, dry_run: bool = True) -> AdapterResult:
        n = self.attempt_by_beat.get(beat.beat_id, 0) + 1
        self.attempt_by_beat[beat.beat_id] = n
        out = output_dir / f"{beat.beat_id}.mp4"
        size = "640x360" if n == 1 else "1280x720"
        _make_clip(out, size=size, fps="24", duration="2")
        return AdapterResult(beat_id=beat.beat_id, provider=self.name, video_path=str(out), duration_sec=2.0, cached=False)


class AgentHarnessTests(unittest.TestCase):
    def test_dry_run_ep101_writes_checkpoint(self) -> None:
        payload = load_json(EP101)
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            harness = AgentHarness(
                jobs_dir=t / "jobs",
                runs_dir=t / "runs",
                lessons_dir=REPO_ROOT / "qa",
                backoff_sec=0.0,
                run_whisper=False,
            )
            res = harness.run(payload, dry_run=True, beats_filter=["ep-101_001", "ep-101_002"])
            self.assertEqual(res.status, "passed")
            self.assertEqual(res.passed_beat_ids, ["ep-101_001", "ep-101_002"])
            self.assertTrue(Path(res.state_path).exists())

    def test_quota_pause_and_resume_assembles_final_bt709_mp4(self) -> None:
        payload = load_json(EP101)
        payload["constraints"]["background_music"] = False
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            adapter = _QuotaThenPassAdapter()
            harness = AgentHarness(
                jobs_dir=t / "jobs",
                runs_dir=t / "runs",
                lessons_dir=t / "qa",
                backoff_sec=0.0,
                run_whisper=False,
                adapter_override=adapter,
            )
            # Pass 1: beat 1 succeeds, beat 2 pauses on quota
            res1 = harness.run(payload, dry_run=False, beats_filter=["ep-101_001", "ep-101_002"], resume=True)
            self.assertEqual(res1.status, "quota_paused")
            self.assertEqual(
                res1.quota_resume_hint,
                "QUOTA_EXCEEDED: Videos will be available again on Dec 27 at 5:23 PM",
            )
            self.assertEqual(res1.passed_beat_ids, ["ep-101_001"])

            # Pass 2: resume skips beat 1, generates beat 2, assembles 1080p@30fps CFR BT.709 final + captions, passes final QA
            res2 = harness.run(payload, dry_run=False, beats_filter=["ep-101_001", "ep-101_002"], resume=True)
            self.assertEqual(res2.status, "passed", f"unexpected status: {res2.to_dict()}")
            self.assertEqual(res2.skipped_cached_beat_ids, ["ep-101_001"])
            self.assertEqual(res2.generated_beat_ids, ["ep-101_002"])
            self.assertIsNotNone(res2.final_video_path)
            self.assertTrue(Path(res2.final_video_path or "").exists())
            self.assertEqual(len(res2.captions), 2)
            for cap in res2.captions:
                self.assertTrue(Path(cap).exists())
            self.assertIsNotNone(res2.final_qa_report_path)
            self.assertTrue(Path(res2.final_qa_report_path or "").exists())
            probe = subprocess.run(
                [
                    "ffprobe",
                    "-v",
                    "error",
                    "-select_streams",
                    "v:0",
                    "-show_entries",
                    "stream=r_frame_rate,avg_frame_rate",
                    "-of",
                    "csv=p=0",
                    str(res2.final_video_path),
                ],
                text=True,
                capture_output=True,
                check=True,
            )
            self.assertEqual(probe.stdout.strip(), "30/1,30/1")

    def test_closed_loop_clip_qa_fail_refines_and_retries(self) -> None:
        payload = load_json(EP101)
        payload["constraints"]["background_music"] = False
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            adapter = _LowResThenGoodAdapter()
            qadir = t / "qa"
            harness = AgentHarness(
                jobs_dir=t / "jobs",
                runs_dir=t / "runs",
                lessons_dir=qadir,
                backoff_sec=0.0,
                run_whisper=False,
                adapter_override=adapter,
            )
            res = harness.run(payload, dry_run=False, beats_filter=["ep-101_001"], resume=False)
            self.assertEqual(res.status, "passed", f"unexpected status: {res.to_dict()}")
            self.assertEqual(adapter.attempt_by_beat["ep-101_001"], 2)
            self.assertIn("generic-resolution_upscale_jump", res.lessons_learned)
            # Rejected attempt 1 clip was archived
            self.assertTrue((t / "jobs" / "ep-101" / "rejected" / "ep-101_001_attempt1.mp4").exists())
            # Generic lesson persisted cleanly
            gen_ids = {l["id"] for l in load_scoped_lessons("product_demo", lessons_dir=qadir)}
            self.assertIn("generic-resolution_upscale_jump", gen_ids)

    def test_script_edit_invalidates_stale_beat_cache(self) -> None:
        import copy

        payload1 = load_json(EP101)
        payload1["constraints"]["background_music"] = False
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)

            class _AlwaysGoodAdapter(AvatarAdapter):
                name = "mock_good"

                def generate_beat(self, beat: Beat, presenter, constraints, output_dir: Path, *, dry_run: bool = True) -> AdapterResult:
                    out = output_dir / f"{beat.beat_id}.mp4"
                    _make_clip(out, size="1280x720", fps="24", duration="2")
                    return AdapterResult(beat_id=beat.beat_id, provider=self.name, video_path=str(out), duration_sec=2.0, cached=False)

            harness = AgentHarness(
                jobs_dir=t / "jobs",
                runs_dir=t / "runs",
                lessons_dir=REPO_ROOT / "qa",
                backoff_sec=0.0,
                run_whisper=False,
                adapter_override=_AlwaysGoodAdapter(),
            )
            res1 = harness.run(payload1, dry_run=False, beats_filter=["ep-101_001", "ep-101_002"], resume=True)
            self.assertEqual(res1.status, "passed")
            self.assertEqual(res1.generated_beat_ids, ["ep-101_001", "ep-101_002"])

            payload2 = copy.deepcopy(payload1)
            payload2["content"]["source_markdown"] = payload2["content"]["source_markdown"].replace(
                "crystal clear.", "super easy to remember."
            )
            res2 = harness.run(payload2, dry_run=False, beats_filter=["ep-101_001", "ep-101_002"], resume=True)
            self.assertEqual(res2.status, "passed")
            self.assertEqual(res2.skipped_cached_beat_ids, ["ep-101_001"])
            self.assertEqual(res2.generated_beat_ids, ["ep-101_002"])
            stale_files = list((t / "jobs" / "ep-101" / "rejected").glob("ep-101_002_stale_*.mp4"))
            self.assertEqual(len(stale_files), 1)

    def test_slide_specs_and_silence_trim_window(self) -> None:
        from assembly.motion_scenes import build_motion_specs
        from assembly.slides import build_slide_specs
        from assembly.stitcher import compute_speech_trim_window
        from engine.planner import build_manifest

        payload = load_json(EP101)
        manifest = build_manifest(payload)
        spec = build_slide_specs(manifest, payload)
        slide_ids = [s["beat_id"] for s in spec["slides"]]
        self.assertEqual(len(slide_ids), len(manifest.beats))
        self.assertEqual(spec["slides"][0]["card"]["scene"], "academy_welcome")
        self.assertEqual(spec["slides"][-1]["card"]["scene"], "stockmarketbench_demo")

        durations = {b.beat_id: 8.5 for b in manifest.beats}
        mspec = build_motion_specs(manifest, payload, durations)
        self.assertEqual(len(mspec["beats"]), len(manifest.beats))
        self.assertEqual(mspec["beats"][0]["card"]["scene"], "academy_welcome")
        self.assertEqual(mspec["beats"][-1]["card"]["scene"], "stockmarketbench_demo")

        ep000 = load_json(REPO_ROOT / "episodes" / "ep-000" / "video_request.json")
        m0 = build_manifest(ep000)
        self.assertTrue(all(b.layout == "fullscreen" for b in m0.beats))
        self.assertEqual(build_motion_specs(m0, ep000, {})["beats"], [])

        with tempfile.TemporaryDirectory() as tmp:
            short_clip = Path(tmp) / "short.mp4"
            _make_clip(short_clip, size="1280x720", fps="24", duration="2")
            self.assertIsNone(compute_speech_trim_window(short_clip))

            padded_clip = Path(tmp) / "padded.mp4"
            subprocess.run(
                [
                    "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                    "-f", "lavfi", "-i", "testsrc=size=1280x720:rate=24:duration=6",
                    "-f", "lavfi", "-i", "sine=frequency=440:duration=3",
                    "-af", "adelay=1000|1000,apad=whole_dur=6",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", "-ar", "48000", "-ac", "2",
                    str(padded_clip),
                ],
                check=True,
            )
            win = compute_speech_trim_window(padded_clip, role="body")
            self.assertIsNotNone(win)
            start, end = win or (0.0, 0.0)
            self.assertGreater(start, 0.5)
            self.assertLess(end, 5.2)
            # Frame-snapped to exact 1/30 s boundaries
            self.assertAlmostEqual(start * 30.0, round(start * 30.0), places=3)
            self.assertAlmostEqual(end * 30.0, round(end * 30.0), places=3)

    def test_discover_gemini_profile_pool_ordering(self) -> None:
        from adapters.avatar.gemini_web import discover_gemini_profile_pool

        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            for name in ("aistudio-web", "gemini-web-10", "gemini-web-2", "gemini-web"):
                (base / name).mkdir()
            pool = discover_gemini_profile_pool(None, allow_failover=True, base_dir=base)
            # Only gemini-web* dirs in natural order, never aistudio-web
            names = [Path(p).name for p in pool if Path(p).parent == base]
            self.assertEqual(names, ["gemini-web", "gemini-web-2", "gemini-web-10"])

            preferred_pool = discover_gemini_profile_pool(
                [str(base / "gemini-web-2")],
                allow_failover=True,
                base_dir=base,
            )
            self.assertEqual(
                [Path(p).name for p in preferred_pool],
                ["gemini-web-2", "gemini-web", "gemini-web-10"],
            )

            pinned = discover_gemini_profile_pool(
                [str(base / "gemini-web-2")],
                allow_failover=False,
                base_dir=base,
            )
            self.assertEqual([Path(p).name for p in pinned], ["gemini-web-2"])

    def test_quota_failover_switches_profile_and_continues(self) -> None:
        import os

        ep000 = load_json(REPO_ROOT / "episodes" / "ep-000" / "video_request.json")
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            p1 = str(t / "gemini-web-2")
            p2 = str(t / "gemini-web")
            seen_calls: list[tuple[str, str | None]] = []

            class _FailFirstProfileAdapter(AvatarAdapter):
                name = "mock_failover"

                def generate_beat(self, beat: Beat, presenter, constraints, output_dir: Path, *, dry_run: bool = True) -> AdapterResult:
                    prof = os.environ.get("VIDEO_AUTO_GEMINI_PROFILE_DIR")
                    seen_calls.append((beat.beat_id, prof))
                    if beat.beat_id.endswith("_002") and prof == p1:
                        raise RuntimeError(
                            "Gemini Web generation failed.\nStderr:\n"
                            "[ERROR] Error: QUOTA_EXCEEDED: Videos will be available again later"
                        )
                    out = output_dir / f"{beat.beat_id}.mp4"
                    _make_clip(out, size="1280x720", fps="24", duration="2")
                    return AdapterResult(beat_id=beat.beat_id, provider=self.name, video_path=str(out), duration_sec=2.0, cached=False)

            harness = AgentHarness(
                jobs_dir=t / "jobs",
                runs_dir=t / "runs",
                lessons_dir=REPO_ROOT / "qa",
                backoff_sec=0.0,
                run_whisper=False,
                profile_dirs=[p1, p2],
                adapter_override=_FailFirstProfileAdapter(),
            )
            res = harness.run(ep000, dry_run=False, beats_filter=["ep-000_001", "ep-000_002"], resume=True)
            self.assertEqual(res.status, "passed", f"unexpected status: {res.to_dict()}")
            self.assertEqual(res.passed_beat_ids, ["ep-000_001", "ep-000_002"])
            self.assertEqual(len(res.profile_switches), 1)
            self.assertEqual(res.profile_switches[0]["from_profile"], p1)
            self.assertEqual(res.profile_switches[0]["to_profile"], p2)
            self.assertEqual(res.active_profile_dir, p2)
            self.assertEqual(
                seen_calls,
                [("ep-000_001", p1), ("ep-000_002", p1), ("ep-000_002", p2)],
            )

    def test_quota_pauses_when_all_profiles_exhausted(self) -> None:
        import os

        ep000 = load_json(REPO_ROOT / "episodes" / "ep-000" / "video_request.json")
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            p1 = str(t / "gemini-web-2")
            p2 = str(t / "gemini-web")
            tried_profiles: list[str | None] = []

            class _AlwaysQuotaAdapter(AvatarAdapter):
                name = "mock_all_quota"

                def generate_beat(self, beat: Beat, presenter, constraints, output_dir: Path, *, dry_run: bool = True) -> AdapterResult:
                    tried_profiles.append(os.environ.get("VIDEO_AUTO_GEMINI_PROFILE_DIR"))
                    raise RuntimeError(
                        "Gemini Web generation failed.\nStderr:\n"
                        "[ERROR] Error: Gemini Web video option 'Create video' is disabled on this account/session."
                    )

            harness = AgentHarness(
                jobs_dir=t / "jobs",
                runs_dir=t / "runs",
                lessons_dir=REPO_ROOT / "qa",
                backoff_sec=0.0,
                run_whisper=False,
                profile_dirs=[p1, p2],
                adapter_override=_AlwaysQuotaAdapter(),
            )
            res = harness.run(ep000, dry_run=False, beats_filter=["ep-000_001"], resume=False)
            self.assertEqual(res.status, "quota_paused")
            self.assertEqual(tried_profiles, [p1, p2])
            self.assertEqual(len(res.profile_switches), 1)
            self.assertIn("All 2 Gemini Web profiles exhausted quota", res.quota_resume_hint or "")


if __name__ == "__main__":
    unittest.main()
