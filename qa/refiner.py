from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

LESSONS_PATH = Path(__file__).resolve().parent / "lessons.json"

# Deterministic category -> fix rules used by RefinerAgent
FIX_RULES: dict[str, dict[str, Any]] = {
    "luma_color_jump": {
        "action": "lock_beat1_anchor_and_broadcast_cut",
        "patch": {"seam_mode": "broadcast_cut"},
        "prompt_append": "exact same studio background, lighting, exposure, and wardrobe as IntroStudioAnchor",
    },
    "freeze_or_black_frame": {
        "action": "trim_boundary_frames_and_force_cfr",
        "patch": {"force_cfr_fps": 30},
        "prompt_append": "continuous natural motion from first frame to final micro-pause, zero black frames",
    },
    "audio_pop_click": {
        "action": "zero_overlap_pcm_breath_padding",
        "patch": {"min_lead_pad_sec": 0.10, "min_tail_pad_sec": 0.24},
        "prompt_append": "clean vocal tail ending on a 0.4-second silent micro-pause",
    },
    "insufficient_silence_pad": {
        "action": "expand_silence_padding_bounds",
        "patch": {"min_lead_pad_sec": 0.12, "min_tail_pad_sec": 0.24},
        "prompt_append": "gentle pause before speaking and 0.4-second pause after final word",
    },
    "loudness_drift": {
        "action": "enforce_two_pass_linear_loudnorm",
        "patch": {"loudness_lufs": -16.0, "true_peak_dbtp": -1.5},
        "prompt_append": "steady microphone distance and consistent vocal volume",
    },
    "bgm_floor_detected": {
        "action": "enforce_zero_bgm_floor",
        "patch": {"background_music": False},
        "prompt_append": "zero background music, zero ambient noise, zero sound effects",
    },
    "av_sync_or_cfr_mismatch": {
        "action": "normalize_cfr_settb_48khz",
        "patch": {"video_timebase": "1/30000", "sample_rate_hz": 48000},
        "prompt_append": "",
    },
    "word_count_overflow": {
        "action": "tighten_beat_word_cap",
        "patch": {"max_beat_words": 34},
        "prompt_append": "calm unhurried 145 WPM cadence",
    },
}


def load_lessons(path: str | Path = LESSONS_PATH) -> dict[str, Any]:
    p = Path(path)
    if not p.exists():
        return {"schema": "qa_lessons.v1", "lessons": []}
    return json.loads(p.read_text(encoding="utf-8"))


def save_lessons(data: dict[str, Any], path: str | Path = LESSONS_PATH) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def load_active_lessons(path: str | Path = LESSONS_PATH) -> list[dict[str, Any]]:
    return [l for l in load_lessons(path).get("lessons", []) if l.get("active", True)]


def apply_lessons_to_payload(payload: dict[str, Any], lessons: list[dict[str, Any]]) -> dict[str, Any]:
    """Inject active lesson patches & prompt cues into a copy of a video_request.v1 payload."""
    updated = copy.deepcopy(payload)
    constraints = updated.setdefault("constraints", {})
    presenter = updated.setdefault("presenter", {})
    existing_cues = str(presenter.get("delivery_cues", "")).strip()
    cue_parts = [p.strip() for p in existing_cues.split(";") if p.strip()]

    for lesson in lessons:
        patch = lesson.get("patch") or {}
        if "seam_mode" in patch:
            constraints["seam_mode"] = patch["seam_mode"]
        if "background_music" in patch:
            constraints["background_music"] = patch["background_music"]
        if "loudness_lufs" in patch:
            constraints["loudness_lufs"] = patch["loudness_lufs"]
        if "true_peak_dbtp" in patch:
            constraints["true_peak_dbtp"] = patch["true_peak_dbtp"]

        append = str(lesson.get("prompt_append", "")).strip()
        if append and append not in existing_cues and append not in cue_parts:
            cue_parts.append(append)

    if cue_parts:
        presenter["delivery_cues"] = "; ".join(cue_parts)
    return updated


def refine_from_report(
    qa_report: dict[str, Any],
    lessons_path: str | Path = LESSONS_PATH,
) -> dict[str, Any]:
    """Map QA findings to deterministic fixes and persist newly learned lessons."""
    store = load_lessons(lessons_path)
    existing_by_cat: dict[str, dict[str, Any]] = {
        l["category"]: l for l in store.get("lessons", []) if "category" in l
    }

    findings = qa_report.get("findings") or []
    job_id = str(qa_report.get("job_id", "unknown"))
    applied_fixes: list[dict[str, Any]] = []
    added_or_updated: list[str] = []

    seen_categories: set[str] = set()
    for f in findings:
        if f.get("severity") != "error":
            continue
        cat = str(f.get("category", ""))
        if cat not in FIX_RULES or cat in seen_categories:
            continue
        seen_categories.add(cat)
        rule = FIX_RULES[cat]
        applied_fixes.append({"category": cat, **rule})

        if cat in existing_by_cat:
            existing_by_cat[cat]["hits"] = int(existing_by_cat[cat].get("hits", 1)) + 1
            existing_by_cat[cat]["source_job"] = job_id
            added_or_updated.append(existing_by_cat[cat]["id"])
        else:
            lesson_id = f"learned-{cat}"
            new_lesson = {
                "id": lesson_id,
                "category": cat,
                "action": rule["action"],
                "patch": rule["patch"],
                "prompt_append": rule["prompt_append"],
                "source_job": job_id,
                "hits": 1,
                "active": True,
                "note": f"Auto-recorded from QA failure in {job_id}: {f.get('detail', '')}",
            }
            store.setdefault("lessons", []).append(new_lesson)
            existing_by_cat[cat] = new_lesson
            added_or_updated.append(lesson_id)

    save_lessons(store, lessons_path)
    return {
        "job_id": job_id,
        "applied_fixes": applied_fixes,
        "lesson_ids_updated": added_or_updated,
        "failing_beat_ids": qa_report.get("failing_beat_ids", []),
    }
