from __future__ import annotations

import copy
import json
from pathlib import Path
import re
from typing import Any

QA_DIR = Path(__file__).resolve().parent
LESSONS_PATH = QA_DIR / "lessons.json"
GENERIC_LESSONS_PATH = QA_DIR / "lessons_generic.json"
DOMAIN_LESSONS_DIR = QA_DIR / "lessons_domains"

GENERIC_CATEGORIES = {
    "av_sync_or_cfr_mismatch",
    "audio_pop_click",
    "audio_clipping",
    "insufficient_silence_pad",
    "freeze_or_black_frame",
    "luma_color_jump",
    "loudness_drift",
    "crossfade_curve",
    "policy_or_ref_block",
    "resolution_upscale_jump",
    "color_tag_mismatch",
    "word_count_overflow",
    "speech_rate_too_fast",
    "script_drop_or_hallucination",
    "lip_sync_or_visual_artifact",
    "framing_or_mic_obstruction",
}

DOMAIN_CATEGORIES = {
    "brand_hygiene",
    "finance_chart_density",
    "pip_caption_clearance",
    "domain_wpm_cadence",
    "bgm_floor_detected",
    "episode_scope_or_duration",
    "single_topic_example_live_demo",
}

_DOMAIN_KEYWORDS = (
    "stockmarketbench",
    "tradetalk",
    "investor academy",
    "investor_academy",
    "formula",
    "financial",
    "finance",
    "ticker",
    "balance sheet",
    "chart label",
    "brand leak",
    "forbidden term",
    "caption clearance",
    "curriculum",
    "coherence principle",
    "mentor tone",
)

