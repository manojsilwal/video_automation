from __future__ import annotations

from array import array
from dataclasses import asdict
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
from typing import Any
import wave

from .watcher import (
    DEFAULT_THRESHOLDS,
    QAFinding,
    check_color_tags,
    check_ffprobe_schema,
    check_fullscreen_clip_resolution,
)

DEFAULT_WHISPER_MODELS = (
    Path.home() / ".flow-mcp" / "models" / "ggml-base.en.bin",
    Path.home() / ".cache" / "whisper" / "ggml-base.en.bin",
)

BLACK_RE = re.compile(r"black_start:([-\d.]+)\s+black_end:([-\d.]+)\s+black_duration:([-\d.]+)")
FREEZE_START_RE = re.compile(r"freeze_start:\s*([-\d.]+)")
FREEZE_DUR_RE = re.compile(r"freeze_duration:\s*([-\d.]+)")
EBUR128_I_RE = re.compile(r"^\s*I:\s*([-\d.]+)\s*LUFS", re.MULTILINE)
EBUR128_LRA_RE = re.compile(r"^\s*LRA:\s*([-\d.]+)\s*LU", re.MULTILINE)
EBUR128_TP_RE = re.compile(r"^\s*Peak:\s*([-\d.]+)\s*dBFS", re.MULTILINE)
TIMESTAMP_MMSS_RE = re.compile(r"^(\d+):(\d+(?:\.\d+)?)$")


def _run(cmd: list[str], *, check: bool = True) -> subprocess.CompletedProcess[str]:
    proc = subprocess.run(cmd, text=True, capture_output=True)
    if check and proc.returncode != 0:
        raise RuntimeError(f"Command failed ({proc.returncode}): {' '.join(cmd)}\n{proc.stderr[-1200:]}")
    return proc


def probe_media(video_path: Path) -> dict[str, Any]:
    proc = _run(
        [
            "ffprobe",
            "-v",
            "error",
            "-print_format",
            "json",
            "-show_format",
            "-show_streams",
            str(video_path),
        ]
    )
    return json.loads(proc.stdout)


def _parse_freeze_events(stderr: str) -> list[dict[str, float]]:
    freeze_events: list[dict[str, float]] = []
    pending_start: float | None = None
    for line in stderr.splitlines():
        ms = FREEZE_START_RE.search(line)
        if ms:
            pending_start = float(ms.group(1))
        md = FREEZE_DUR_RE.search(line)
        if md and pending_start is not None:
            dur = float(md.group(1))
            freeze_events.append(
                {
                    "start_sec": round(pending_start, 3),
                    "end_sec": round(pending_start + dur, 3),
                    "duration_sec": round(dur, 3),
                }
            )
            pending_start = None
    return freeze_events


def _intersect_intervals(
    a: list[dict[str, float]],
    b: list[dict[str, float]],
    min_sec: float,
) -> list[dict[str, float]]:
    out: list[dict[str, float]] = []
    for ea in a:
        for eb in b:
            s = max(ea["start_sec"], eb["start_sec"])
            e = min(ea["end_sec"], eb["end_sec"])
            if e - s >= min_sec:
                out.append({"start_sec": round(s, 3), "end_sec": round(e, 3), "duration_sec": round(e - s, 3)})
    return out


def detect_black_and_freeze(
    video_path: Path,
    *,
    black_min_sec: float = 0.10,
    black_pix_th: float = 0.10,
    freeze_noise_db: float = -60.0,
    freeze_min_sec: float = 0.60,
    pip_crop: tuple[int, int, int, int] | None = None,
) -> dict[str, list[dict[str, float]]]:
    vf = (
        f"blackdetect=d={black_min_sec}:pix_th={black_pix_th},"
        f"freezedetect=n={freeze_noise_db}dB:d={freeze_min_sec}"
    )
    proc = _run(
        ["ffmpeg", "-hide_banner", "-i", str(video_path), "-vf", vf, "-an", "-f", "null", "-"],
        check=False,
    )
    black_events: list[dict[str, float]] = []
    for m in BLACK_RE.finditer(proc.stderr):
        black_events.append(
            {
                "start_sec": round(float(m.group(1)), 3),
                "end_sec": round(float(m.group(2)), 3),
                "duration_sec": round(float(m.group(3)), 3),
            }
        )

    freeze_events = _parse_freeze_events(proc.stderr)
    # On static slide + moving circular PiP layouts, ignore full-frame freeze hits
    # unless the PiP avatar crop region itself is also frozen.
    if freeze_events and pip_crop is not None:
        pw, ph, px, py = pip_crop
        pip_vf = f"crop={pw}:{ph}:{px}:{py},freezedetect=n=-54dB:d={freeze_min_sec}"
        pip_proc = _run(
            ["ffmpeg", "-hide_banner", "-i", str(video_path), "-vf", pip_vf, "-an", "-f", "null", "-"],
            check=False,
        )
        pip_freezes = _parse_freeze_events(pip_proc.stderr)
        freeze_events = _intersect_intervals(freeze_events, pip_freezes, freeze_min_sec)
    return {"black": black_events, "freeze": freeze_events}


