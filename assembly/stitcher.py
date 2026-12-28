from __future__ import annotations

from functools import lru_cache
import json
from pathlib import Path
import re
import subprocess
from typing import Any

from engine.models import BeatManifest

# Stage 1 normalization constants (enforced before xfade across all domains):
# - Lock 30fps CFR + 1/30000 timebase (raw Flow clips are 24fps / 90k tbn)
# - Explicitly convert and tag BT.709 (raw Flow clips mix smpte170m/bt709/iec61966-2-1)
STAGE1_VIDEO_FILTER = (
    "fps=30,settb=1/30000,scale=1920:1080:flags=lanczos,setsar=1,"
    "zscale=t=bt709:m=bt709:p=bt709:r=tv,format=yuv420p"
)
STAGE1_FALLBACK_VIDEO_FILTER = (
    "fps=30,settb=1/30000,scale=1920:1080:flags=lanczos:out_color_matrix=bt709:out_range=tv,"
    "setsar=1,format=yuv420p"
)
BT709_COLOR_ARGS = [
    "-color_primaries",
    "bt709",
    "-color_trc",
    "bt709",
    "-colorspace",
    "bt709",
    "-color_range",
    "tv",
]
FULLSCREEN_MIN_RESOLUTION = "1280x720"


def stage1_normalize_cmd(
    input_mp4: str,
    output_mp4: str,
    *,
    crf: int = 18,
    sample_rate: int = 48000,
) -> list[str]:
    """Normalize a raw clip to 1080p@30fps CFR, 1/30000 timebase, BT.709, and 48kHz stereo."""
    return [
        "ffmpeg",
        "-hide_banner",
        "-y",
        "-i",
        input_mp4,
        "-vf",
        STAGE1_VIDEO_FILTER,
        "-r",
        "30",
        "-vsync",
        "cfr",
        *BT709_COLOR_ARGS,
        "-c:v",
        "libx264",
        "-profile:v",
        "high",
        "-pix_fmt",
        "yuv420p",
        "-crf",
        str(crf),
        "-c:a",
        "aac",
        "-ar",
        str(sample_rate),
        "-ac",
        "2",
        output_mp4,
    ]


def loudnorm_pass1_cmd(input_wav: str, target_lufs: float = -16.0, true_peak: float = -1.5) -> list[str]:
    return [
        "ffmpeg",
        "-hide_banner",
        "-i",
        input_wav,
        "-af",
        f"loudnorm=I={target_lufs}:TP={true_peak}:LRA=11:print_format=json",
        "-f",
        "null",
        "-",
    ]


def loudnorm_pass2_cmd(
    input_wav: str,
    output_wav: str,
    measured: dict[str, str],
    target_lufs: float = -16.0,
    true_peak: float = -1.5,
    sample_rate: int = 48000,
) -> list[str]:
    af = (
        f"loudnorm=I={target_lufs}:TP={true_peak}:LRA=11:linear=true:"
        f"measured_I={measured['input_i']}:measured_TP={measured['input_tp']}:"
        f"measured_LRA={measured['input_lra']}:measured_thresh={measured['input_thresh']}:"
        f"offset={measured['target_offset']}"
    )
    return [
        "ffmpeg",
        "-hide_banner",
        "-y",
        "-i",
        input_wav,
        "-af",
        af,
        "-ar",
        str(sample_rate),
        "-ac",
        "2",
        output_wav,
    ]


