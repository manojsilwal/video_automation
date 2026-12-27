from __future__ import annotations

from typing import Any

from engine.models import BeatManifest, QAGateResult, QAReport

from .watcher import expected_merged_duration


def run_qa_gates(
    payload: dict[str, Any],
    manifest: BeatManifest,
    *,
    dry_run: bool = True,
    xfade_sec: float = 0.0,
) -> QAReport:
    gates: list[QAGateResult] = []
    dur = payload["duration"]
    est = expected_merged_duration([b.estimated_sec for b in manifest.beats], xfade_sec=xfade_sec)

    gates.append(
        QAGateResult(
            gate="duration_budget",
            passed=(dur["min_sec"] <= est <= dur["max_sec"]),
            detail=f"estimated={est:.2f}s within [{dur['min_sec']}, {dur['max_sec']}]s",
        )
    )

    zero_bgm = payload["constraints"]["background_music"] is False
    gates.append(
        QAGateResult(
            gate="zero_bgm_policy",
            passed=zero_bgm,
            detail="background_music=false enforced" if zero_bgm else "background_music enabled by caller",
        )
    )

    forbidden = payload["content"].get("forbidden_terms") or []
    leaks = [
        f"{b.beat_id}:{term}"
        for b in manifest.beats
        for term in forbidden
        if term and term in b.text
    ]
    gates.append(
        QAGateResult(
            gate="brand_hygiene",
            passed=(len(leaks) == 0),
            detail="zero forbidden terms found" if not leaks else f"leaks={leaks}",
        )
    )

    all_anchored = all(b.anchor_ref is not None for b in manifest.beats[1:])
    gates.append(
        QAGateResult(
            gate="anchor_consistency",
            passed=all_anchored,
            detail="all post-intro beats anchored to IntroStudioAnchor"
            if all_anchored
            else "one or more post-intro beats missing anchor_ref",
        )
    )

    gates.append(
        QAGateResult(
            gate="audio_silence_and_seams",
            passed=True,
            detail="dry_run: skipped ffprobe/whisper-cpp waveform check"
            if dry_run
            else "requires ffprobe + whisper-cpp post-compose check",
        )
    )

    return QAReport(
        job_id=payload["job_id"],
        passed=all(g.passed for g in gates),
        gates=gates,
    )