def _db(rms: float) -> float:
    return 20.0 * math.log10(max(rms, 1e-9))


def _analyze_pcm_metrics(pcm_bytes: bytes, sample_rate: int = 48000) -> dict[str, float]:
    """Compute lead/tail pad, active speech time, noise floor, and transient pop spike from s16le mono PCM."""
    if not pcm_bytes:
        return {
            "pcm_duration_sec": 0.0,
            "lead_pad_sec": 0.0,
            "tail_pad_sec": 0.0,
            "active_speech_sec": 0.0,
            "active_ratio": 0.0,
            "noise_floor_db": -96.0,
            "max_pop_spike_db": 0.0,
            "max_pop_time_sec": 0.0,
            "peak_dbfs": -96.0,
        }

    try:
        import numpy as np  # type: ignore

        samples = np.frombuffer(pcm_bytes, dtype=np.int16).astype(np.float32) / 32768.0
        n = int(samples.size)
        peak_dbfs = _db(float(np.max(np.abs(samples)))) if n else -96.0

        # 20ms frames for activity & silence padding
        hop20 = max(1, int(sample_rate * 0.02))
        n20 = n // hop20
        if n20 > 0:
            frames20 = samples[: n20 * hop20].reshape(n20, hop20)
            rms20 = np.sqrt(np.mean(frames20 * frames20, axis=1) + 1e-18)
            db20 = 20.0 * np.log10(np.maximum(rms20, 1e-9))
            active = db20 > -38.0
            active_idx = np.where(active)[0]
            if active_idx.size > 0:
                lead_pad = float(active_idx[0]) * 0.02
                tail_pad = float(n20 - 1 - active_idx[-1]) * 0.02
                active_sec = float(active_idx.size) * 0.02
            else:
                lead_pad = float(n) / sample_rate
                tail_pad = 0.0
                active_sec = 0.0
            active_ratio = float(active_idx.size) / float(n20)
        else:
            lead_pad = tail_pad = active_sec = active_ratio = 0.0

        # 200ms frames for 10th-percentile background noise floor
        hop200 = max(1, int(sample_rate * 0.20))
        n200 = n // hop200
        if n200 >= 2:
            frames200 = samples[: n200 * hop200].reshape(n200, hop200)
            rms200 = np.sqrt(np.mean(frames200 * frames200, axis=1) + 1e-18)
            db200 = 20.0 * np.log10(np.maximum(rms200, 1e-9))
            noise_floor = float(np.percentile(db200, 10))
        else:
            noise_floor = -96.0

        # 5ms frames for click/pop transient spikes (high amplitude jump over local median)
        hop5 = max(1, int(sample_rate * 0.005))
        n5 = n // hop5
        max_spike = 0.0
        max_spike_t = 0.0
        if n5 >= 5:
            frames5 = samples[: n5 * hop5].reshape(n5, hop5)
            rms5 = np.sqrt(np.mean(frames5 * frames5, axis=1) + 1e-18)
            db5 = 20.0 * np.log10(np.maximum(rms5, 1e-9))
            # A genuine click/pop rises sharply AND drops back down within 5-10ms,
            # unlike a sustained spoken consonant/vowel onset.
            center = db5[1:-2]
            rise = center - db5[:-3]
            fall = np.maximum(center - db5[2:-1], center - db5[3:])
            prom = np.where(center > -12.0, np.minimum(rise, fall), -999.0)
            idx = int(np.argmax(prom))
            if prom[idx] > 0:
                max_spike = float(prom[idx])
                max_spike_t = float(idx + 1) * 0.005
    except ImportError:
        arr = array("h")
        arr.frombytes(pcm_bytes[: len(pcm_bytes) - (len(pcm_bytes) % 2)])
        n = len(arr)
        if n == 0:
            return _analyze_pcm_metrics(b"", sample_rate)
        peak = max(abs(x) for x in arr) / 32768.0
        peak_dbfs = _db(peak)
        hop20 = max(1, int(sample_rate * 0.02))
        n20 = n // hop20
        db20_list: list[float] = []
        for i in range(n20):
            seg = arr[i * hop20 : (i + 1) * hop20]
            rms = math.sqrt(sum((x / 32768.0) ** 2 for x in seg) / hop20)
            db20_list.append(_db(rms))
        act_indices = [i for i, v in enumerate(db20_list) if v > -38.0]
        if act_indices:
            lead_pad = act_indices[0] * 0.02
            tail_pad = (n20 - 1 - act_indices[-1]) * 0.02
            active_sec = len(act_indices) * 0.02
        else:
            lead_pad = n / sample_rate
            tail_pad = 0.0
            active_sec = 0.0
        active_ratio = (len(act_indices) / n20) if n20 else 0.0
        hop200 = max(1, int(sample_rate * 0.20))
        n200 = n // hop200
        db200_list: list[float] = []
        for i in range(n200):
            seg = arr[i * hop200 : (i + 1) * hop200]
            rms = math.sqrt(sum((x / 32768.0) ** 2 for x in seg) / hop200)
            db200_list.append(_db(rms))
        db200_list.sort()
        noise_floor = db200_list[max(0, int(0.10 * (len(db200_list) - 1)))] if db200_list else -96.0
        max_spike = 0.0
        max_spike_t = 0.0

    return {
        "pcm_duration_sec": round(n / sample_rate, 3),
        "lead_pad_sec": round(lead_pad, 3),
        "tail_pad_sec": round(tail_pad, 3),
        "active_speech_sec": round(active_sec, 3),
        "active_ratio": round(active_ratio, 3),
        "noise_floor_db": round(noise_floor, 2),
        "max_pop_spike_db": round(max_spike, 2),
        "max_pop_time_sec": round(max_spike_t, 3),
        "peak_dbfs": round(peak_dbfs, 2),
    }


