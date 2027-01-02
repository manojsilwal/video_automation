from __future__ import annotations

import json
from pathlib import Path
import subprocess
import tempfile
import unittest

from qa.refiner import apply_lessons_to_payload, load_scoped_lessons, refine_from_report
from qa.video_inspector import (
    _analyze_pcm_metrics,
    _norm_tokens,
    append_findings_to_report,
    check_script_fidelity,
    inspect_video,
    parse_finding_spec,
)


def _make_video(
    out_path: Path,
    *,
    size: str = "1280x720",
    fps: str = "24",
    color: str = "0x336699",
    duration: str = "2",
    audio_expr: str = "sine=frequency=440:duration=2",
    volume: str = "0.1",
) -> None:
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
            f"testsrc=size={size}:rate={fps}:duration={duration}" if color == "testsrc" else f"color=c={color}:s={size}:r={fps}:d={duration}",
            "-f",
            "lavfi",
            "-i",
            f"{audio_expr}",
            "-af",
            f"volume={volume},afade=t=in:st=0:d=0.1,afade=t=out:st=1.7:d=0.3",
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


class VideoQAInspectorTests(unittest.TestCase):
    def test_clip_vs_final_mode_resolution_and_black_detection(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            # 1) Clean 720p moving testsrc clip passes clip mode, fails final mode (not 1080p/30fps/bt709)
            clip_720 = t / "clip_720.mp4"
            _make_video(clip_720, size="1280x720", fps="24", color="testsrc", volume="1.2")
            r_clip = inspect_video(clip_720, mode="clip", job_id="j1", beat_id="b1", role="intro", zero_bgm=False, run_whisper=False)
            self.assertTrue(r_clip["passed"], f"unexpected clip findings: {r_clip['findings']}")
            self.assertTrue(r_clip["visual_review_checklist_pending"])

            r_final = inspect_video(clip_720, mode="final", job_id="j1", zero_bgm=False, run_whisper=False)
            self.assertFalse(r_final["passed"])
            cats_final = {f["category"] for f in r_final["findings"] if f["severity"] == "error"}
            self.assertIn("av_sync_or_cfr_mismatch", cats_final)

            # 2) Low-res 640x360 fullscreen intro flags resolution_upscale_jump
            clip_360 = t / "clip_360.mp4"
            _make_video(clip_360, size="640x360", fps="24", color="testsrc", volume="1.2")
            r_360 = inspect_video(clip_360, mode="clip", beat_id="b1", role="intro", zero_bgm=False, run_whisper=False)
            self.assertFalse(r_360["passed"])
            self.assertIn("resolution_upscale_jump", {f["category"] for f in r_360["findings"]})

            # 3) Pure black video flags freeze_or_black_frame
            black_clip = t / "black.mp4"
            _make_video(black_clip, size="1280x720", fps="24", color="black", volume="1.2")
            r_black = inspect_video(black_clip, mode="clip", beat_id="b_blk", role="intro", zero_bgm=False, run_whisper=False)
            self.assertFalse(r_black["passed"])
            self.assertIn("freeze_or_black_frame", {f["category"] for f in r_black["findings"]})

    def test_audio_clipping_and_bgm_floor(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            # Loud tone with zero_bgm=True should flag bgm_floor_detected (active_ratio < 0.90 via silence pad)
            loud_bgm = t / "loud_bgm.mp4"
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
                    "testsrc=size=1280x720:rate=24:duration=3",
                    "-f",
                    "lavfi",
                    "-i",
                    "sine=frequency=220:duration=3",
                    "-af",
                    "volume=10.0",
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
                    str(loud_bgm),
                ],
                check=True,
            )
            r = inspect_video(loud_bgm, mode="clip", beat_id="b_aud", zero_bgm=True, run_whisper=False)
            cats = {f["category"] for f in r["findings"] if f["severity"] == "error"}
            self.assertIn("audio_clipping", cats)

    def test_script_fidelity_wpm_hallucination_and_brand_leak(self) -> None:
        expected = "Welcome to StockMarketBench Investor Academy. Today we master price versus intrinsic value."
        # Clean compound split ("Stock Market Bench") passes
        clean_metrics, clean_findings = check_script_fidelity(
            "Welcome to Stock Market Bench Investor Academy. Today we master price versus intrinsic value.",
            expected,
            beat_id="ep-101_001",
            forbidden_terms=["TradeTalk"],
            active_speech_sec=6.0,
            duration_sec=8.0,
            max_wpm=165.0,
        )
        self.assertEqual(clean_metrics["coverage_ratio"], 1.0)
        self.assertEqual(clean_metrics["transcript_words"], clean_metrics["expected_words"])
        self.assertEqual([f for f in clean_findings if f.severity == "error"], [])

        # Dropped words + trailing hallucination + brand leak + too fast
        bad_metrics, bad_findings = check_script_fidelity(
            "Welcome to TradeTalk Academy blah extra hallucinated words here",
            expected,
            beat_id="ep-101_002",
            forbidden_terms=["TradeTalk"],
            active_speech_sec=2.0,
            duration_sec=4.0,
            max_wpm=165.0,
        )
        bad_cats = {f.category for f in bad_findings if f.severity == "error"}
        self.assertLess(bad_metrics["coverage_ratio"], 0.85)
        self.assertIn("brand_hygiene", bad_cats)
        self.assertIn("speech_rate_too_fast", bad_cats)
        self.assertIn("script_drop_or_hallucination", bad_cats)

    def test_number_word_normalization_and_stutter_detection(self) -> None:
        num_metrics, num_findings = check_script_fidelity(
            "In the next 90 seconds, $40,000 equals 40 times 1,000.",
            "In the next ninety seconds, forty thousand dollars equals forty times one thousand.",
            beat_id="ep-101_002",
            spoken_span_sec=6.5,
            duration_sec=10.0,
            max_wpm=168.0,
        )
        self.assertEqual(num_metrics["coverage_ratio"], 1.0)
        self.assertEqual([f for f in num_findings if f.severity == "error"], [])

        stutter_metrics, stutter_findings = check_script_fidelity(
            "Think of stock price as the price tag you see flashing on your phone right now, right now.",
            "Think of stock price as the price tag you see flashing on your phone right now.",
            beat_id="ep-101_003",
            spoken_span_sec=7.0,
            duration_sec=10.0,
            max_wpm=165.0,
        )
        self.assertIn("right now", stutter_metrics["repeated_phrases"])
        self.assertIn(
            "script_drop_or_hallucination",
            {f.category for f in stutter_findings if f.severity == "error"},
        )

    def test_closed_loop_feedback_routes_and_patches_payload(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            report_path = t / "qa_report.json"
            report_path.write_text(
                json.dumps(
                    {
                        "schema": "video_qa_report.v1",
                        "job_id": "ep-101",
                        "passed": True,
                        "findings": [],
                        "failing_beat_ids": [],
                        "visual_review_checklist_pending": True,
                    }
                ),
                encoding="utf-8",
            )
            f1 = parse_finding_spec("00:04.2|error|speech_rate_too_fast|ep-101_001|Delivery rushed")
            f2 = parse_finding_spec("2.5|error|framing_or_mic_obstruction|ep-101_001|Mic slightly high")
            f3 = parse_finding_spec("00:06|error|brand_hygiene|ep-101_002|Leaked TradeTalk codename")
            self.assertAlmostEqual(f1.timestamp_sec, 4.2, places=2)
            self.assertAlmostEqual(f2.timestamp_sec, 2.5, places=2)
            self.assertAlmostEqual(f3.timestamp_sec, 6.0, places=2)

            updated = append_findings_to_report(report_path, [f1, f2, f3], mark_visual_checked=True)
            self.assertFalse(updated["passed"])
            self.assertFalse(updated["visual_review_checklist_pending"])
            self.assertEqual(updated["failing_beat_ids"], ["ep-101_001", "ep-101_002"])

            qadir = t / "qa"
            ref = refine_from_report(updated, domain="investor_academy", run_id="r1", lessons_dir=qadir)
            self.assertIn("generic-speech_rate_too_fast", ref["lesson_ids_updated"])
            self.assertIn("generic-framing_or_mic_obstruction", ref["lesson_ids_updated"])
            self.assertIn("domain-investor_academy-brand_hygiene", ref["lesson_ids_updated"])

            # Generic lessons apply to unrelated domains; domain lessons do NOT leak
            other_lessons = load_scoped_lessons("product_demo", lessons_dir=qadir)
            other_ids = {l["id"] for l in other_lessons}
            self.assertIn("generic-speech_rate_too_fast", other_ids)
            self.assertIn("generic-framing_or_mic_obstruction", other_ids)
            self.assertNotIn("domain-investor_academy-brand_hygiene", other_ids)

            # Applying learned pacing + mic lessons patches duration & delivery_cues cleanly
            sample_payload = {
                "duration": {"target_wpm": 150, "max_beat_words": 35},
                "presenter": {"delivery_cues": "calm tone"},
                "constraints": {},
                "taste": {"pip": {}},
            }
            patched = apply_lessons_to_payload(sample_payload, other_lessons)
            self.assertEqual(patched["duration"]["target_wpm"], 130.0)
            self.assertEqual(patched["duration"]["max_beat_words"], 20)
            self.assertIn("below chin level", patched["presenter"]["delivery_cues"])

    def test_pop_click_detector_distinguishes_onset_from_impulse(self) -> None:
        import numpy as np

        sr = 48000
        hop = int(sr * 0.005)  # 240 samples per 5ms
        # 1) Sustained spoken syllable onset: -30 dB -> -10 dB held for 100ms (20 frames)
        t_axis = np.arange(sr * 1, dtype=np.float32) / sr
        carrier = np.sin(2.0 * np.pi * 440.0 * t_axis)
        amp_onset = np.full(sr, 10 ** (-30.0 / 20.0) * np.sqrt(2.0), dtype=np.float32)
        amp_onset[hop * 50 : hop * 70] = 10 ** (-10.0 / 20.0) * np.sqrt(2.0)
        pcm_onset = (np.clip(carrier * amp_onset, -1.0, 1.0) * 32767.0).astype(np.int16).tobytes()
        m_onset = _analyze_pcm_metrics(pcm_onset, sr)
        self.assertLess(m_onset["max_pop_spike_db"], 18.0, f"sustained onset falsely flagged: {m_onset}")

        # 2) Genuine 5ms loud click impulse: -45 dB -> -3 dB (5ms) -> -45 dB
        amp_click = np.full(sr, 10 ** (-45.0 / 20.0) * np.sqrt(2.0), dtype=np.float32)
        amp_click[hop * 50 : hop * 51] = 10 ** (-3.0 / 20.0) * np.sqrt(2.0)
        pcm_click = (np.clip(carrier * amp_click, -1.0, 1.0) * 32767.0).astype(np.int16).tobytes()
        m_click = _analyze_pcm_metrics(pcm_click, sr)
        self.assertGreater(m_click["max_pop_spike_db"], 18.0, f"impulse click missed: {m_click}")

    def test_investor_academy_micro_episode_lesson_isolation_and_clamping(self) -> None:
        ia_lessons = load_scoped_lessons("investor_academy")
        ia_ids = {l["id"] for l in ia_lessons}
        self.assertIn("domain-ia-micro-episode-duration", ia_ids)

        other_lessons = load_scoped_lessons("product_demo")
        other_ids = {l["id"] for l in other_lessons}
        self.assertNotIn("domain-ia-micro-episode-duration", other_ids)

        sample = {
            "duration": {"target_sec": 345, "min_sec": 285, "max_sec": 420, "target_wpm": 145, "max_beat_words": 35},
            "presenter": {"delivery_cues": "calm tone"},
            "constraints": {},
            "taste": {"pip": {}},
        }
        patched = apply_lessons_to_payload(sample, ia_lessons)
        self.assertLessEqual(patched["duration"]["max_sec"], 120.0)
        self.assertLessEqual(patched["duration"]["target_sec"], 120.0)
        self.assertLessEqual(patched["duration"]["min_sec"], patched["duration"]["target_sec"])
        self.assertLessEqual(patched["duration"]["max_beat_words"], 20)
        self.assertLessEqual(patched["duration"]["target_wpm"], 130.0)

    def test_split_wav_on_silence_short_and_long(self) -> None:
        import wave
        import numpy as np
        from qa.video_inspector import _split_wav_on_silence

        sr = 16000
        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)

            # Short 10s WAV returns unchanged single path
            short_wav = tdir / "short.wav"
            short_t = np.arange(sr * 10, dtype=np.float32) / sr
            short_pcm = (0.3 * np.sin(2.0 * np.pi * 440.0 * short_t) * 32767.0).astype(np.int16)
            with wave.open(str(short_wav), "wb") as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(sr)
                wf.writeframes(short_pcm.tobytes())
            self.assertEqual(_split_wav_on_silence(short_wav, tdir / "short_out"), [short_wav])

            # Long 36s WAV: 16s tone + 1s silence (16..17s) + 19s tone -> 2 chunks cut inside 16..17s
            long_wav = tdir / "long.wav"
            long_t = np.arange(sr * 36, dtype=np.float32) / sr
            long_sig = 0.3 * np.sin(2.0 * np.pi * 440.0 * long_t)
            long_sig[sr * 16 : sr * 17] = 0.0
            long_pcm = (long_sig * 32767.0).astype(np.int16)
            with wave.open(str(long_wav), "wb") as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(sr)
                wf.writeframes(long_pcm.tobytes())

            out_dir = tdir / "long_out"
            out_dir.mkdir()
            chunks = _split_wav_on_silence(long_wav, out_dir)
            self.assertEqual(len(chunks), 2)
            with wave.open(str(chunks[0]), "rb") as w0, wave.open(str(chunks[1]), "rb") as w1:
                n0, n1 = w0.getnframes(), w1.getnframes()
            self.assertEqual(n0 + n1, sr * 36)
            cut_sec = n0 / sr
            self.assertGreaterEqual(cut_sec, 16.0)
            self.assertLessEqual(cut_sec, 17.0)

    def test_norm_tokens_possessive_apostrophe_s(self) -> None:
        self.assertEqual(_norm_tokens("Which stock's wild mood swing"), ["which", "stocks", "wild", "mood", "swing"])
        self.assertEqual(_norm_tokens("Nvidia\u2019s today's price"), ["nvidias", "todays", "price"])


if __name__ == "__main__":
    unittest.main()
