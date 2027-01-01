from __future__ import annotations

import json
from pathlib import Path
import unittest

from adapters.avatar.gemini_web import GeminiWebAdapter
from assembly.shorts_vertical import SHORT_RECUT_CONFIGS, SHORT_V2_CONFIGS, chunk_beat_narration
from engine.validator import load_json, validate_request
from qa.refiner import load_scoped_lessons
from qa.watcher import check_ffprobe_schema

REPO_ROOT = Path(__file__).resolve().parents[1]


class TestShortsVertical(unittest.TestCase):
    def test_chunk_beat_narration_timing_and_word_bounds(self) -> None:
        text = "Shop A keeps fifty thousand dollars in savings and owes just ten thousand."
        chunks = chunk_beat_narration(text, 8.0, max_words=6)
        self.assertGreaterEqual(len(chunks), 2)
        self.assertAlmostEqual(sum(c["duration_sec"] for c in chunks), 8.0, places=2)
        self.assertEqual(" ".join(c["text"] for c in chunks), text)
        for ch in chunks:
            self.assertGreaterEqual(ch["duration_sec"], 0.9)
            self.assertLessEqual(len(ch["text"].split()), 8)

    def test_all_nine_recut_configs_clean_hooks_and_titles(self) -> None:
        expected_eps = {f"ep-10{i}" for i in range(1, 10)}
        self.assertEqual(set(SHORT_RECUT_CONFIGS.keys()), expected_eps)

        for ep_id, cfg in SHORT_RECUT_CONFIGS.items():
            title = cfg["youtube_short_title"]
            self.assertNotIn("StockMarketBench Investor Academy", title, ep_id)
            self.assertNotIn("finale", title.lower(), ep_id)
            self.assertNotIn("graduation", title.lower(), ep_id)
            self.assertNotIn("mr. market", title.lower(), ep_id)
            self.assertTrue(cfg["hook_headline"].strip(), ep_id)
            self.assertTrue(cfg["cta_headline"].strip(), ep_id)
            self.assertTrue(cfg["related_youtube_video_id"].strip(), ep_id)
            self.assertIn(cfg["related_youtube_video_id"], cfg["related_youtube_url"], ep_id)
            self.assertTrue(cfg["horizontal_new_title"].strip(), ep_id)
            self.assertTrue(cfg["cta_subline"].strip(), ep_id)

            manifest_path = REPO_ROOT / "jobs" / ep_id / "beat_manifest.json"
            if manifest_path.exists():
                beats = json.loads(manifest_path.read_text(encoding="utf-8"))["beats"]
                selected_texts = [beats[i - 1]["text"].lower() for i in cfg["beat_indices"]]
                self.assertFalse(selected_texts[0].startswith("welcome "), f"{ep_id} kept greeting intro")
                joined = " ".join(selected_texts)
                self.assertNotIn("thanks for watching", joined, f"{ep_id} kept dead-end outro")
                self.assertNotIn("tradetalk", joined, f"{ep_id} leaked legacy brand")

    def test_all_nine_real_ticker_templates_validate_and_follow_shorts_rules(self) -> None:
        template_paths = sorted((REPO_ROOT / "episodes" / "shorts").glob("short-10*/video_request.json"))
        self.assertEqual(len(template_paths), 9)
        for p in template_paths:
            payload = load_json(p)
            errs = validate_request(payload)
            self.assertEqual(errs, [], f"{p} validation errors: {errs}")
            self.assertEqual(payload["domain"], "investor_academy_shorts")
            self.assertEqual(payload["outputs"]["video"], "1080x1920@30cfr_h264")
            self.assertFalse(payload["constraints"]["background_music"])
            self.assertLessEqual(payload["duration"]["max_sec"], 60)
            md_low = payload["content"]["source_markdown"].lower()
            self.assertNotIn("welcome back", md_low, str(p))
            self.assertNotIn("thanks for watching", md_low, str(p))
            self.assertNotIn("remember our", md_low, str(p))
            anchor = GeminiWebAdapter().resolve_anchor_image(
                payload["presenter"], Path("jobs") / payload["job_id"] / "clips"
            )
            self.assertIsNotNone(anchor, str(p))
            self.assertEqual(anchor.name, "studio_mic_anchor.png", str(p))
            scene_hints = payload["content"]["scene_hints"]
            self.assertGreaterEqual(len(scene_hints), 5, str(p))
            for hint in scene_hints:
                card = hint.get("card")
                self.assertIsInstance(card, dict, f"{p} ch{hint.get('chapter')} missing card dict")
                self.assertTrue(str(card.get("scene") or "").strip(), f"{p} ch{hint.get('chapter')} missing card.scene")

    def test_scoped_shorts_lessons_load_separately(self) -> None:
        shorts_lessons = load_scoped_lessons("investor_academy_shorts")
        shorts_ids = {l["id"] for l in shorts_lessons}
        self.assertIn("domain-ias-zero-greeting-frame0-hook", shorts_ids)
        self.assertIn("domain-ias-vertical-9x16-safe-zone", shorts_ids)

        longform_lessons = load_scoped_lessons("investor_academy")
        longform_ids = {l["id"] for l in longform_lessons}
        self.assertNotIn("domain-ias-zero-greeting-frame0-hook", longform_ids)

    def test_ffprobe_schema_accepts_1080x1920_vertical_spec(self) -> None:
        probe = {
            "streams": [
                {
                    "codec_type": "video",
                    "width": 1080,
                    "height": 1920,
                    "r_frame_rate": "30/1",
                    "avg_frame_rate": "30/1",
                    "pix_fmt": "yuv420p",
                    "color_space": "bt709",
                },
                {
                    "codec_type": "audio",
                    "sample_rate": "48000",
                    "channels": 2,
                },
            ]
        }
        findings = check_ffprobe_schema(probe, expected_width=1080, expected_height=1920)
        errors = [f for f in findings if f.severity == "error"]
        self.assertEqual(errors, [])

    def test_all_nine_short_v2_configs_and_related_video_lesson(self) -> None:
        expected = {f"short-10{i}" for i in range(1, 10)}
        self.assertEqual(set(SHORT_V2_CONFIGS.keys()), expected)
        for jid, cfg in SHORT_V2_CONFIGS.items():
            self.assertTrue(cfg["related_youtube_video_id"], jid)
            self.assertIn(cfg["related_youtube_video_id"], cfg["related_youtube_url"], jid)
            self.assertEqual(len(cfg["beat_stats"]), 5, jid)
        shorts_ids = {l["id"] for l in load_scoped_lessons("investor_academy_shorts")}
        self.assertIn("domain-ias-related-video-funnel", shorts_ids)


if __name__ == "__main__":
    unittest.main()