# Deterministic category -> fix rules used by RefinerAgent
FIX_RULES: dict[str, dict[str, Any]] = {
    "luma_color_jump": {
        "target_component": "assembly/stitcher.py",
        "fix_action": "lock_beat1_anchor_and_broadcast_cut",
        "patch": {"seam_mode": "broadcast_cut"},
        "prompt_append": "exact same studio background, lighting, exposure, and wardrobe as IntroStudioAnchor",
    },
    "freeze_or_black_frame": {
        "target_component": "assembly/stitcher.py",
        "fix_action": "trim_boundary_frames_and_force_cfr",
        "patch": {"force_cfr_fps": 30},
        "prompt_append": "continuous natural motion from first frame to final micro-pause, zero black frames",
    },
    "audio_pop_click": {
        "target_component": "assembly/stitcher.py",
        "fix_action": "zero_overlap_pcm_breath_padding",
        "patch": {"min_lead_pad_sec": 0.10, "min_tail_pad_sec": 0.24},
        "prompt_append": "clean vocal tail ending on a 0.4-second silent micro-pause",
    },
    "insufficient_silence_pad": {
        "target_component": "assembly/stitcher.py",
        "fix_action": "expand_silence_padding_bounds",
        "patch": {"min_lead_pad_sec": 0.12, "min_tail_pad_sec": 0.24},
        "prompt_append": "gentle pause before speaking and 0.4-second pause after final word",
    },
    "loudness_drift": {
        "target_component": "assembly/stitcher.py",
        "fix_action": "enforce_two_pass_linear_loudnorm",
        "patch": {"loudness_lufs": -16.0, "true_peak_dbtp": -1.5},
        "prompt_append": "steady microphone distance and consistent vocal volume",
    },
    "bgm_floor_detected": {
        "target_component": "qa/gates.py",
        "fix_action": "enforce_zero_bgm_floor",
        "patch": {"background_music": False},
        "prompt_append": "zero background music, zero ambient noise, zero sound effects",
    },
    "av_sync_or_cfr_mismatch": {
        "target_component": "assembly/stitcher.py",
        "fix_action": "normalize_cfr_settb_48khz",
        "patch": {"video_timebase": "1/30000", "sample_rate_hz": 48000},
        "prompt_append": "",
    },
    "crossfade_curve": {
        "target_component": "assembly/stitcher.py",
        "fix_action": "switch_to_equal_power_qsin_or_pcm_pad",
        "patch": {"seam_mode": "broadcast_cut"},
        "prompt_append": "",
    },
    "policy_or_ref_block": {
        "target_component": "adapters/avatar/flow_browser_pool.py",
        "fix_action": "strip_demographic_terms_and_use_image_anchor",
        "patch": {"aistudio_image_only": True},
        "prompt_append": "clean framing, neutral studio lighting",
    },
    "word_count_overflow": {
        "target_component": "engine/planner.py",
        "fix_action": "tighten_beat_word_cap",
        "patch": {"max_beat_words": 22, "max_clip_sec": 10},
        "prompt_append": "slow calm unhurried 130 WPM pace with natural pauses",
    },
    "speech_rate_too_fast": {
        "target_component": "engine/planner.py",
        "fix_action": "slow_target_wpm_and_shorten_beats",
        "patch": {"max_beat_words": 20, "target_wpm": 130},
        "prompt_append": "slow calm unhurried 130 WPM pace with natural pauses",
    },
    "script_drop_or_hallucination": {
        "target_component": "engine/planner.py",
        "fix_action": "cap_words_and_lock_verbatim_script",
        "patch": {"max_beat_words": 20},
        "prompt_append": "speak every scripted word verbatim then hold a quiet closing pause",
    },
    "lip_sync_or_visual_artifact": {
        "target_component": "adapters/avatar/gemini_web.py",
        "fix_action": "stabilize_framing_and_lip_motion",
        "patch": {},
        "prompt_append": "natural understated lip movement, locked tripod, steady lighting",
    },
    "framing_or_mic_obstruction": {
        "target_component": "adapters/avatar/gemini_web.py",
        "fix_action": "enforce_mic_below_chin_clearance",
        "patch": {},
        "prompt_append": "position studio microphone cleanly below chin level, never blocking mouth or face",
    },
    "audio_clipping": {
        "target_component": "assembly/stitcher.py",
        "fix_action": "enforce_true_peak_headroom",
        "patch": {"true_peak_dbtp": -1.5},
        "prompt_append": "steady microphone distance and balanced vocal volume",
    },
    "resolution_upscale_jump": {
        "target_component": "qa/watcher.py",
        "fix_action": "enforce_min_720p_fullscreen_beats",
        "patch": {"clip_res_intro_outro": "720p"},
        "prompt_append": "720p minimum native resolution for fullscreen presenter beats",
    },
    "color_tag_mismatch": {
        "target_component": "assembly/stitcher.py",
        "fix_action": "lock_bt709_stage1_color_tags",
        "patch": {},
        "prompt_append": "",
    },
    "brand_hygiene": {
        "target_component": "engine/planner.py",
        "fix_action": "enforce_brand_replacements_map",
        "patch": {"enforce_brand_replacements": True},
        "prompt_append": "refer exclusively to the approved public platform brand",
    },
    "finance_chart_density": {
        "target_component": "studio/src/EpisodeTimeline.tsx",
        "fix_action": "limit_card_labels_to_5_to_8_words",
        "patch": {"max_label_words": 8},
        "prompt_append": "",
    },
    "pip_caption_clearance": {
        "target_component": "studio/src/EpisodeTimeline.tsx",
        "fix_action": "enforce_pip_caption_clearance",
        "patch": {"pip_diameter_px": 264, "caption_safe_pct": 14},
        "prompt_append": "",
    },
    "domain_wpm_cadence": {
        "target_component": "engine/planner.py",
        "fix_action": "clamp_domain_wpm_cadence",
        "patch": {"target_wpm": 145},
        "prompt_append": "calm measured 145 WPM mentor tone",
    },
    "episode_scope_or_duration": {
        "target_component": "engine/planner.py",
        "fix_action": "enforce_micro_episode_duration_and_layman_pace",
        "patch": {"max_episode_sec": 120, "target_wpm": 130, "max_clip_sec": 10, "max_beat_words": 20},
        "prompt_append": "calm unhurried layman teacher pace, plain everyday words, zero rushing",
    },
    "single_topic_example_live_demo": {
        "target_component": "engine/planner.py",
        "fix_action": "enforce_focused_layman_example_structure",
        "patch": {"max_core_topics_per_episode": 2, "require_step_by_step_example": True, "layman_plain_english": True},
        "prompt_append": "teach 1 to 2 simple ideas with one concrete everyday example in plain layman English",
    },
}


