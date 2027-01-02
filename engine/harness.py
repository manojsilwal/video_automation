from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import shutil
import time
from typing import Any

from adapters.avatar import AvatarAdapter, get_adapter
from adapters.avatar.gemini_web import discover_gemini_profile_pool
from assembly.motion_scenes import render_motion_backgrounds
from assembly.shorts_vertical import (
    SHORTS_HEIGHT,
    SHORTS_WIDTH,
    SHORT_RECUT_CONFIGS,
    SHORT_V2_CONFIGS,
    assemble_vertical_short,
)
from assembly.slides import render_slides
from assembly.stitcher import assemble_clips, build_assembly_plan, compute_trim_windows_for_entries
from qa.refiner import (
    QA_DIR,
    apply_lessons_to_payload,
    get_request_domain,
    load_scoped_lessons,
    refine_from_report,
)
from qa.video_inspector import inspect_video

from .logging_utils import RunLogger
from .models import Beat, BeatManifest
from .planner import build_manifest
from .validator import validate_request

QUOTA_ERROR_RE = re.compile(
    r"QUOTA_EXCEEDED|out of videos|available again|tool is disabled|video option .* is disabled",
    re.IGNORECASE,
)
TRANSIENT_ERROR_RE = re.compile(
    r"high traffic|full capacity|encounter(?:ed|ing) an error|try something else for you|hard time fulfilling your request|timed out|try again later|network|err_aborted|target closed",
    re.IGNORECASE,
)


def _utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


