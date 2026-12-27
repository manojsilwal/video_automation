from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

from engine.models import BeatManifest

# Default thresholds tuned for 1080p/30fps talking-head + Remotion canvas lessons
DEFAULT_THRESHOLDS: dict[str, float] = {
    "duration_tolerance_sec": 0.05,
    "max_luma_delta": 18.0,
    "max_hist_delta": 0.22,
    "black_frame_luma": 4.0,
    "freeze_frame_diff": 0.002,
    "max_pop_spike_db": 12.0,
    "min_lead_pad_sec": 0.10,
    "min_tail_pad_sec": 0.14,
    "loudness_tolerance_lu": 1.0,
    "max_bgm_floor_db": -45.0,
    "min_fullscreen_width": 1280.0,
    "min_fullscreen_height": 720.0,
}


@dataclass(frozen=True)
class JoinBoundarySample:
    """Measured visual + audio metrics around a single cut window [t-0.1s, t+0.1s]."""

    beat_id: str
    next_beat_id: str
    timestamp_sec: float
    luma_before: float = 110.0
    luma_after: float = 112.0
    hist_delta: float = 0.04
    frame_diff: float = 0.05
    seam_action: str = "broadcast_cut_1.00x_to_1.07x"
    boundary_peak_delta_db: float = 2.0
    lead_pad_sec: float = 0.12
    tail_pad_sec: float = 0.24
    integrated_lufs: float = -16.0
    noise_floor_db: float = -60.0


@dataclass(frozen=True)
class QAFinding:
    timestamp_sec: float
    severity: str  # "error" | "warning" | "info"
    category: str
    beat_id: str
    detail: str


@dataclass(frozen=True)
class WatchReport:
    job_id: str
    passed: bool
    expected_duration_sec: float
    measured_duration_sec: float
    av_sync_delta_sec: float
    findings: list[QAFinding] = field(default_factory=list)
    failing_beat_ids: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def expected_merged_duration(clip_durations_sec: list[float], xfade_sec: float = 0.0) -> float:
    """Exact merged duration formula: sum(durs) - (N - 1) * xfade_d."""
    if not clip_durations_sec:
        return 0.0
    n = len(clip_durations_sec)
    return round(sum(clip_durations_sec) - max(0, n - 1) * xfade_sec, 4)


def check_fullscreen_clip_resolution(
    beat_id: str,
    width: int,
    height: int,
    role: str,
    *,
    min_width: int = 1280,
    min_height: int = 720,
) -> list[QAFinding]:
    """Flag fullscreen intro/outro presenter clips below 720p (prevents 360p->1080p blur jump)."""
    if role not in {"intro", "outro", "fullscreen"}:
        return []
    if width < min_width or height < min_height:
        return [
            QAFinding(
                timestamp_sec=0.0,
                severity="error",
                category="resolution_upscale_jump",
                beat_id=beat_id,
                detail=(
                    f"fullscreen {role} beat is {width}x{height} (< {min_width}x{min_height} minimum); "
                    "regenerate at 720p+ to avoid 3x upscale blur"
                ),
            )
        ]
    return []


def check_color_tags(
    probe: dict[str, Any],
    *,
    expected_colorspace: str = "bt709",
    expected_primaries: str = "bt709",
    expected_transfer: str = "bt709",
) -> list[QAFinding]:
    """Validate explicit BT.709 color tags (catches mixed smpte170m/bt709/iec61966-2-1)."""
    streams = probe.get("streams") or []
    v_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
    if v_stream is None:
        return []

    findings: list[QAFinding] = []
    checks = [
        ("color_space", expected_colorspace),
        ("color_primaries", expected_primaries),
        ("color_transfer", expected_transfer),
    ]
    for field_name, expected in checks:
        actual = v_stream.get(field_name)
        if actual != expected:
            findings.append(
                QAFinding(
                    timestamp_sec=0.0,
                    severity="error",
                    category="color_tag_mismatch",
                    beat_id="episode",
                    detail=f"{field_name}={actual!r} != {expected!r} (lock bt709 in Stage 1 normalization)",
                )
            )
    return findings