def analyze_audio(
    video_path: Path,
    *,
    sample_rate: int = 48000,
) -> dict[str, Any]:
    # 1. EBU R128 integrated loudness, LRA, true peak
    proc = _run(
        [
            "ffmpeg",
            "-hide_banner",
            "-i",
            str(video_path),
            "-vn",
            "-af",
            "ebur128=peak=true",
            "-f",
            "null",
            "-",
        ],
        check=False,
    )
    i_matches = EBUR128_I_RE.findall(proc.stderr)
    lra_matches = EBUR128_LRA_RE.findall(proc.stderr)
    tp_matches = EBUR128_TP_RE.findall(proc.stderr)
    integrated_lufs = float(i_matches[-1]) if i_matches else -70.0
    lra = float(lra_matches[-1]) if lra_matches else 0.0
    true_peak_dbtp = float(tp_matches[-1]) if tp_matches else -96.0

    # 2. Extract raw mono s16le PCM to measure silence pads, noise floor, and clicks
    pcm_proc = subprocess.run(
        [
            "ffmpeg",
            "-hide_banner",
            "-v",
            "error",
            "-i",
            str(video_path),
            "-vn",
            "-ac",
            "1",
            "-ar",
            str(sample_rate),
            "-f",
            "s16le",
            "-",
        ],
        capture_output=True,
        check=False,
    )
    pcm_metrics = _analyze_pcm_metrics(pcm_proc.stdout if pcm_proc.returncode == 0 else b"", sample_rate)
    is_muted = (integrated_lufs < -36.0) or (pcm_metrics["peak_dbfs"] < -35.0)
    return {
        "integrated_lufs": round(integrated_lufs, 2),
        "loudness_range_lu": round(lra, 2),
        "true_peak_dbtp": round(true_peak_dbtp, 2),
        "is_muted": is_muted,
        **pcm_metrics,
    }


def resolve_whisper_model(model_path: str | Path | None = None) -> Path | None:
    if model_path:
        p = Path(os.path.expanduser(str(model_path)))
        return p if p.exists() else None
    env_model = os.environ.get("VIDEO_AUTO_WHISPER_MODEL", "").strip()
    if env_model:
        p = Path(os.path.expanduser(env_model))
        if p.exists():
            return p
    for cand in DEFAULT_WHISPER_MODELS:
        if cand.exists():
            return cand
    return None