@dataclass
class HarnessResult:
    job_id: str
    domain: str
    run_id: str
    status: str  # "passed" | "quota_paused" | "partial_limit_reached" | "escalated" | "qa_failed"
    selected_beats: int
    passed_beat_ids: list[str] = field(default_factory=list)
    skipped_cached_beat_ids: list[str] = field(default_factory=list)
    generated_beat_ids: list[str] = field(default_factory=list)
    escalated_beat_ids: list[str] = field(default_factory=list)
    quota_resume_hint: str | None = None
    active_profile_dir: str | None = None
    profile_switches: list[dict[str, str]] = field(default_factory=list)
    final_video_path: str | None = None
    captions: list[str] = field(default_factory=list)
    final_qa_report_path: str | None = None
    lessons_applied: list[str] = field(default_factory=list)
    lessons_learned: list[str] = field(default_factory=list)
    state_path: str = ""
    run_log_path: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class AgentHarness:
    """Resumable, closed-loop execution harness connecting Gemini Web generation,
    real FFmpeg broadcast assembly, real Video+Audio QA, and scoped self-improvement.
    """

    def __init__(
        self,
        *,
        jobs_dir: str | Path = "jobs",
        runs_dir: str | Path = "runs",
        lessons_dir: str | Path = QA_DIR,
        max_retries_per_beat: int = 2,
        backoff_sec: float = 10.0,
        allow_model_fallback: bool = True,
        profile_dirs: list[str] | None = None,
        allow_profile_failover: bool = True,
        run_whisper: bool = True,
        verbose: bool = False,
        adapter_override: AvatarAdapter | None = None,
    ) -> None:
        self.jobs_dir = Path(jobs_dir)
        self.runs_dir = Path(runs_dir)
        self.lessons_dir = Path(lessons_dir)
        self.max_retries_per_beat = max_retries_per_beat
        self.backoff_sec = backoff_sec
        self.allow_model_fallback = allow_model_fallback
        self.profile_dirs = list(profile_dirs) if profile_dirs else None
        self.allow_profile_failover = allow_profile_failover
        self.run_whisper = run_whisper
        self.verbose = verbose
        self.adapter_override = adapter_override

    def state_path(self, job_id: str) -> Path:
        return self.jobs_dir / job_id / "harness_state.json"

    def load_state(self, job_id: str) -> dict[str, Any] | None:
        p = self.state_path(job_id)
        if not p.exists():
            return None
        return json.loads(p.read_text(encoding="utf-8"))

    def _save_state(self, job_root: Path, state: dict[str, Any]) -> Path:
        state["updated_at"] = _utc_now()
        p = job_root / "harness_state.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")
        return p

    def _invoke_adapter(
        self,
        adapter: AvatarAdapter,
        beat: Beat,
        presenter: dict[str, Any],
        constraints: dict[str, Any],
        clips_dir: Path,
        *,
        dry_run: bool,
        model_override: str | None,
        profile_dir_override: str | None = None,
    ):
        prev_model = os.environ.get("VIDEO_AUTO_GEMINI_MODEL")
        prev_profile = os.environ.get("VIDEO_AUTO_GEMINI_PROFILE_DIR")
        try:
            if model_override:
                os.environ["VIDEO_AUTO_GEMINI_MODEL"] = model_override
            if profile_dir_override:
                os.environ["VIDEO_AUTO_GEMINI_PROFILE_DIR"] = profile_dir_override
            return adapter.generate_beat(
                beat=beat,
                presenter=presenter,
                constraints=constraints,
                output_dir=clips_dir,
                dry_run=dry_run,
            )
        finally:
            if model_override:
                if prev_model is None:
                    os.environ.pop("VIDEO_AUTO_GEMINI_MODEL", None)
                else:
                    os.environ["VIDEO_AUTO_GEMINI_MODEL"] = prev_model
            if profile_dir_override:
                if prev_profile is None:
                    os.environ.pop("VIDEO_AUTO_GEMINI_PROFILE_DIR", None)
                else:
                    os.environ["VIDEO_AUTO_GEMINI_PROFILE_DIR"] = prev_profile

    def run(
        self,
        payload: dict[str, Any],
        *,
        dry_run: bool = True,
        beats_filter: list[str] | None = None,
        limit: int = 0,
        resume: bool = True,
        model: str | None = None,
        skip_assemble: bool = False,
        run_id: str | None = None,
    ) -> HarnessResult:
        domain = get_request_domain(payload)
        job_id = str(payload.get("job_id", "unknown"))
        logger = RunLogger(
            runs_dir=self.runs_dir,
            episode_id=job_id,
            run_id=run_id,
            verbose=self.verbose,
        )

        active_lessons = load_scoped_lessons(domain, lessons_dir=self.lessons_dir)
        applied_ids = [str(l["id"]) for l in active_lessons]

        with logger.stage(
            agent_role="PlannerAgent",
            stage="plan",
            metadata={"domain": domain, "lessons_applied": applied_ids, "dry_run": dry_run},
        ):
            tuned_payload = apply_lessons_to_payload(payload, active_lessons)
            errors = validate_request(tuned_payload)
            if errors:
                raise ValueError("Invalid video_request.v1 payload:\n- " + "\n- ".join(errors))
            manifest = build_manifest(tuned_payload)

        if active_lessons:
            logger.emit(
                agent_role="PlannerAgent",
                stage="plan",
                event="lesson_applied",
                status="ok",
                metadata={"domain": domain, "lesson_ids": applied_ids},
            )

        job_root = self.jobs_dir / manifest.job_id
        clips_dir = job_root / "clips"
        qa_dir = job_root / "qa"
        rejected_dir = job_root / "rejected"
        build_dir = job_root / "build"
        for d in (job_root, clips_dir, qa_dir, build_dir):
            d.mkdir(parents=True, exist_ok=True)

        manifest_path = job_root / "beat_manifest.json"
        manifest_path.write_text(json.dumps(manifest.to_dict(), indent=2) + "\n", encoding="utf-8")
        logger.write_artifact_json("plan.json", manifest.to_dict())

        assembly_plan = build_assembly_plan(manifest, tuned_payload["constraints"], build_dir)
        (build_dir / "assembly_plan.json").write_text(json.dumps(assembly_plan, indent=2) + "\n", encoding="utf-8")

        selected_beats = (
            [b for b in manifest.beats if b.beat_id in set(beats_filter)]
            if beats_filter
            else list(manifest.beats)
        )
        if not selected_beats:
            raise ValueError(f"No matching beats found for filter={beats_filter!r} in job {manifest.job_id!r}")

        existing_state = self.load_state(manifest.job_id) if resume else None
        state: dict[str, Any] = (
            existing_state
            if existing_state is not None and existing_state.get("schema") == "harness_state.v1"
            else {
                "schema": "harness_state.v1",
                "job_id": manifest.job_id,
                "domain": domain,
                "status": "running",
                "created_at": _utc_now(),
                "updated_at": _utc_now(),
                "last_run_id": logger.run_id,
                "quota_resume_hint": None,
                "beats": {},
                "final_video_path": None,
                "captions": [],
                "final_qa_report_path": None,
            }
        )
        state["status"] = "running"
        state["last_run_id"] = logger.run_id
        state["quota_resume_hint"] = None
        beat_states: dict[str, dict[str, Any]] = state.setdefault("beats", {})

        manifest_beat_ids = {b.beat_id for b in manifest.beats}
        for stale_id in [k for k in list(beat_states.keys()) if k not in manifest_beat_ids]:
            del beat_states[stale_id]

        for b in selected_beats:
            if b.beat_id in beat_states:
                existing_bs = beat_states[b.beat_id]
                prev_hash = existing_bs.get("content_hash")
                if prev_hash and prev_hash != b.content_hash:
                    stale_clip = Path(existing_bs["clip_path"]) if existing_bs.get("clip_path") else (clips_dir / f"{b.beat_id}.mp4")
                    if stale_clip.exists() and stale_clip.is_file():
                        rejected_dir.mkdir(parents=True, exist_ok=True)
                        shutil.move(str(stale_clip), str(rejected_dir / f"{b.beat_id}_stale_{str(prev_hash)[:8]}.mp4"))
                    beat_states[b.beat_id] = {
                        "beat_id": b.beat_id,
                        "role": b.role,
                        "content_hash": b.content_hash,
                        "status": "pending",
                        "attempts": 0,
                        "clip_path": None,
                        "qa_report_path": None,
                        "last_error": None,
                    }
                    logger.emit(
                        agent_role="HarnessRunner",
                        stage="resume",
                        event="beat_script_changed",
                        status="ok",
                        beat_id=b.beat_id,
                        metadata={"old_hash": prev_hash, "new_hash": b.content_hash},
                    )
                else:
                    existing_bs["content_hash"] = b.content_hash
            else:
                beat_states[b.beat_id] = {
                    "beat_id": b.beat_id,
                    "role": b.role,
                    "content_hash": b.content_hash,
                    "status": "pending",
                    "attempts": 0,
                    "clip_path": None,
                    "qa_report_path": None,
                    "last_error": None,
                }

        sp = self._save_state(job_root, state)

        adapter = self.adapter_override or get_adapter(tuned_payload["presenter"]["adapter"])
        if self.profile_dirs:
            profile_pool = discover_gemini_profile_pool(
                self.profile_dirs,
                allow_failover=self.allow_profile_failover,
            )
        elif adapter.name == "gemini_web":
            profile_pool = discover_gemini_profile_pool(
                None,
                allow_failover=self.allow_profile_failover,
            )
        else:
            profile_pool = [""]

        if (
            resume
            and not self.profile_dirs
            and state.get("active_profile_dir") in profile_pool
            and len(profile_pool) > 1
        ):
            last_active = str(state["active_profile_dir"])
            idx = profile_pool.index(last_active)
            profile_pool = profile_pool[idx:] + profile_pool[:idx]

        active_profile_idx = 0
        exhausted_profiles: set[str] = set()
        profile_switches: list[dict[str, str]] = []

        passed_ids: list[str] = []
        skipped_cached_ids: list[str] = []
        generated_ids: list[str] = []
        escalated_ids: list[str] = []
        learned_ids: list[str] = []
        quota_hint: str | None = None
        limit_hit = False
        new_generations = 0

        constraints = tuned_payload["constraints"]
        forbidden_terms = list((tuned_payload.get("content") or {}).get("forbidden_terms") or [])
        zero_bgm = bool(constraints.get("background_music", False) is False)
        target_lufs = float(constraints.get("loudness_lufs", -16.0))
        true_peak = float(constraints.get("true_peak_dbtp", -1.5))
        target_wpm = float((tuned_payload.get("duration") or {}).get("target_wpm", 135.0))
        max_wpm = max(168.0, target_wpm + 35.0)

        for beat in selected_beats:
            bs = beat_states[beat.beat_id]
            clip_candidate = Path(bs["clip_path"]) if bs.get("clip_path") else (clips_dir / f"{beat.beat_id}.mp4")

            # Resume fast-path: skip already qa_passed beats whose file still exists
            if resume and bs.get("status") == "qa_passed" and clip_candidate.exists() and clip_candidate.stat().st_size > 0:
                passed_ids.append(beat.beat_id)
                skipped_cached_ids.append(beat.beat_id)
                logger.emit(
                    agent_role="HarnessRunner",
                    stage="resume",
                    event="beat_cached_passed",
                    status="ok",
                    beat_id=beat.beat_id,
                    metadata={"clip_path": str(clip_candidate)},
                )
                continue

            will_generate = not (clip_candidate.exists() and clip_candidate.stat().st_size > 0)
            if limit > 0 and will_generate and new_generations >= limit:
                limit_hit = True
                break

            beat_ok = False
            cur_model = model or os.environ.get("VIDEO_AUTO_GEMINI_MODEL", "Helium")
            max_attempts = 1 + self.max_retries_per_beat

            for attempt in range(1, max_attempts + 1):
                bs["attempts"] = int(bs.get("attempts", 0)) + 1
                bs["status"] = "generating"
                if attempt >= 2 and self.allow_model_fallback and "neon" in cur_model.lower():
                    cur_model = "Helium"
                    logger.emit(
                        agent_role="HarnessRunner",
                        stage="retry",
                        event="model_fallback",
                        status="ok",
                        beat_id=beat.beat_id,
                        metadata={"fallback_model": cur_model, "attempt": attempt},
                    )

                try:
                    while True:
                        cur_profile = profile_pool[active_profile_idx]
                        try:
                            with logger.stage(
                                agent_role="AvatarGeneratorAgent",
                                stage="generate_beat",
                                beat_id=beat.beat_id,
                                metadata={
                                    "adapter": adapter.name,
                                    "attempt": attempt,
                                    "model": cur_model,
                                    "profile_dir": cur_profile or None,
                                    "dry_run": dry_run,
                                },
                            ):
                                res = self._invoke_adapter(
                                    adapter,
                                    beat,
                                    tuned_payload["presenter"],
                                    tuned_payload["constraints"],
                                    clips_dir,
                                    dry_run=dry_run,
                                    model_override=cur_model,
                                    profile_dir_override=cur_profile or None,
                                )
                            if cur_profile:
                                state["active_profile_dir"] = cur_profile
                            break
                        except Exception as quota_exc:
                            q_err = str(quota_exc)
                            if not QUOTA_ERROR_RE.search(q_err):
                                raise
                            quota_line = next(
                                (ln.strip() for ln in q_err.splitlines() if QUOTA_ERROR_RE.search(ln)),
                                q_err.splitlines()[0],
                            )
                            single_hint = re.sub(r"^\[ERROR\]\s*Error:\s*", "", quota_line)[:240]
                            exhausted_profiles.add(cur_profile)
                            next_idx = next(
                                (
                                    idx
                                    for idx, prof in enumerate(profile_pool)
                                    if prof not in exhausted_profiles
                                ),
                                None,
                            )
                            if next_idx is not None:
                                next_profile = profile_pool[next_idx]
                                switch_rec = {
                                    "beat_id": beat.beat_id,
                                    "from_profile": cur_profile,
                                    "to_profile": next_profile,
                                    "reason": single_hint,
                                }
                                profile_switches.append(switch_rec)
                                active_profile_idx = next_idx
                                state["active_profile_dir"] = next_profile
                                sp = self._save_state(job_root, state)
                                logger.emit(
                                    agent_role="HarnessRunner",
                                    stage="quota",
                                    event="profile_switched",
                                    status="ok",
                                    beat_id=beat.beat_id,
                                    metadata=switch_rec,
                                )
                                continue
                            if len(profile_pool) > 1:
                                names = ", ".join(Path(p).name for p in profile_pool)
                                quota_hint = (
                                    f"All {len(profile_pool)} Gemini Web profiles exhausted quota "
                                    f"({names}): {single_hint}"
                                )[:240]
                            else:
                                quota_hint = single_hint
                            bs["last_error"] = q_err
                            bs["status"] = "quota_paused"
                            state["status"] = "quota_paused"
                            state["quota_resume_hint"] = quota_hint
                            sp = self._save_state(job_root, state)
                            logger.emit(
                                agent_role="HarnessRunner",
                                stage="quota",
                                event="quota_paused",
                                status="error",
                                beat_id=beat.beat_id,
                                error=quota_hint,
                            )
                            return HarnessResult(
                                job_id=manifest.job_id,
                                domain=domain,
                                run_id=logger.run_id,
                                status="quota_paused",
                                selected_beats=len(selected_beats),
                                passed_beat_ids=passed_ids,
                                skipped_cached_beat_ids=skipped_cached_ids,
                                generated_beat_ids=generated_ids,
                                escalated_beat_ids=escalated_ids,
                                quota_resume_hint=quota_hint,
                                active_profile_dir=cur_profile or None,
                                profile_switches=profile_switches,
                                lessons_applied=applied_ids,
                                lessons_learned=learned_ids,
                                state_path=str(sp),
                                run_log_path=str(logger.events_path),
                            )
                    if not res.cached:
                        new_generations += 1
                        generated_ids.append(beat.beat_id)
                    bs["clip_path"] = res.video_path
                    bs["last_error"] = None
                except Exception as exc:
                    err_str = str(exc)
                    bs["last_error"] = err_str
                    if attempt < max_attempts and TRANSIENT_ERROR_RE.search(err_str):
                        logger.emit(
                            agent_role="HarnessRunner",
                            stage="retry",
                            event="transient_retry",
                            status="ok",
                            beat_id=beat.beat_id,
                            error=err_str[:240],
                            metadata={"attempt": attempt, "backoff_sec": self.backoff_sec},
                        )
                        if self.backoff_sec > 0:
                            time.sleep(self.backoff_sec)
                        continue
                    bs["status"] = "escalated"
                    escalated_ids.append(beat.beat_id)
                    break

                # QA Gate: real signal + optional Whisper check in live mode; pass-through in dry_run
                if dry_run:
                    bs["status"] = "qa_passed"
                    bs["qa_report_path"] = None
                    passed_ids.append(beat.beat_id)
                    beat_ok = True
                    break

                with logger.stage(
                    agent_role="QAWatcherAgent",
                    stage="inspect_clip",
                    beat_id=beat.beat_id,
                    metadata={"attempt": attempt},
                ):
                    clip_qa = inspect_video(
                        res.video_path,
                        mode="clip",
                        job_id=manifest.job_id,
                        beat_id=beat.beat_id,
                        role=beat.role,
                        expected_script=beat.text,
                        forbidden_terms=forbidden_terms,
                        target_lufs=target_lufs,
                        zero_bgm=zero_bgm,
                        max_wpm=max_wpm,
                        run_whisper=self.run_whisper,
                    )

                qa_report_path = qa_dir / f"{beat.beat_id}_qa.json"
                qa_report_path.write_text(json.dumps(clip_qa, indent=2) + "\n", encoding="utf-8")
                bs["qa_report_path"] = str(qa_report_path)

                if clip_qa["passed"]:
                    bs["status"] = "qa_passed"
                    passed_ids.append(beat.beat_id)
                    beat_ok = True
                    break

                # Closed-loop refinement on QA failure
                before_cues = tuned_payload.get("presenter", {}).get("delivery_cues", "")
                ref = refine_from_report(
                    clip_qa,
                    domain=domain,
                    run_id=logger.run_id,
                    lessons_dir=self.lessons_dir,
                )
                for dec in ref["scope_decisions"]:
                    logger.emit(
                        agent_role="RefinerAgent",
                        stage="classify_scope",
                        event="scope_classified",
                        status="ok",
                        beat_id=beat.beat_id,
                        metadata=dec,
                    )
                for lid in ref["lesson_ids_updated"]:
                    if lid not in learned_ids:
                        learned_ids.append(lid)

                tuned_payload = apply_lessons_to_payload(
                    tuned_payload,
                    load_scoped_lessons(domain, lessons_dir=self.lessons_dir),
                )
                after_cues = tuned_payload.get("presenter", {}).get("delivery_cues", "")
                logger.record_refiner_diff(
                    lesson_applied=ref["lesson_ids_updated"],
                    prompt_override_diff={
                        "domain": domain,
                        "before": before_cues,
                        "after": after_cues,
                        "scope_decisions": ref["scope_decisions"],
                    },
                    failing_beat_ids=[beat.beat_id],
                )

                # Archive rejected clip so retry regenerates fresh
                src_clip = Path(res.video_path)
                if src_clip.exists():
                    rejected_dir.mkdir(parents=True, exist_ok=True)
                    shutil.move(str(src_clip), str(rejected_dir / f"{beat.beat_id}_attempt{attempt}.mp4"))
                bs["clip_path"] = None
                bs["status"] = "retrying"
                bs["last_error"] = "clip_qa_failed"

            if not beat_ok and bs["status"] not in {"escalated", "quota_paused"}:
                bs["status"] = "escalated"
                escalated_ids.append(beat.beat_id)

            sp = self._save_state(job_root, state)

        final_video_path: str | None = None
        captions_written: list[str] = []
        final_qa_path_str: str | None = None

        all_passed = len(passed_ids) == len(selected_beats) and not escalated_ids and not limit_hit
        if not dry_run and not skip_assemble and all_passed:
            base_entries = [
                {
                    "beat_id": b.beat_id,
                    "role": b.role,
                    "clip_path": beat_states[b.beat_id]["clip_path"],
                    "text": b.text,
                }
                for b in selected_beats
            ]
            trim_windows, beat_durations = compute_trim_windows_for_entries(base_entries, trim_silence=True)

            motion_assets: dict[str, Any] = {}
            slide_assets: dict[str, Any] = {}
            pip_cfg = (tuned_payload.get("taste") or {}).get("pip") or {}
            if (tuned_payload.get("taste") or {}).get("layout") != "fullscreen_only":
                with logger.stage(
                    agent_role="MotionRendererAgent",
                    stage="render_motion_backgrounds",
                    metadata={"job_id": manifest.job_id},
                ):
                    motion_assets = render_motion_backgrounds(
                        manifest,
                        tuned_payload,
                        beat_durations,
                        build_dir / "motion",
                        custom_scenes_dir=job_root / "neon_scenes",
                    )
                if not motion_assets:
                    with logger.stage(
                        agent_role="SlideRendererAgent",
                        stage="render_slides",
                        metadata={"job_id": manifest.job_id},
                    ):
                        slide_assets = render_slides(manifest, tuned_payload, build_dir / "slides")

            beat_videos = motion_assets.get("beat_videos") or {}
            beat_slides = slide_assets.get("beat_slides") or {}
            pip_mask_png = motion_assets.get("pip_mask_png") or slide_assets.get("pip_mask_png")

            clip_entries = [
                {
                    **entry,
                    "trim_window": trim_windows.get(entry["beat_id"]),
                    "bg_video": beat_videos.get(entry["beat_id"]) if b.layout == "pip" else None,
                    "slide_png": beat_slides.get(entry["beat_id"]) if (b.layout == "pip" and not beat_videos.get(entry["beat_id"])) else None,
                    "pip_mask_png": pip_mask_png if (b.layout == "pip" and (beat_videos.get(entry["beat_id"]) or beat_slides.get(entry["beat_id"]))) else None,
                    "pip_diameter": int(pip_cfg.get("diameter_px", 264)),
                    "pip_caption_safe_pct": float(pip_cfg.get("caption_safe_pct", 14.0)),
                }
                for entry, b in zip(base_entries, selected_beats)
            ]
            with logger.stage(
                agent_role="AssemblerAgent",
                stage="assemble_clips",
                metadata={
                    "clip_count": len(clip_entries),
                    "motion_videos_rendered": len(beat_videos),
                    "slides_rendered": len(beat_slides),
                    "trim_silence": True,
                },
            ):
                output_video_spec = str((tuned_payload.get("outputs") or {}).get("video") or "1920x1080@30cfr_h264")
                is_vertical = output_video_spec.startswith("1080x1920")
                if is_vertical:
                    v_cfg = dict(
                        SHORT_RECUT_CONFIGS.get(manifest.job_id)
                        or SHORT_V2_CONFIGS.get(manifest.job_id)
                        or {}
                    )
                    if not v_cfg:
                        first_text = selected_beats[0].text if selected_beats else manifest.title
                        v_cfg = {
                            "series_tag": manifest.title.upper()[:22],
                            "hook_eyebrow": "QUICK LESSON",
                            "hook_headline": manifest.title[:60],
                            "hook_tone": "cyan",
                            "cta_eyebrow": "YOUR TURN",
                            "cta_headline": "Drop a ticker below — I'll test it next",
                            "highlight_words": [w for w in first_text.split() if any(ch.isdigit() for ch in w)],
                            "beat_stats": {},
                        }
                    v_entries = [
                        {
                            **entry,
                            "original_index": idx + 1,
                            "bg_video": beat_videos.get(entry["beat_id"]) or "",
                        }
                        for idx, entry in enumerate(base_entries)
                    ]
                    asm = assemble_vertical_short(
                        v_entries,
                        build_dir,
                        job_id=manifest.job_id,
                        short_config=v_cfg,
                        target_lufs=target_lufs,
                        true_peak=true_peak,
                        captions=list((tuned_payload.get("outputs") or {}).get("captions") or ["srt", "vtt"]),
                        trim_silence=True,
                    )
                else:
                    asm = assemble_clips(
                        clip_entries,
                        build_dir,
                        job_id=manifest.job_id,
                        target_lufs=target_lufs,
                        true_peak=true_peak,
                        captions=list((tuned_payload.get("outputs") or {}).get("captions") or ["srt", "vtt"]),
                        trim_silence=True,
                    )
            final_video_path = asm["final_video_path"]
            captions_written = asm["captions"]
            state["final_video_path"] = final_video_path
            state["captions"] = captions_written

            with logger.stage(
                agent_role="QAWatcherAgent",
                stage="inspect_final",
                metadata={"final_video_path": final_video_path},
            ):
                final_qa = inspect_video(
                    final_video_path,
                    mode="final",
                    job_id=manifest.job_id,
                    beat_id="episode",
                    role="fullscreen",
                    expected_script=" ".join(b.text for b in selected_beats),
                    forbidden_terms=forbidden_terms,
                    target_lufs=target_lufs,
                    zero_bgm=zero_bgm,
                    max_wpm=max_wpm,
                    run_whisper=self.run_whisper,
                    expected_width=SHORTS_WIDTH if is_vertical else 1920,
                    expected_height=SHORTS_HEIGHT if is_vertical else 1080,
                )
            final_qa_path = job_root / "qa_final.json"
            final_qa_path.write_text(json.dumps(final_qa, indent=2) + "\n", encoding="utf-8")
            logger.write_artifact_json("qa_report.json", final_qa)
            final_qa_path_str = str(final_qa_path)
            state["final_qa_report_path"] = final_qa_path_str

            if not final_qa["passed"]:
                ref = refine_from_report(
                    final_qa,
                    domain=domain,
                    run_id=logger.run_id,
                    lessons_dir=self.lessons_dir,
                )
                for lid in ref["lesson_ids_updated"]:
                    if lid not in learned_ids:
                        learned_ids.append(lid)
                state["status"] = "qa_failed"
            else:
                state["status"] = "passed"
        elif escalated_ids:
            state["status"] = "escalated"
        elif limit_hit:
            state["status"] = "partial_limit_reached"
        else:
            state["status"] = "passed" if all_passed else "qa_failed"

        sp = self._save_state(job_root, state)
        logger.emit(
            agent_role="HarnessRunner",
            stage="complete",
            event=state["status"],
            status="ok" if state["status"] == "passed" else "error",
            metadata={
                "passed_beats": len(passed_ids),
                "selected_beats": len(selected_beats),
                "lessons_learned": learned_ids,
                "final_video_path": final_video_path,
            },
        )
        return HarnessResult(
            job_id=manifest.job_id,
            domain=domain,
            run_id=logger.run_id,
            status=state["status"],
            selected_beats=len(selected_beats),
            passed_beat_ids=passed_ids,
            skipped_cached_beat_ids=skipped_cached_ids,
            generated_beat_ids=generated_ids,
            escalated_beat_ids=escalated_ids,
            quota_resume_hint=quota_hint,
            active_profile_dir=profile_pool[active_profile_idx] or None,
            profile_switches=profile_switches,
            final_video_path=final_video_path,
            captions=captions_written,
            final_qa_report_path=final_qa_path_str,
            lessons_applied=applied_ids,
            lessons_learned=learned_ids,
            state_path=str(sp),
            run_log_path=str(logger.events_path),
        )
