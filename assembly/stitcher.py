from __future__ import annotations

from pathlib import Path
from typing import Any

from engine.models import BeatManifest

# Stage 1 normalization constants (enforced before xfade across all domains):
# - Lock 30fps CFR + 1/30000 timebase (raw Flow clips are 24fps / 90k tbn)
# - Explicitly convert and tag BT.709 (raw Flow clips mix smpte170m/bt709/iec61966-2-1)
STAGE1_VIDEO_FILTER = (
    "fps=30,settb=1/30000,scale=1920:1080:flags=lanczos,setsar=1,"
    "zscale=t=bt709:m=bt709:p=bt709:r=tv,format=yuv420p"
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