def build_assembly_plan(
    manifest: BeatManifest,
    constraints: dict[str, Any],
    output_dir: Path,
) -> dict[str, Any]:
    """Generate a zero-overlap breath-padded assembly plan with adaptive PiP seam handling."""
    output_dir.mkdir(parents=True, exist_ok=True)
    seams: list[dict[str, Any]] = []
    for prev_b, next_b in zip(manifest.beats, manifest.beats[1:]):
        chapter_change = prev_b.chapter != next_b.chapter
        seam_action = (
            "broadcast_cut_1.00x_to_1.07x"
            if (chapter_change or constraints["seam_mode"] == "broadcast_cut")
            else "auto_adaptive_morph_or_micro_reframe"
        )
        seams.append(
            {
                "from": prev_b.beat_id,
                "to": next_b.beat_id,
                "chapter_change": chapter_change,
                "action": seam_action,
                "tail_pad_sec": 0.42 if chapter_change else 0.18,
                "lead_pad_sec": 0.10,
            }
        )

    return {
        "job_id": manifest.job_id,
        "video_spec": "1920x1080@30/1 CFR yuv420p H.264 High",
        "fullscreen_min_resolution": FULLSCREEN_MIN_RESOLUTION,
        "stage1_normalize_filter": STAGE1_VIDEO_FILTER,
        "color_spec": {
            "primaries": "bt709",
            "transfer": "bt709",
            "colorspace": "bt709",
            "range": "tv",
        },
        "audio_spec": {
            "sample_rate_hz": 48000,
            "channels": 2,
            "mode": "zero_overlap_pcm_breath_padding",
            "loudnorm_passes": 2,
            "linear": True,
            "target_lufs": constraints["loudness_lufs"],
            "true_peak_dbtp": constraints["true_peak_dbtp"],
            "background_music": constraints["background_music"],
        },
        "seam_count": len(seams),
        "seams": seams,
        "remotion_gl_hint": {"macos": "--gl=angle", "linux_ci": "--gl=swangle", "concurrency": 2},
    }


def _run_ffmpeg(cmd: list[str], *, check: bool = True) -> subprocess.CompletedProcess[str]:
    proc = subprocess.run(cmd, text=True, capture_output=True)
    if check and proc.returncode != 0:
        raise RuntimeError(f"FFmpeg command failed ({proc.returncode}): {' '.join(cmd)}\n{proc.stderr[-1500:]}")
    return proc


@lru_cache(maxsize=8)
def _has_ffmpeg_filter(name: str) -> bool:
    proc = subprocess.run(["ffmpeg", "-hide_banner", "-filters"], text=True, capture_output=True, check=False)
    if proc.returncode != 0:
        return False
    return re.search(rf"\s{re.escape(name)}\s", proc.stdout) is not None


def _probe_duration_sec(media_path: Path) -> float:
    proc = _run_ffmpeg(
        [
            "ffprobe",
            "-v",
            "error",
            "-print_format",
            "json",
            "-show_format",
            str(media_path),
        ]
    )
    data = json.loads(proc.stdout)
    return round(float((data.get("format") or {}).get("duration") or 0.0), 4)


def _probe_video_duration_sec(media_path: Path) -> float:
    proc = _run_ffmpeg(
        [
            "ffprobe",
            "-v",
            "error",
            "-select_streams",
            "v:0",
            "-show_entries",
            "stream=duration",
            "-print_format",
            "json",
            str(media_path),
        ]
    )
    data = json.loads(proc.stdout)
    streams = data.get("streams") or []
    if streams and streams[0].get("duration") not in (None, "", "N/A"):
        return round(float(streams[0]["duration"]), 4)
    return _probe_duration_sec(media_path)


def compute_speech_trim_window(
    clip_path: Path,
    *,
    role: str = "body",
    keep_lead_sec: float = 0.20,
    keep_tail_sec: float = 0.65,
    intro_lead_sec: float = 0.35,
    outro_tail_sec: float = 0.90,
    fps: int = 30,
) -> tuple[float, float] | None:
    """Return frame-snapped (start_sec, end_sec) trimming excess lead/tail silence safely."""
    from qa.video_inspector import analyze_audio

    video_dur = _probe_video_duration_sec(clip_path)
    if video_dur < 3.5:
        return None
    audio = analyze_audio(clip_path)
    if float(audio.get("active_speech_sec") or 0.0) < 1.5:
        return None
    lead_pad = float(audio.get("lead_pad_sec") or 0.0)
    tail_pad = float(audio.get("tail_pad_sec") or 0.0)

    lead_keep = intro_lead_sec if role == "intro" else keep_lead_sec
    tail_keep = outro_tail_sec if role == "outro" else keep_tail_sec

    raw_start = max(0.0, lead_pad - lead_keep)
    raw_end = min(video_dur, (video_dur - tail_pad) + tail_keep)
    start = round(raw_start * fps) / fps
    end = round(raw_end * fps) / fps
    if (end - start) < 2.0 or (video_dur - (end - start)) < 0.25:
        return None
    return (round(start, 6), round(end, 6))