def check_ffprobe_schema(
    probe: dict[str, Any],
    *,
    expected_width: int = 1920,
    expected_height: int = 1080,
    expected_fps: str = "30/1",
    expected_pix_fmt: str = "yuv420p",
    expected_sample_rate: int = 48000,
    expected_channels: int = 2,
    expected_colorspace: str = "bt709",
) -> list[QAFinding]:
    """Validate normalized output stream metadata against broadcast CFR and BT.709 requirements."""
    findings: list[QAFinding] = []
    streams = probe.get("streams") or []
    v_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
    a_stream = next((s for s in streams if s.get("codec_type") == "audio"), None)

    if v_stream is None:
        findings.append(QAFinding(0.0, "error", "av_sync_or_cfr_mismatch", "episode", "missing video stream"))
    else:
        if (v_stream.get("width"), v_stream.get("height")) != (expected_width, expected_height):
            findings.append(
                QAFinding(
                    0.0,
                    "error",
                    "av_sync_or_cfr_mismatch",
                    "episode",
                    f"resolution={v_stream.get('width')}x{v_stream.get('height')} != {expected_width}x{expected_height}",
                )
            )
        if v_stream.get("r_frame_rate") != expected_fps or v_stream.get("avg_frame_rate") != expected_fps:
            findings.append(
                QAFinding(
                    0.0,
                    "error",
                    "av_sync_or_cfr_mismatch",
                    "episode",
                    f"non-CFR fps r={v_stream.get('r_frame_rate')} avg={v_stream.get('avg_frame_rate')}",
                )
            )
        if v_stream.get("pix_fmt") != expected_pix_fmt:
            findings.append(
                QAFinding(
                    0.0,
                    "error",
                    "av_sync_or_cfr_mismatch",
                    "episode",
                    f"pix_fmt={v_stream.get('pix_fmt')} != {expected_pix_fmt}",
                )
            )
        # Flag mismatched color metadata whenever any color tag is present on the stream.
        for field_name in ("color_space", "color_primaries", "color_transfer"):
            actual = v_stream.get(field_name)
            if actual is not None and actual != expected_colorspace:
                findings.append(
                    QAFinding(
                        0.0,
                        "error",
                        "color_tag_mismatch",
                        "episode",
                        f"{field_name}={actual!r} != {expected_colorspace!r} (lock bt709 in Stage 1 normalization)",
                    )
                )

    if a_stream is None:
        findings.append(QAFinding(0.0, "error", "av_sync_or_cfr_mismatch", "episode", "missing audio stream"))
    else:
        if int(a_stream.get("sample_rate", 0)) != expected_sample_rate:
            findings.append(
                QAFinding(
                    0.0,
                    "error",
                    "av_sync_or_cfr_mismatch",
                    "episode",
                    f"sample_rate={a_stream.get('sample_rate')} != {expected_sample_rate}",
                )
            )
        if int(a_stream.get("channels", 0)) != expected_channels:
            findings.append(
                QAFinding(
                    0.0,
                    "error",
                    "av_sync_or_cfr_mismatch",
                    "episode",
                    f"channels={a_stream.get('channels')} != {expected_channels}",
                )
            )

    return findings