def sanitize_domain_name(domain: str | None) -> str:
    raw = (domain or "general").strip().lower()
    cleaned = re.sub(r"[^a-z0-9_-]", "_", raw)
    return cleaned or "general"


def get_request_domain(payload: dict[str, Any]) -> str:
    explicit = payload.get("domain")
    if isinstance(explicit, str) and explicit.strip():
        return sanitize_domain_name(explicit)
    title = str((payload.get("content") or {}).get("title", "")).lower()
    job_id = str(payload.get("job_id", "")).lower()
    if any(k in title or k in job_id for k in ("stockmarketbench", "investor academy", "ep-1", "ep-2", "ep-3", "ep-4")):
        return "investor_academy"
    return "general"


def classify_lesson_scope(category: str, reason: str, domain: str) -> dict[str, Any]:
    """Route a QA finding to generic engine vs. domain-specific profile based on category & reason."""
    cat = (category or "").strip()
    reason_l = (reason or "").lower()
    rule = FIX_RULES.get(cat, {})
    target_component = str(rule.get("target_component", "engine/orchestrator.py"))
    dom = sanitize_domain_name(domain)

    # Explicit domain keywords override generic classification when issue is content/brand/pedagogy tied
    matched_kw = [kw for kw in _DOMAIN_KEYWORDS if kw in reason_l]
    if cat in DOMAIN_CATEGORIES:
        return {
            "scope": "domain",
            "domain": dom,
            "target_layer": "domain_profile",
            "target_component": target_component,
            "classification_rationale": f"Category '{cat}' is a domain-profile rule scoped to '{dom}'.",
        }
    if matched_kw and cat not in {"av_sync_or_cfr_mismatch", "freeze_or_black_frame", "audio_pop_click"}:
        return {
            "scope": "domain",
            "domain": dom,
            "target_layer": "domain_profile",
            "target_component": target_component,
            "classification_rationale": f"Reason matched domain keyword(s) {matched_kw[:3]}; scoped to '{dom}'.",
        }
    if cat in GENERIC_CATEGORIES:
        return {
            "scope": "generic",
            "domain": None,
            "target_layer": "generic_engine",
            "target_component": target_component,
            "classification_rationale": f"Category '{cat}' is a pipeline/media/sync issue that applies to all domains.",
        }
    return {
        "scope": "domain",
        "domain": dom,
        "target_layer": "domain_profile",
        "target_component": target_component,
        "classification_rationale": f"Unclassified category '{cat}' defaults safely to domain '{dom}' to prevent cross-domain leakage.",
    }


def _store_paths(lessons_dir: str | Path | None = None) -> tuple[Path, Path, Path]:
    base = Path(lessons_dir) if lessons_dir is not None else QA_DIR
    return base / "lessons.json", base / "lessons_generic.json", base / "lessons_domains"


def _read_store(path: Path, default_meta: dict[str, Any]) -> dict[str, Any]:
    if not path.exists():
        return {**default_meta, "lessons": []}
    return json.loads(path.read_text(encoding="utf-8"))