def compute_trim_windows_for_entries(
    clip_entries: list[dict[str, Any]],
    *,
    trim_silence: bool = True,
) -> tuple[dict[str, tuple[float, float] | None], dict[str, float]]:
    """Pre-compute frame-snapped trim windows and resulting durations for every beat."""
    windows: dict[str, tuple[float, float] | None] = {}
    durations: dict[str, float] = {}
    for entry in clip_entries:
        beat_id = str(entry["beat_id"])
        src = Path(entry["clip_path"])
        role = str(entry.get("role") or "body")
        win = compute_speech_trim_window(src, role=role) if trim_silence else None
        windows[beat_id] = win
        if win is not None:
            durations[beat_id] = round(win[1] - win[0], 4)
        else:
            durations[beat_id] = _probe_video_duration_sec(src)
    return windows, durations


def normalize_clip(
    input_mp4: Path,
    output_mp4: Path,
    *,
    crf: int = 18,
    sample_rate: int = 48000,
    trim_start: float | None = None,
    trim_end: float | None = None,
    bg_video: Path | None = None,
    slide_png: Path | None = None,
    pip_mask_png: Path | None = None,
    pip_diameter: int = 264,
    pip_right_px: int = 48,
    pip_caption_safe_pct: float = 14.0,
) -> Path:
    """Normalize a raw clip to 1080p@30fps CFR BT.709, optional speech trim, and optional circular PiP over bg_video/slide_png."""
    output_mp4.parent.mkdir(parents=True, exist_ok=True)
    has_trim = trim_start is not None and trim_end is not None and trim_end > trim_start
    has_bg_video = bg_video is not None and pip_mask_png is not None and bg_video.exists() and pip_mask_png.exists()
    has_slide_png = (not has_bg_video) and slide_png is not None and pip_mask_png is not None and slide_png.exists() and pip_mask_png.exists()
    has_pip = has_bg_video or has_slide_png

    v_trim = f"trim=start={trim_start:.6f}:end={trim_end:.6f},setpts=PTS-STARTPTS," if has_trim else ""
    a_trim = f"atrim=start={trim_start:.6f}:end={trim_end:.6f},asetpts=PTS-STARTPTS" if has_trim else ""
    base_scale = (
        "scale=1920:1080:flags=lanczos,setsar=1,zscale=t=bt709:m=bt709:p=bt709:r=tv,format=yuv420p"
        if _has_ffmpeg_filter("zscale")
        else "scale=1920:1080:flags=lanczos:out_color_matrix=bt709:out_range=tv,setsar=1,format=yuv420p"
    )

    if has_pip:
        pip_x = 1920 - int(pip_diameter) - int(pip_right_px)
        pip_y = int(round(1080 * (1.0 - float(pip_caption_safe_pct) / 100.0))) - int(pip_diameter)
        # Keep head + behind-the-mic studio framing centered cleanly in the circular PiP
        fc_parts = [
            f"[0:v]{v_trim}fps=30,crop=ih*0.82:ih*0.82:(iw-ih*0.82)/2:ih*0.04,"
            f"scale={pip_diameter}:{pip_diameter}:flags=lanczos,format=rgba[pip_sq]",
            "[pip_sq][2:v]alphamerge[pip_circ]",
            f"[1:v][pip_circ]overlay=x={pip_x}:y={pip_y}:shortest=1:format=auto,"
            f"fps=30,settb=1/30000,{base_scale}[vout]",
            f"[0:a]{a_trim + ',' if a_trim else ''}aresample={sample_rate}[aout]",
        ]
        bg_input_args = (
            ["-i", str(bg_video)]
            if has_bg_video
            else ["-loop", "1", "-framerate", "30", "-i", str(slide_png)]
        )
        cmd = [
            "ffmpeg",
            "-hide_banner",
            "-y",
            "-i",
            str(input_mp4),
            *bg_input_args,
            "-loop",
            "1",
            "-framerate",
            "30",
            "-i",
            str(pip_mask_png),
            "-filter_complex",
            ";".join(fc_parts),
            "-map",
            "[vout]",
            "-map",
            "[aout]",
            "-r",
            "30",
            "-fps_mode",
            "cfr",
            *BT709_COLOR_ARGS,
            "-c:v",
            "libx264",
            "-profile:v",
            "high",
            "-pix_fmt",
            "yuv420p",
            "-crf",
            str(crf),
            "-c:a",
            "aac",
            "-ar",
            str(sample_rate),
            "-ac",
            "2",
            "-shortest",
            str(output_mp4),
        ]
    else:
        cmd = stage1_normalize_cmd(str(input_mp4), str(output_mp4), crf=crf, sample_rate=sample_rate)
        vf_idx = cmd.index("-vf")
        base_vf = STAGE1_VIDEO_FILTER if _has_ffmpeg_filter("zscale") else STAGE1_FALLBACK_VIDEO_FILTER
        cmd[vf_idx + 1] = f"{v_trim}{base_vf}"
        if a_trim:
            ca_idx = cmd.index("-c:a")
            cmd[ca_idx:ca_idx] = ["-af", a_trim]
        # Modern FFmpeg deprecates -vsync in favor of -fps_mode; swap cleanly if supported
        if "-vsync" in cmd:
            vs_idx = cmd.index("-vsync")
            cmd[vs_idx] = "-fps_mode"

    _run_ffmpeg(cmd)
    if not output_mp4.exists() or output_mp4.stat().st_size == 0:
        raise RuntimeError(f"Normalized clip missing or empty: {output_mp4}")
    return output_mp4