def watch_boundaries(
    manifest: BeatManifest,
    samples: list[JoinBoundarySample],
    *,
    measured_duration_sec: float | None = None,
    xfade_sec: float = 0.0,
    target_lufs: float = -16.0,
    zero_bgm: bool = True,
    probe: dict[str, Any] | None = None,
    thresholds: dict[str, float] | None = None,
) -> WatchReport:
    """Audit every cut boundary (t-0.1s..t+0.1s), audio seam, and exact A/V duration."""
    th = {**DEFAULT_THRESHOLDS, **(thresholds or {})}
    findings: list[QAFinding] = []

    clip_durs = [b.estimated_sec for b in manifest.beats]
    exp_dur = expected_merged_duration(clip_durs, xfade_sec=xfade_sec)
    meas_dur = exp_dur if measured_duration_sec is None else round(measured_duration_sec, 4)
    sync_delta = round(abs(meas_dur - exp_dur), 4)

    if sync_delta > th["duration_tolerance_sec"]:
        findings.append(
            QAFinding(
                timestamp_sec=meas_dur,
                severity="error",
                category="av_sync_or_cfr_mismatch",
                beat_id="episode",
                detail=f"duration delta {sync_delta:.4f}s exceeds {th['duration_tolerance_sec']:.2f}s (expected {exp_dur:.4f}s, got {meas_dur:.4f}s)",
            )
        )

    if probe is not None:
        findings.extend(check_ffprobe_schema(probe))

    for s in samples:
        luma_delta = abs(s.luma_after - s.luma_before)
        if luma_delta > th["max_luma_delta"] or s.hist_delta > th["max_hist_delta"]:
            findings.append(
                QAFinding(
                    timestamp_sec=s.timestamp_sec,
                    severity="error",
                    category="luma_color_jump",
                    beat_id=s.next_beat_id,
                    detail=f"cut {s.beat_id}->{s.next_beat_id}: luma_delta={luma_delta:.1f}, hist_delta={s.hist_delta:.3f}",
                )
            )

        if s.luma_after < th["black_frame_luma"] or s.luma_before < th["black_frame_luma"]:
            findings.append(
                QAFinding(
                    timestamp_sec=s.timestamp_sec,
                    severity="error",
                    category="freeze_or_black_frame",
                    beat_id=s.next_beat_id,
                    detail=f"black frame detected at seam (luma before={s.luma_before:.1f}, after={s.luma_after:.1f})",
                )
            )
        elif s.frame_diff < th["freeze_frame_diff"]:
            findings.append(
                QAFinding(
                    timestamp_sec=s.timestamp_sec,
                    severity="error",
                    category="freeze_or_black_frame",
                    beat_id=s.next_beat_id,
                    detail=f"frozen frame detected at seam (frame_diff={s.frame_diff:.4f})",
                )
            )

        if s.seam_action == "morph" and (luma_delta > th["max_luma_delta"] * 0.7 or s.hist_delta > 0.14):
            findings.append(
                QAFinding(
                    timestamp_sec=s.timestamp_sec,
                    severity="warning",
                    category="luma_color_jump",
                    beat_id=s.next_beat_id,
                    detail="high-delta seam used optical-flow morph; prefer broadcast_cut_1.00x_to_1.07x",
                )
            )

        if s.boundary_peak_delta_db > th["max_pop_spike_db"]:
            findings.append(
                QAFinding(
                    timestamp_sec=s.timestamp_sec,
                    severity="error",
                    category="audio_pop_click",
                    beat_id=s.next_beat_id,
                    detail=f"pop/click spike {s.boundary_peak_delta_db:.1f} dB at cut boundary",
                )
            )

        if s.lead_pad_sec < th["min_lead_pad_sec"] or s.tail_pad_sec < th["min_tail_pad_sec"]:
            findings.append(
                QAFinding(
                    timestamp_sec=s.timestamp_sec,
                    severity="error",
                    category="insufficient_silence_pad",
                    beat_id=s.beat_id,
                    detail=f"padding too tight (lead={s.lead_pad_sec:.2f}s, tail={s.tail_pad_sec:.2f}s)",
                )
            )

        if abs(s.integrated_lufs - target_lufs) > th["loudness_tolerance_lu"]:
            findings.append(
                QAFinding(
                    timestamp_sec=s.timestamp_sec,
                    severity="error",
                    category="loudness_drift",
                    beat_id=s.next_beat_id,
                    detail=f"integrated loudness {s.integrated_lufs:.1f} LUFS deviates from {target_lufs:.1f} LUFS",
                )
            )

        if zero_bgm and s.noise_floor_db > th["max_bgm_floor_db"]:
            findings.append(
                QAFinding(
                    timestamp_sec=s.timestamp_sec,
                    severity="error",
                    category="bgm_floor_detected",
                    beat_id=s.next_beat_id,
                    detail=f"noise floor {s.noise_floor_db:.1f} dB exceeds zero-BGM threshold {th['max_bgm_floor_db']:.1f} dB",
                )
            )

    errors = [f for f in findings if f.severity == "error"]
    failing_ids = sorted({f.beat_id for f in errors if f.beat_id != "episode"})
    return WatchReport(
        job_id=manifest.job_id,
        passed=(len(errors) == 0),
        expected_duration_sec=exp_dur,
        measured_duration_sec=meas_dur,
        av_sync_delta_sec=sync_delta,
        findings=findings,
        failing_beat_ids=failing_ids,
    )


def synthetic_healthy_samples(manifest: BeatManifest) -> list[JoinBoundarySample]:
    """Generate baseline healthy boundary samples for dry-run validation."""
    samples: list[JoinBoundarySample] = []
    t = 0.0
    for prev_b, next_b in zip(manifest.beats, manifest.beats[1:]):
        t = round(t + prev_b.estimated_sec, 3)
        samples.append(
            JoinBoundarySample(
                beat_id=prev_b.beat_id,
                next_beat_id=next_b.beat_id,
                timestamp_sec=t,
                seam_action="broadcast_cut_1.00x_to_1.07x" if prev_b.chapter != next_b.chapter else "adaptive_auto",
                tail_pad_sec=0.42 if prev_b.chapter != next_b.chapter else 0.18,
            )
        )
    return samples