def _write_store(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def load_scoped_lessons(
    domain: str,
    *,
    lessons_dir: str | Path | None = None,
    include_generic: bool = True,
) -> list[dict[str, Any]]:
    """Load active generic lessons + ONLY active lessons matching `domain`."""
    _, generic_path, domains_dir = _store_paths(lessons_dir)
    dom = sanitize_domain_name(domain)
    out: list[dict[str, Any]] = []
    if include_generic:
        gen_data = _read_store(
            generic_path,
            {"schema": "qa_lessons_scoped.v1", "scope": "generic", "domain": None, "target_layer": "generic_engine"},
        )
        for lesson in gen_data.get("lessons", []):
            if lesson.get("status", "active") == "active" and lesson.get("active", True):
                out.append(lesson)

    dom_path = domains_dir / f"{dom}.json"
    if dom_path.exists():
        dom_data = _read_store(
            dom_path,
            {"schema": "qa_lessons_scoped.v1", "scope": "domain", "domain": dom, "target_layer": "domain_profile"},
        )
        for lesson in dom_data.get("lessons", []):
            if (
                lesson.get("status", "active") == "active"
                and lesson.get("active", True)
                and lesson.get("domain") in {dom, None}
            ):
                out.append(lesson)
    return out


def list_lessons_view(
    *,
    domain: str | None = None,
    lessons_dir: str | Path | None = None,
) -> dict[str, Any]:
    _, generic_path, domains_dir = _store_paths(lessons_dir)
    gen = _read_store(
        generic_path,
        {"schema": "qa_lessons_scoped.v1", "scope": "generic", "domain": None, "target_layer": "generic_engine"},
    ).get("lessons", [])
    domains: dict[str, list[dict[str, Any]]] = {}
    if domain:
        dom = sanitize_domain_name(domain)
        dp = domains_dir / f"{dom}.json"
        if dp.exists():
            domains[dom] = _read_store(dp, {"schema": "qa_lessons_scoped.v1", "scope": "domain", "domain": dom}).get("lessons", [])
        else:
            domains[dom] = []
    elif domains_dir.exists():
        for dp in sorted(domains_dir.glob("*.json")):
            domains[dp.stem] = _read_store(dp, {"schema": "qa_lessons_scoped.v1", "scope": "domain", "domain": dp.stem}).get("lessons", [])
    return {"generic": gen, "domains": domains}


def load_active_lessons(path: str | Path = LESSONS_PATH, *, domain: str | None = None) -> list[dict[str, Any]]:
    """Backward-compatible loader. Supports index files, scoped dirs, or legacy single-file stores."""
    p = Path(path)
    if not p.exists():
        return []
    data = json.loads(p.read_text(encoding="utf-8"))
    if data.get("schema") == "qa_lessons_index.v1":
        return load_scoped_lessons(domain or "investor_academy", lessons_dir=p.parent)
    return [l for l in data.get("lessons", []) if l.get("status", "active") == "active" and l.get("active", True)]


def apply_lessons_to_payload(payload: dict[str, Any], lessons: list[dict[str, Any]]) -> dict[str, Any]:
    """Inject active lesson patches & prompt cues into a copy of a video_request.v1 payload."""
    updated = copy.deepcopy(payload)
    constraints = updated.setdefault("constraints", {})
    duration = updated.setdefault("duration", {})
    presenter = updated.setdefault("presenter", {})
    taste = updated.setdefault("taste", {})
    pip = taste.setdefault("pip", {})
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
        if "clip_res_intro_outro" in patch:
            constraints["clip_res_intro_outro"] = patch["clip_res_intro_outro"]
        if "max_episode_sec" in patch:
            cap = float(patch["max_episode_sec"])
            if isinstance(duration.get("max_sec"), (int, float)):
                duration["max_sec"] = min(float(duration["max_sec"]), cap)
            if isinstance(duration.get("target_sec"), (int, float)):
                duration["target_sec"] = min(float(duration["target_sec"]), cap)
            if isinstance(duration.get("min_sec"), (int, float)) and isinstance(duration.get("target_sec"), (int, float)):
                duration["min_sec"] = min(float(duration["min_sec"]), float(duration["target_sec"]))
        if "max_clip_sec" in patch:
            cur_cap = duration.get("max_clip_sec")
            new_cap = float(patch["max_clip_sec"])
            duration["max_clip_sec"] = min(float(cur_cap), new_cap) if isinstance(cur_cap, (int, float)) else new_cap
        if "max_beat_words" in patch:
            cur_w = duration.get("max_beat_words")
            new_w = int(patch["max_beat_words"])
            duration["max_beat_words"] = min(int(cur_w), new_w) if isinstance(cur_w, int) else new_w
        if "target_wpm" in patch:
            target = max(100, min(200, float(patch["target_wpm"])))
            cur_wpm = duration.get("target_wpm")
            duration["target_wpm"] = min(float(cur_wpm), target) if isinstance(cur_wpm, (int, float)) else target
        if "pip_diameter_px" in patch:
            pip["diameter_px"] = patch["pip_diameter_px"]
        if "caption_safe_pct" in patch:
            pip["caption_safe_pct"] = patch["caption_safe_pct"]

        append = str(lesson.get("prompt_append", "")).strip()
        if append and append not in existing_cues and append not in cue_parts:
            cue_parts.append(append)

    if cue_parts:
        presenter["delivery_cues"] = "; ".join(cue_parts)
    return updated


def _update_index_file(index_path: Path, domain: str | None) -> None:
    idx = _read_store(
        index_path,
        {
            "schema": "qa_lessons_index.v1",
            "generic_store": "qa/lessons_generic.json",
            "domain_stores": {},
        },
    )
    if domain:
        idx.setdefault("domain_stores", {})[domain] = f"qa/lessons_domains/{domain}.json"
    _write_store(index_path, idx)


def refine_from_report(
    qa_report: dict[str, Any],
    *,
    domain: str = "investor_academy",
    run_id: str | None = None,
    lessons_path: str | Path = LESSONS_PATH,
    lessons_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Classify each QA error into generic vs. domain scope and persist in the right store."""
    if lessons_dir is not None:
        base_dir = Path(lessons_dir)
    else:
        lp = Path(lessons_path)
        base_dir = lp.parent if lp.name == "lessons.json" else lp.parent

    index_path, generic_path, domains_dir = _store_paths(base_dir)
    dom = sanitize_domain_name(domain)
    job_id = str(qa_report.get("job_id", "unknown"))
    evidence_run_id = run_id or job_id
    findings = qa_report.get("findings") or []

    applied_fixes: list[dict[str, Any]] = []
    added_or_updated: list[str] = []
    scope_decisions: list[dict[str, Any]] = []
    seen_categories: set[str] = set()

    for f in findings:
        if f.get("severity") != "error":
            continue
        cat = str(f.get("category", ""))
        if not cat or cat in seen_categories:
            continue
        seen_categories.add(cat)
        reason = str(f.get("detail", "") or f.get("reason", ""))
        decision = classify_lesson_scope(cat, reason, dom)
        rule = FIX_RULES.get(
            cat,
            {
                "target_component": decision["target_component"],
                "fix_action": "manual_review_required",
                "patch": {},
                "prompt_append": "",
            },
        )
        scope_decisions.append({"issue_category": cat, "reason": reason, **decision})
        applied_fixes.append({"category": cat, **decision, **rule})

        if decision["scope"] == "generic":
            store_path = generic_path
            store_meta = {
                "schema": "qa_lessons_scoped.v1",
                "scope": "generic",
                "domain": None,
                "target_layer": "generic_engine",
            }
            lesson_id = f"generic-{cat}"
            lesson_domain = None
        else:
            store_path = domains_dir / f"{dom}.json"
            store_meta = {
                "schema": "qa_lessons_scoped.v1",
                "scope": "domain",
                "domain": dom,
                "target_layer": "domain_profile",
            }
            lesson_id = f"domain-{dom}-{cat}"
            lesson_domain = dom

        store = _read_store(store_path, store_meta)
        existing = next(
            (l for l in store.get("lessons", []) if l.get("issue_category") == cat or l.get("category") == cat),
            None,
        )
        if existing is not None:
            existing["hits"] = int(existing.get("hits", 1)) + 1
            existing["evidence_run_id"] = evidence_run_id
            existing["reason"] = reason or existing.get("reason", "")
            existing["classification_rationale"] = decision["classification_rationale"]
            added_or_updated.append(str(existing["id"]))
        else:
            new_lesson = {
                "id": lesson_id,
                "scope": decision["scope"],
                "domain": lesson_domain,
                "target_layer": decision["target_layer"],
                "issue_category": cat,
                "reason": reason,
                "classification_rationale": decision["classification_rationale"],
                "target_component": decision["target_component"],
                "fix_action": rule["fix_action"],
                "patch": rule["patch"],
                "prompt_append": rule["prompt_append"],
                "status": "active",
                "evidence_run_id": evidence_run_id,
                "hits": 1,
            }
            store.setdefault("lessons", []).append(new_lesson)
            added_or_updated.append(lesson_id)

        _write_store(store_path, store)
        if decision["scope"] == "domain":
            _update_index_file(index_path, dom)

    return {
        "job_id": job_id,
        "domain": dom,
        "applied_fixes": applied_fixes,
        "lesson_ids_updated": added_or_updated,
        "scope_decisions": scope_decisions,
        "failing_beat_ids": qa_report.get("failing_beat_ids", []),
    }