def _parse_loudnorm_json(stderr: str) -> dict[str, str] | None:
    blocks = re.findall(r"\{[^{}]*\"input_i\"[^{}]*\}", stderr, re.DOTALL)
    if not blocks:
        return None
    try:
        parsed = json.loads(blocks[-1])
    except json.JSONDecodeError:
        return None
    required = ("input_i", "input_tp", "input_lra", "input_thresh", "target_offset")
    for k in required:
        val = str(parsed.get(k, "")).strip().lower()
        if not val or "inf" in val or "nan" in val:
            return None
    return {k: str(parsed[k]) for k in required}


def run_two_pass_loudnorm(
    input_wav: Path,
    output_wav: Path,
    *,
    target_lufs: float = -16.0,
    true_peak: float = -1.5,
    sample_rate: int = 48000,
) -> dict[str, str]:
    """Run two-pass linear EBU R128 loudness normalization (with single-pass fallback on -inf/silence)."""
    output_wav.parent.mkdir(parents=True, exist_ok=True)
    p1 = _run_ffmpeg(loudnorm_pass1_cmd(str(input_wav), target_lufs=target_lufs, true_peak=true_peak), check=False)
    measured = _parse_loudnorm_json(p1.stderr)
    if measured is not None:
        _run_ffmpeg(
            loudnorm_pass2_cmd(
                str(input_wav),
                str(output_wav),
                measured,
                target_lufs=target_lufs,
                true_peak=true_peak,
                sample_rate=sample_rate,
            )
        )
        return {"mode": "two_pass_linear", **measured}

    # Single-pass fallback for ultra-quiet/synthetic clips
    _run_ffmpeg(
        [
            "ffmpeg",
            "-hide_banner",
            "-y",
            "-i",
            str(input_wav),
            "-af",
            f"loudnorm=I={target_lufs}:TP={true_peak}:LRA=11",
            "-ar",
            str(sample_rate),
            "-ac",
            "2",
            str(output_wav),
        ]
    )
    return {"mode": "single_pass_fallback"}


def _fmt_ts(sec: float, *, vtt: bool) -> str:
    ms_total = max(0, int(round(sec * 1000.0)))
    hrs, rem = divmod(ms_total, 3_600_000)
    mins, rem = divmod(rem, 60_000)
    secs, ms = divmod(rem, 1_000)
    sep = "." if vtt else ","
    return f"{hrs:02d}:{mins:02d}:{secs:02d}{sep}{ms:03d}"