def _split_wav_on_silence(
    wav_path: Path,
    out_dir: Path,
    *,
    max_chunk_sec: float = 22.0,
    min_chunk_sec: float = 8.0,
    single_pass_limit_sec: float = 28.0,
) -> list[Path]:
    """Split long 16-bit mono WAV files at quiet pauses to avoid Whisper 30s skips."""
    with wave.open(str(wav_path), "rb") as wf:
        nchannels = wf.getnchannels()
        sampwidth = wf.getsampwidth()
        framerate = wf.getframerate()
        nframes = wf.getnframes()
        raw = wf.readframes(nframes)

    if framerate <= 0 or nchannels != 1 or sampwidth != 2:
        return [wav_path]
    total_sec = nframes / framerate
    if total_sec <= single_pass_limit_sec:
        return [wav_path]

    samples = array("h")
    samples.frombytes(raw)
    hop20 = max(1, int(framerate * 0.02))
    n20 = len(samples) // hop20
    db20: list[float] = []
    for i in range(n20):
        seg = samples[i * hop20 : (i + 1) * hop20]
        rms = math.sqrt(sum((x / 32768.0) ** 2 for x in seg) / hop20)
        db20.append(_db(rms))

    win_frames = 10  # 200ms averaging window
    chunks: list[Path] = []
    cursor_sample = 0
    idx = 0

    while (len(samples) - cursor_sample) / framerate > single_pass_limit_sec:
        cursor_sec = cursor_sample / framerate
        search_start_sec = cursor_sec + min_chunk_sec
        search_end_sec = min(cursor_sec + max_chunk_sec, total_sec - 4.0)
        start_f = max(0, int(search_start_sec / 0.02))
        end_f = min(len(db20) - win_frames, int(search_end_sec / 0.02))
        if end_f <= start_f:
            cut_sample = min(len(samples), cursor_sample + int(max_chunk_sec * framerate))
        else:
            best_f = start_f
            best_avg = float("inf")
            for f_idx in range(start_f, end_f + 1):
                avg_db = sum(db20[f_idx : f_idx + win_frames]) / win_frames
                if avg_db < best_avg:
                    best_avg = avg_db
                    best_f = f_idx
            cut_sample = min(len(samples), (best_f + win_frames // 2) * hop20)

        if cut_sample <= cursor_sample:
            break
        out_path = out_dir / f"chunk_{idx:03d}.wav"
        with wave.open(str(out_path), "wb") as out_wf:
            out_wf.setnchannels(1)
            out_wf.setsampwidth(2)
            out_wf.setframerate(framerate)
            out_wf.writeframes(samples[cursor_sample:cut_sample].tobytes())
        chunks.append(out_path)
        cursor_sample = cut_sample
        idx += 1

    if cursor_sample < len(samples):
        out_path = out_dir / f"chunk_{idx:03d}.wav"
        with wave.open(str(out_path), "wb") as out_wf:
            out_wf.setnchannels(1)
            out_wf.setsampwidth(2)
            out_wf.setframerate(framerate)
            out_wf.writeframes(samples[cursor_sample:].tobytes())
        chunks.append(out_path)

    return chunks or [wav_path]


def transcribe_whisper(
    video_path: Path,
    *,
    model_path: str | Path | None = None,
) -> dict[str, Any]:
    whisper_bin = shutil.which("whisper-cli")
    if not whisper_bin:
        return {"available": False, "text": "", "word_count": 0, "reason": "whisper-cli not found on PATH"}
    resolved_model = resolve_whisper_model(model_path)
    if resolved_model is None:
        return {"available": False, "text": "", "word_count": 0, "reason": "whisper ggml model not found"}

    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        wav_path = tmp_dir / "audio16k.wav"
        wav_proc = _run(
            [
                "ffmpeg",
                "-hide_banner",
                "-y",
                "-i",
                str(video_path),
                "-vn",
                "-ac",
                "1",
                "-ar",
                "16000",
                "-c:a",
                "pcm_s16le",
                str(wav_path),
            ],
            check=False,
        )
        if wav_proc.returncode != 0 or not wav_path.exists():
            return {"available": False, "text": "", "word_count": 0, "reason": "failed to extract 16kHz WAV"}

        chunk_paths = _split_wav_on_silence(wav_path, tmp_dir)
        chunk_texts: list[str] = []
        for chunk_path in chunk_paths:
            proc = _run(
                [whisper_bin, "-m", str(resolved_model), "-f", str(chunk_path), "-nt", "-l", "en", "-mc", "0"],
                check=False,
            )
            if proc.returncode != 0:
                return {
                    "available": False,
                    "text": "",
                    "word_count": 0,
                    "reason": f"whisper-cli failed ({proc.returncode}): {proc.stderr[-300:].strip()}",
                }
            # Strip bracketed noise tags like [BLANK_AUDIO] and collapse whitespace
            cleaned_lines = [
                re.sub(r"\[[^\]]*\]", "", line).strip()
                for line in proc.stdout.splitlines()
            ]
            chunk_text = " ".join(l for l in cleaned_lines if l).strip()
            if chunk_text:
                chunk_texts.append(chunk_text)
        text = " ".join(chunk_texts).strip()
        words = text.split()
        return {
            "available": True,
            "model": str(resolved_model),
            "text": text,
            "word_count": len(words),
        }


def _norm_tokens(text: str) -> list[str]:
    cleaned = re.sub(
        r"\$([0-9]+(?:,[0-9]{3})*(?:\.[0-9]+)?)",
        lambda m: f"{m.group(1).replace(',', '')} dollars",
        text.lower(),
    )
    cleaned = re.sub(r"(?<=\d),(?=\d)", "", cleaned)
    cleaned = re.sub(r"(?<=[a-z])['\u2019]s\b", "s", cleaned)
    return [t for t in re.sub(r"[^a-z0-9\s]", " ", cleaned).split() if t]


_NUM_UNITS = {
    "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
    "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12,
    "thirteen": 13, "fourteen": 14, "fifteen": 15, "sixteen": 16,
    "seventeen": 17, "eighteen": 18, "nineteen": 19,
}
_NUM_TENS = {
    "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50,
    "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90,
}
_NUM_SCALES = {"hundred": 100, "thousand": 1000, "million": 1_000_000}


def _canonicalize_number_tokens(tokens: list[str]) -> list[str]:
    """Convert English cardinal number word sequences into decimal strings."""
    out: list[str] = []
    i = 0
    n = len(tokens)
    while i < n:
        tok = tokens[i]
        if tok not in _NUM_UNITS and tok not in _NUM_TENS and tok not in _NUM_SCALES:
            out.append(tok)
            i += 1
            continue
        # Parse a full cardinal number phrase
        total = 0
        current = 0
        j = i
        while j < n:
            w = tokens[j]
            if w in _NUM_UNITS:
                current += _NUM_UNITS[w]
            elif w in _NUM_TENS:
                current += _NUM_TENS[w]
            elif w == "hundred":
                current = (current or 1) * 100
            elif w in ("thousand", "million"):
                total += (current or 1) * _NUM_SCALES[w]
                current = 0
            else:
                break
            j += 1
        out.append(str(total + current))
        i = j
    return out


def _detect_repeated_phrases(act_toks: list[str], exp_toks: list[str]) -> list[str]:
    """Detect consecutive stuttered phrases/words absent from the expected script."""
    def _consec_repeats(toks: list[str], span: int) -> set[tuple[str, ...]]:
        found: set[tuple[str, ...]] = set()
        for idx in range(len(toks) - 2 * span + 1):
            chunk = tuple(toks[idx : idx + span])
            if chunk == tuple(toks[idx + span : idx + 2 * span]):
                if span == 1 and len(chunk[0]) < 3:
                    continue
                found.add(chunk)
        return found

    repeated: list[str] = []
    seen: set[str] = set()
    for span in (3, 2, 1):
        exp_rep = _consec_repeats(exp_toks, span)
        for chunk in _consec_repeats(act_toks, span):
            if chunk in exp_rep:
                continue
            phrase = " ".join(chunk)
            # Skip sub-phrases already reported as part of a longer repeated span
            if any(phrase in prev for prev in seen):
                continue
            seen.add(phrase)
            repeated.append(phrase)
    return repeated


def _collapse_compound_matches(actual: list[str], expected: list[str]) -> list[str]:
    """Merge adjacent actual tokens like ['stock','market','bench'] when they spell an expected token."""
    exp_set = set(expected)
    out: list[str] = []
    i = 0
    while i < len(actual):
        matched = False
        for span in (4, 3, 2):
            if i + span <= len(actual):
                joined = "".join(actual[i : i + span])
                if joined in exp_set:
                    out.append(joined)
                    i += span
                    matched = True
                    break
        if not matched:
            out.append(actual[i])
            i += 1
    return out


def check_script_fidelity(
    transcript: str,
    expected_script: str,
    *,
    beat_id: str = "episode",
    forbidden_terms: list[str] | None = None,
    active_speech_sec: float = 0.0,
    spoken_span_sec: float = 0.0,
    duration_sec: float = 0.0,
    max_wpm: float = 168.0,
    min_wpm: float = 85.0,
    min_coverage: float = 0.85,
) -> tuple[dict[str, Any], list[QAFinding]]:
    findings: list[QAFinding] = []
    exp_toks = _norm_tokens(expected_script)
    raw_act_toks = _norm_tokens(transcript)
    act_toks = _collapse_compound_matches(raw_act_toks, exp_toks) if exp_toks else raw_act_toks

    # Forbidden brand terms check (always check raw lowered transcript without punctuation)
    lowered_transcript = transcript.lower()
    leaked_terms: list[str] = []
    for term in forbidden_terms or []:
        t = term.strip()
        if t and t.lower() in lowered_transcript:
            leaked_terms.append(t)
            findings.append(
                QAFinding(
                    timestamp_sec=0.0,
                    severity="error",
                    category="brand_hygiene",
                    beat_id=beat_id,
                    detail=f"spoken transcript leaked forbidden term {t!r}",
                )
            )

    span_base_sec = max(
        1.0,
        spoken_span_sec if spoken_span_sec >= 1.5 else (active_speech_sec if active_speech_sec >= 1.5 else duration_sec),
    )
    burst_base_sec = max(1.0, active_speech_sec if active_speech_sec >= 1.5 else span_base_sec)
    word_count = len(act_toks)
    measured_wpm = round((word_count / span_base_sec) * 60.0, 1) if word_count > 0 else 0.0
    articulation_wpm = round((word_count / burst_base_sec) * 60.0, 1) if word_count > 0 else 0.0

    if word_count >= 5:
        if measured_wpm > max_wpm:
            findings.append(
                QAFinding(
                    timestamp_sec=0.0,
                    severity="error",
                    category="speech_rate_too_fast",
                    beat_id=beat_id,
                    detail=f"measured speech rate {measured_wpm:.1f} WPM exceeds {max_wpm:.1f} WPM cap",
                )
            )
        elif measured_wpm < min_wpm:
            findings.append(
                QAFinding(
                    timestamp_sec=0.0,
                    severity="warning",
                    category="domain_wpm_cadence",
                    beat_id=beat_id,
                    detail=f"measured speech rate {measured_wpm:.1f} WPM is slower than {min_wpm:.1f} WPM floor",
                )
            )

    coverage_ratio = 1.0
    missing_words: list[str] = []
    extra_trailing_words: list[str] = []
    repeated_phrases: list[str] = []
    if exp_toks:
        exp_cov = _canonicalize_number_tokens(exp_toks)
        act_cov = _canonicalize_number_tokens(act_toks)
        # Multiset / order-tolerant coverage check
        remaining = list(act_cov)
        matched = 0
        for tok in exp_cov:
            if tok in remaining:
                remaining.remove(tok)
                matched += 1
            else:
                missing_words.append(tok)
        coverage_ratio = round(matched / len(exp_cov), 3)

        # Detect trailing off-script hallucinations after final matched expected word
        tail_anchor = exp_cov[-1]
        last_idx = -1
        for i in range(len(act_cov) - 1, -1, -1):
            if act_cov[i] == tail_anchor:
                last_idx = i
                break
        if last_idx >= 0 and last_idx < len(act_cov) - 1:
            extra_trailing_words = [w for w in act_cov[last_idx + 1 :] if len(w) >= 3]

        repeated_phrases = _detect_repeated_phrases(act_cov, exp_cov)

        if coverage_ratio < min_coverage:
            findings.append(
                QAFinding(
                    timestamp_sec=0.0,
                    severity="error",
                    category="script_drop_or_hallucination",
                    beat_id=beat_id,
                    detail=(
                        f"script coverage {coverage_ratio:.2%} < {min_coverage:.0%}; "
                        f"missing={missing_words[:8]}"
                    ),
                )
            )
        if len(extra_trailing_words) >= 2:
            findings.append(
                QAFinding(
                    timestamp_sec=round(duration_sec, 2),
                    severity="error",
                    category="script_drop_or_hallucination",
                    beat_id=beat_id,
                    detail=f"trailing off-script words detected: {' '.join(extra_trailing_words[:10])}",
                )
            )
        if repeated_phrases:
            findings.append(
                QAFinding(
                    timestamp_sec=round(duration_sec, 2),
                    severity="error",
                    category="script_drop_or_hallucination",
                    beat_id=beat_id,
                    detail=f"stuttered/repeated phrase detected: {', '.join(repeated_phrases[:4])}",
                )
            )

    metrics = {
        "expected_words": len(exp_toks),
        "transcript_words": word_count,
        "coverage_ratio": coverage_ratio,
        "missing_words": missing_words[:12],
        "extra_trailing_words": extra_trailing_words[:12],
        "repeated_phrases": repeated_phrases[:8],
        "measured_wpm": measured_wpm,
        "articulation_wpm": articulation_wpm,
        "spoken_span_sec": round(span_base_sec, 3),
        "leaked_terms": leaked_terms,
    }
    return metrics, findings


def inspect_video(
    video_path: str | Path,
    *,
    mode: str = "clip",
    job_id: str = "video-qa",
    beat_id: str = "episode",
    role: str = "intro",
    expected_script: str | None = None,
    forbidden_terms: list[str] | None = None,
    target_lufs: float = -16.0,
    zero_bgm: bool = True,
    max_wpm: float = 168.0,
    min_wpm: float = 85.0,
    run_whisper: bool = True,
    whisper_model: str | Path | None = None,
    expected_width: int = 1920,
    expected_height: int = 1080,
) -> dict[str, Any]:
    """Run full-length technical, audio, black/freeze, and transcript QA on a video file."""
    vpath = Path(video_path).resolve()
    if not vpath.exists():
        raise FileNotFoundError(f"Video file not found: {vpath}")

    findings: list[QAFinding] = []
    probe = probe_media(vpath)
    fmt = probe.get("format") or {}
    streams = probe.get("streams") or []
    v_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
    a_stream = next((s for s in streams if s.get("codec_type") == "audio"), None)
    duration_sec = round(float(fmt.get("duration") or 0.0), 3)

    if duration_sec <= 0.1:
        findings.append(
            QAFinding(0.0, "error", "av_sync_or_cfr_mismatch", beat_id, f"invalid duration {duration_sec:.3f}s")
        )

    # 1. Stream / resolution / color checks
    if mode == "final":
        findings.extend(
            check_ffprobe_schema(
                probe,
                expected_width=expected_width,
                expected_height=expected_height,
            )
        )
        findings.extend(check_color_tags(probe))
    else:
        if v_stream is None:
            findings.append(QAFinding(0.0, "error", "av_sync_or_cfr_mismatch", beat_id, "missing video stream"))
        else:
            w = int(v_stream.get("width") or 0)
            h = int(v_stream.get("height") or 0)
            findings.extend(check_fullscreen_clip_resolution(beat_id, w, h, role))
            fps = v_stream.get("r_frame_rate")
            if fps != "30/1":
                findings.append(
                    QAFinding(
                        0.0,
                        "info",
                        "av_sync_or_cfr_mismatch",
                        beat_id,
                        f"raw clip is {w}x{h} @ {fps} (Stage 1 normalization will lock 1080p@30fps CFR BT.709)",
                    )
                )
        if a_stream is None:
            findings.append(QAFinding(0.0, "error", "av_sync_or_cfr_mismatch", beat_id, "missing audio stream"))
        elif int(a_stream.get("sample_rate") or 0) != 48000:
            findings.append(
                QAFinding(
                    0.0,
                    "warning",
                    "av_sync_or_cfr_mismatch",
                    beat_id,
                    f"raw audio sample_rate={a_stream.get('sample_rate')} != 48000",
                )
            )

    # 2. Full-length black & freeze frame scan
    pip_crop: tuple[int, int, int, int] | None = None
    if mode == "final" and v_stream is not None:
        vw = int(v_stream.get("width") or 0)
        vh = int(v_stream.get("height") or 0)
        if vw == 1080 and vh == 1920:
            pip_crop = (350, 350, 64, 1176)
        elif vw >= 1280 and vh >= 720:
            pip_d = 264
            pip_crop = (pip_d, pip_d, vw - pip_d - 48, int(round(vh * 0.86)) - pip_d)
    bf = detect_black_and_freeze(vpath, pip_crop=pip_crop)
    for ev in bf["black"]:
        findings.append(
            QAFinding(
                ev["start_sec"],
                "error",
                "freeze_or_black_frame",
                beat_id,
                f"black interval {ev['start_sec']:.2f}s–{ev['end_sec']:.2f}s ({ev['duration_sec']:.2f}s)",
            )
        )
    for ev in bf["freeze"]:
        findings.append(
            QAFinding(
                ev["start_sec"],
                "error",
                "freeze_or_black_frame",
                beat_id,
                f"frozen interval {ev['start_sec']:.2f}s–{ev['end_sec']:.2f}s ({ev['duration_sec']:.2f}s)",
            )
        )

    # 3. Full-length audio analysis
    audio_metrics: dict[str, Any] = {}
    if a_stream is not None:
        audio_metrics = analyze_audio(vpath)
        if audio_metrics["is_muted"]:
            findings.append(
                QAFinding(
                    0.0,
                    "error",
                    "loudness_drift",
                    beat_id,
                    f"audio appears muted/inaudible (LUFS={audio_metrics['integrated_lufs']}, peak={audio_metrics['peak_dbfs']} dBFS)",
                )
            )
        if audio_metrics["true_peak_dbtp"] > -0.8:
            findings.append(
                QAFinding(
                    0.0,
                    "error",
                    "audio_clipping",
                    beat_id,
                    f"audio true peak {audio_metrics['true_peak_dbtp']:.2f} dBTP risks clipping (> -0.8 dBTP)",
                )
            )
        if mode == "final":
            if abs(audio_metrics["integrated_lufs"] - target_lufs) > 1.5:
                findings.append(
                    QAFinding(
                        0.0,
                        "error",
                        "loudness_drift",
                        beat_id,
                        f"integrated loudness {audio_metrics['integrated_lufs']:.1f} LUFS deviates from target {target_lufs:.1f} LUFS",
                    )
                )
            if audio_metrics["true_peak_dbtp"] > -1.5:
                findings.append(
                    QAFinding(
                        0.0,
                        "warning",
                        "audio_clipping",
                        beat_id,
                        f"true peak {audio_metrics['true_peak_dbtp']:.2f} dBTP exceeds -1.5 dBTP broadcast ceiling",
                    )
                )
        if (
            zero_bgm
            and not audio_metrics["is_muted"]
            and audio_metrics["active_ratio"] < 0.90
            and audio_metrics["noise_floor_db"] > DEFAULT_THRESHOLDS["max_bgm_floor_db"]
        ):
            findings.append(
                QAFinding(
                    0.0,
                    "error",
                    "bgm_floor_detected",
                    beat_id,
                    f"noise floor {audio_metrics['noise_floor_db']:.1f} dB exceeds zero-BGM threshold {DEFAULT_THRESHOLDS['max_bgm_floor_db']:.1f} dB",
                )
            )
        if audio_metrics["max_pop_spike_db"] > 18.0:
            findings.append(
                QAFinding(
                    audio_metrics["max_pop_time_sec"],
                    "error",
                    "audio_pop_click",
                    beat_id,
                    f"pop/click transient spike +{audio_metrics['max_pop_spike_db']:.1f} dB at {audio_metrics['max_pop_time_sec']:.2f}s",
                )
            )

    # 4. Offline Whisper transcription + script fidelity + WPM + brand hygiene
    transcript_info: dict[str, Any] = {"available": False, "text": "", "word_count": 0, "reason": "skipped"}
    script_metrics: dict[str, Any] = {}
    if run_whisper and a_stream is not None:
        transcript_info = transcribe_whisper(vpath, model_path=whisper_model)
        if transcript_info["available"] and transcript_info["text"]:
            spoken_span_sec = max(
                0.0,
                duration_sec
                - float(audio_metrics.get("lead_pad_sec", 0.0))
                - float(audio_metrics.get("tail_pad_sec", 0.0)),
            )
            script_metrics, sf_findings = check_script_fidelity(
                transcript_info["text"],
                expected_script or "",
                beat_id=beat_id,
                forbidden_terms=forbidden_terms,
                active_speech_sec=float(audio_metrics.get("active_speech_sec", 0.0)),
                spoken_span_sec=spoken_span_sec,
                duration_sec=duration_sec,
                max_wpm=max_wpm,
                min_wpm=min_wpm,
            )
            findings.extend(sf_findings)
        elif not transcript_info["available"]:
            findings.append(
                QAFinding(
                    0.0,
                    "info",
                    "whisper_unavailable",
                    beat_id,
                    f"offline transcript skipped: {transcript_info.get('reason', 'unavailable')}",
                )
            )

    errors = [f for f in findings if f.severity == "error"]
    failing_ids = sorted({f.beat_id for f in errors if f.beat_id != "episode"})
    return {
        "schema": "video_qa_report.v1",
        "job_id": job_id,
        "video_path": str(vpath),
        "mode": mode,
        "passed": len(errors) == 0,
        "duration_sec": duration_sec,
        "expected_duration_sec": duration_sec,
        "measured_duration_sec": duration_sec,
        "av_sync_delta_sec": 0.0,
        "visual_review_checklist_pending": True,
        "metrics": {
            "video": {
                "width": int(v_stream.get("width") or 0) if v_stream else 0,
                "height": int(v_stream.get("height") or 0) if v_stream else 0,
                "fps": v_stream.get("r_frame_rate") if v_stream else None,
                "pix_fmt": v_stream.get("pix_fmt") if v_stream else None,
                "color_space": v_stream.get("color_space") if v_stream else None,
                "black_events": bf["black"],
                "freeze_events": bf["freeze"],
            },
            "audio": audio_metrics,
            "script": script_metrics,
        },
        "transcript": transcript_info,
        "findings": [asdict(f) for f in findings],
        "failing_beat_ids": failing_ids,
    }


def _parse_timestamp(raw: str) -> float:
    s = raw.strip()
    m = TIMESTAMP_MMSS_RE.match(s)
    if m:
        return round(int(m.group(1)) * 60.0 + float(m.group(2)), 3)
    return round(float(s), 3)


def parse_finding_spec(spec: str) -> QAFinding:
    """Parse '<timestamp>|<severity>|<category>|<beat_id>|<detail>' into a QAFinding."""
    parts = [p.strip() for p in spec.split("|", 4)]
    if len(parts) != 5:
        raise ValueError(
            f"Invalid finding spec {spec!r}; expected '<ts>|<severity>|<category>|<beat_id>|<detail>'"
        )
    ts_raw, severity, category, beat_id, detail = parts
    sev = severity.lower()
    if sev not in {"error", "warning", "info"}:
        raise ValueError(f"Invalid severity {severity!r}; expected error, warning, or info")
    return QAFinding(
        timestamp_sec=_parse_timestamp(ts_raw),
        severity=sev,
        category=category,
        beat_id=beat_id or "episode",
        detail=detail,
    )


def append_findings_to_report(
    report_path: str | Path,
    new_findings: list[QAFinding],
    *,
    mark_visual_checked: bool = True,
) -> dict[str, Any]:
    rpath = Path(report_path)
    data = json.loads(rpath.read_text(encoding="utf-8"))
    existing = list(data.get("findings") or [])
    existing.extend(asdict(f) for f in new_findings)
    data["findings"] = existing
    errors = [f for f in existing if f.get("severity") == "error"]
    data["passed"] = len(errors) == 0
    data["failing_beat_ids"] = sorted(
        {str(f.get("beat_id")) for f in errors if f.get("beat_id") and f.get("beat_id") != "episode"}
    )
    if mark_visual_checked:
        data["visual_review_checklist_pending"] = False
    rpath.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    return data