def write_captions(
    entries: list[dict[str, Any]],
    output_dir: Path,
    job_id: str,
    formats: list[str],
) -> list[str]:
    """Write .srt and/or .vtt captions using cumulative exact clip durations."""
    output_dir.mkdir(parents=True, exist_ok=True)
    written: list[str] = []
    fmts = {f.lower().lstrip(".") for f in formats}

    if "srt" in fmts:
        lines: list[str] = []
        cursor = 0.0
        for idx, entry in enumerate(entries, start=1):
            dur = float(entry["duration_sec"])
            text = str(entry["text"]).strip()
            lines.append(str(idx))
            lines.append(f"{_fmt_ts(cursor, vtt=False)} --> {_fmt_ts(cursor + dur, vtt=False)}")
            lines.append(text)
            lines.append("")
            cursor += dur
        srt_path = output_dir / f"{job_id}.srt"
        srt_path.write_text("\n".join(lines), encoding="utf-8")
        written.append(str(srt_path))

    if "vtt" in fmts:
        lines = ["WEBVTT", ""]
        cursor = 0.0
        for entry in entries:
            dur = float(entry["duration_sec"])
            text = str(entry["text"]).strip()
            lines.append(f"{_fmt_ts(cursor, vtt=True)} --> {_fmt_ts(cursor + dur, vtt=True)}")
            lines.append(text)
            lines.append("")
            cursor += dur
        vtt_path = output_dir / f"{job_id}.vtt"
        vtt_path.write_text("\n".join(lines), encoding="utf-8")
        written.append(str(vtt_path))

    return written


def _concat_list_file(paths: list[Path], list_path: Path) -> None:
    lines = []
    for p in paths:
        escaped = str(p.resolve()).replace("'", "'\\''")
        lines.append(f"file '{escaped}'")
    list_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def assemble_clips(
    clip_entries: list[dict[str, Any]],
    output_dir: Path,
    *,
    job_id: str,
    target_lufs: float = -16.0,
    true_peak: float = -1.5,
    captions: list[str] | None = None,
    crf: int = 18,
    sample_rate: int = 48000,
    trim_silence: bool = False,
) -> dict[str, Any]:
    """Normalize clips to 1080p@30fps CFR BT.709, optional speech-trim & PiP slides, concat, two-pass loudnorm, captions."""
    if not clip_entries:
        raise ValueError("assemble_clips requires at least one clip entry")

    output_dir.mkdir(parents=True, exist_ok=True)
    norm_dir = output_dir / "norm"
    norm_dir.mkdir(parents=True, exist_ok=True)

    norm_paths: list[Path] = []
    wav_paths: list[Path] = []
    caption_entries: list[dict[str, Any]] = []
    clip_durations: dict[str, float] = {}

    for entry in clip_entries:
        beat_id = str(entry["beat_id"])
        role = str(entry.get("role") or "body")
        src = Path(entry["clip_path"])
        if not src.exists():
            raise FileNotFoundError(f"Clip missing for assembly: {src}")
        if "trim_window" in entry:
            trim_win = entry["trim_window"]
        else:
            trim_win = compute_speech_trim_window(src, role=role) if trim_silence else None
        bg_video = Path(entry["bg_video"]) if entry.get("bg_video") else None
        slide_png = Path(entry["slide_png"]) if entry.get("slide_png") else None
        pip_mask_png = Path(entry["pip_mask_png"]) if entry.get("pip_mask_png") else None

        norm_mp4 = norm_dir / f"{beat_id}_norm.mp4"
        normalize_clip(
            src,
            norm_mp4,
            crf=crf,
            sample_rate=sample_rate,
            trim_start=trim_win[0] if trim_win else None,
            trim_end=trim_win[1] if trim_win else None,
            bg_video=bg_video,
            slide_png=slide_png,
            pip_mask_png=pip_mask_png,
            pip_diameter=int(entry.get("pip_diameter") or 264),
            pip_caption_safe_pct=float(entry.get("pip_caption_safe_pct") or 14.0),
        )
        dur = _probe_video_duration_sec(norm_mp4)
        clip_durations[beat_id] = dur

        # Extract video-only stream-copy segment so concat demuxer uses exact video duration
        # instead of AAC-padded container duration (prevents 26ms seam gaps / non-CFR avg_frame_rate).
        norm_v = norm_dir / f"{beat_id}_v.mp4"
        _run_ffmpeg(
            [
                "ffmpeg",
                "-hide_banner",
                "-y",
                "-i",
                str(norm_mp4),
                "-map",
                "0:v:0",
                "-an",
                "-c:v",
                "copy",
                *BT709_COLOR_ARGS,
                str(norm_v),
            ]
        )
        norm_paths.append(norm_v)

        wav_path = norm_dir / f"{beat_id}.wav"
        fade_out_st = max(0.0, dur - 0.005)
        _run_ffmpeg(
            [
                "ffmpeg",
                "-hide_banner",
                "-y",
                "-i",
                str(norm_mp4),
                "-vn",
                "-af",
                f"apad,atrim=0:{dur:.6f},afade=t=in:st=0:d=0.005,afade=t=out:st={fade_out_st:.6f}:d=0.005",
                "-ac",
                "2",
                "-ar",
                str(sample_rate),
                "-c:a",
                "pcm_s16le",
                str(wav_path),
            ]
        )
        wav_paths.append(wav_path)
        caption_entries.append({"beat_id": beat_id, "duration_sec": dur, "text": str(entry.get("text", ""))})

    video_only = output_dir / "video_only.mp4"
    if len(norm_paths) == 1:
        _run_ffmpeg(
            [
                "ffmpeg",
                "-hide_banner",
                "-y",
                "-i",
                str(norm_paths[0]),
                "-an",
                "-c:v",
                "copy",
                *BT709_COLOR_ARGS,
                str(video_only),
            ]
        )
    else:
        vlist = norm_dir / "video_concat.txt"
        _concat_list_file(norm_paths, vlist)
        _run_ffmpeg(
            [
                "ffmpeg",
                "-hide_banner",
                "-y",
                "-f",
                "concat",
                "-safe",
                "0",
                "-i",
                str(vlist),
                "-an",
                "-c:v",
                "copy",
                *BT709_COLOR_ARGS,
                str(video_only),
            ]
        )

    master_raw_wav = output_dir / "master_raw.wav"
    if len(wav_paths) == 1:
        _run_ffmpeg(
            [
                "ffmpeg",
                "-hide_banner",
                "-y",
                "-i",
                str(wav_paths[0]),
                "-c:a",
                "pcm_s16le",
                str(master_raw_wav),
            ]
        )
    else:
        alist = norm_dir / "audio_concat.txt"
        _concat_list_file(wav_paths, alist)
        _run_ffmpeg(
            [
                "ffmpeg",
                "-hide_banner",
                "-y",
                "-f",
                "concat",
                "-safe",
                "0",
                "-i",
                str(alist),
                "-c:a",
                "pcm_s16le",
                str(master_raw_wav),
            ]
        )

    master_norm_wav = output_dir / "master_norm.wav"
    loudnorm_stats = run_two_pass_loudnorm(
        master_raw_wav,
        master_norm_wav,
        target_lufs=target_lufs,
        true_peak=true_peak,
        sample_rate=sample_rate,
    )

    final_mp4 = output_dir / f"{job_id}_final.mp4"
    _run_ffmpeg(
        [
            "ffmpeg",
            "-hide_banner",
            "-y",
            "-i",
            str(video_only),
            "-i",
            str(master_norm_wav),
            "-map",
            "0:v:0",
            "-map",
            "1:a:0",
            "-c:v",
            "copy",
            *BT709_COLOR_ARGS,
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-ar",
            str(sample_rate),
            "-ac",
            "2",
            "-movflags",
            "+faststart",
            "-shortest",
            str(final_mp4),
        ]
    )

    written_captions = write_captions(caption_entries, output_dir, job_id, captions or [])
    return {
        "final_video_path": str(final_mp4),
        "captions": written_captions,
        "clip_durations": clip_durations,
        "loudnorm_stats": loudnorm_stats,
    }
