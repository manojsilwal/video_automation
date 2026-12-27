from __future__ import annotations

from dataclasses import asdict, dataclass, field
import json
from pathlib import Path
from typing import Any, Callable

from adapters.avatar import get_adapter
from assembly.stitcher import build_assembly_plan
from qa.refiner import (
    QA_DIR,
    apply_lessons_to_payload,
    get_request_domain,
    load_scoped_lessons,
    refine_from_report,
)
from qa.watcher import JoinBoundarySample, WatchReport, synthetic_healthy_samples, watch_boundaries

from .logging_utils import RunLogger
from .models import Beat, BeatManifest
from .planner import build_manifest
from .validator import validate_request


@dataclass
class SwarmRunResult:
    job_id: str
    domain: str
    run_id: str
    status: str  # "passed" | "escalated"
    attempts: int
    regenerated_beat_ids: list[str] = field(default_factory=list)
    escalated_beat_ids: list[str] = field(default_factory=list)
    lessons_applied: list[str] = field(default_factory=list)
    lessons_learned: list[str] = field(default_factory=list)
    qa_report_path: str = ""
    manifest_path: str = ""
    run_log_path: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class PlannerAgent:
    def run(
        self,
        payload: dict[str, Any],
        active_lessons: list[dict[str, Any]],
    ) -> tuple[dict[str, Any], BeatManifest]:
        tuned = apply_lessons_to_payload(payload, active_lessons)
        errors = validate_request(tuned)
        if errors:
            raise ValueError("Invalid video_request.v1 payload:\n- " + "\n- ".join(errors))
        return tuned, build_manifest(tuned)


class AvatarGeneratorAgent:
    def run(
        self,
        beats: list[Beat],
        payload: dict[str, Any],
        output_dir: Path,
        *,
        dry_run: bool = True,
        logger: RunLogger | None = None,
    ) -> list[str]:
        adapter = get_adapter(payload["presenter"]["adapter"])
        generated: list[str] = []
        for beat in beats:
            if logger:
                with logger.stage(
                    agent_role="AvatarGeneratorAgent",
                    stage="generate_beat",
                    beat_id=beat.beat_id,
                    metadata={"adapter": adapter.name, "resolution": beat.resolution, "dry_run": dry_run},
                ):
                    adapter.generate_beat(
                        beat=beat,
                        presenter=payload["presenter"],
                        constraints=payload["constraints"],
                        output_dir=output_dir,
                        dry_run=dry_run,
                    )
            else:
                adapter.generate_beat(
                    beat=beat,
                    presenter=payload["presenter"],
                    constraints=payload["constraints"],
                    output_dir=output_dir,
                    dry_run=dry_run,
                )
            generated.append(beat.beat_id)
        return generated


class StageRendererAgent:
    def run(self, manifest: BeatManifest, output_dir: Path) -> dict[str, Any]:
        output_dir.mkdir(parents=True, exist_ok=True)
        spec = {
            "composition": "EpisodeTimeline",
            "fps": 30,
            "width": 1920,
            "height": 1080,
            "beat_count": len(manifest.beats),
            "gl_flags": {"macos": "--gl=angle", "linux_ci": "--gl=swangle"},
            "concurrency": 2,
        }
        (output_dir / "render_spec.json").write_text(json.dumps(spec, indent=2) + "\n", encoding="utf-8")
        return spec


class AssemblerAgent:
    def run(self, manifest: BeatManifest, payload: dict[str, Any], output_dir: Path) -> dict[str, Any]:
        plan = build_assembly_plan(manifest, payload["constraints"], output_dir)
        (output_dir / "assembly_plan.json").write_text(json.dumps(plan, indent=2) + "\n", encoding="utf-8")
        return plan


class QAWatcherAgent:
    def run(
        self,
        manifest: BeatManifest,
        payload: dict[str, Any],
        samples: list[JoinBoundarySample],
    ) -> WatchReport:
        return watch_boundaries(
            manifest=manifest,
            samples=samples,
            target_lufs=float(payload["constraints"]["loudness_lufs"]),
            zero_bgm=(payload["constraints"]["background_music"] is False),
        )


class RefinerAgent:
    def run(
        self,
        report: WatchReport,
        *,
        domain: str,
        run_id: str,
        lessons_dir: Path,
    ) -> dict[str, Any]:
        return refine_from_report(
            report.to_dict(),
            domain=domain,
            run_id=run_id,
            lessons_dir=lessons_dir,
        )


class SwarmRunner:
    """Closed-loop orchestrator with scoped generic/domain lessons and JSONL debug logging."""

    def __init__(
        self,
        *,
        jobs_dir: str | Path = "jobs",
        runs_dir: str | Path = "runs",
        lessons_dir: str | Path = QA_DIR,
        max_retries_per_beat: int = 2,
        verbose: bool = False,
        sample_provider: Callable[[BeatManifest, int], list[JoinBoundarySample]] | None = None,
    ) -> None:
        self.jobs_dir = Path(jobs_dir)
        self.runs_dir = Path(runs_dir)
        self.lessons_dir = Path(lessons_dir)
        self.max_retries_per_beat = max_retries_per_beat
        self.verbose = verbose
        self.sample_provider = sample_provider

        self.planner = PlannerAgent()
        self.generator = AvatarGeneratorAgent()
        self.renderer = StageRendererAgent()
        self.assembler = AssemblerAgent()
        self.watcher = QAWatcherAgent()
        self.refiner = RefinerAgent()

    def run(self, payload: dict[str, Any], *, dry_run: bool = True, run_id: str | None = None) -> SwarmRunResult:
        domain = get_request_domain(payload)
        logger = RunLogger(
            runs_dir=self.runs_dir,
            episode_id=str(payload.get("job_id", "unknown")),
            run_id=run_id,
            verbose=self.verbose,
        )
        active_lessons = load_scoped_lessons(domain, lessons_dir=self.lessons_dir)
        applied_ids = [str(l["id"]) for l in active_lessons]

        with logger.stage(
            agent_role="PlannerAgent",
            stage="plan",
            metadata={"domain": domain, "lessons_applied": applied_ids},
        ):
            tuned_payload, manifest = self.planner.run(payload, active_lessons)

        if active_lessons:
            logger.emit(
                agent_role="PlannerAgent",
                stage="plan",
                event="lesson_applied",
                status="ok",
                metadata={
                    "domain": domain,
                    "lessons": [
                        {
                            "id": l.get("id"),
                            "scope": l.get("scope"),
                            "domain": l.get("domain"),
                            "reason": l.get("reason"),
                        }
                        for l in active_lessons
                    ],
                },
            )

        job_root = self.jobs_dir / manifest.job_id
        job_root.mkdir(parents=True, exist_ok=True)
        manifest_path = job_root / "beat_manifest.json"
        manifest_path.write_text(json.dumps(manifest.to_dict(), indent=2) + "\n", encoding="utf-8")
        logger.write_artifact_json("plan.json", manifest.to_dict())

        retry_counts: dict[str, int] = {b.beat_id: 0 for b in manifest.beats}
        pending_beats: list[Beat] = list(manifest.beats)
        regenerated: list[str] = []
        learned: list[str] = []
        escalated: list[str] = []
        attempt = 0

        while True:
            attempt += 1
            if pending_beats:
                done_ids = self.generator.run(
                    pending_beats,
                    tuned_payload,
                    job_root / "clips",
                    dry_run=dry_run,
                    logger=logger,
                )
                regenerated.extend(done_ids)

            with logger.stage(agent_role="StageRendererAgent", stage="render_spec", metadata={"attempt": attempt}):
                self.renderer.run(manifest, job_root / "build")

            with logger.stage(agent_role="AssemblerAgent", stage="assemble_plan", metadata={"attempt": attempt}):
                self.assembler.run(manifest, tuned_payload, job_root / "build")

            samples = (
                self.sample_provider(manifest, attempt)
                if self.sample_provider is not None
                else synthetic_healthy_samples(manifest)
            )
            with logger.stage(agent_role="QAWatcherAgent", stage="watch_boundaries", metadata={"attempt": attempt}):
                report = self.watcher.run(manifest, tuned_payload, samples)

            qa_path = job_root / "qa_report.json"
            qa_path.write_text(json.dumps(report.to_dict(), indent=2) + "\n", encoding="utf-8")
            logger.write_artifact_json("qa_report.json", report.to_dict())

            if report.passed:
                logger.emit(
                    agent_role="SwarmRunner",
                    stage="complete",
                    event="passed",
                    status="ok",
                    metadata={"domain": domain, "attempts": attempt, "lessons_learned": learned},
                )
                return SwarmRunResult(
                    job_id=manifest.job_id,
                    domain=domain,
                    run_id=logger.run_id,
                    status="passed",
                    attempts=attempt,
                    regenerated_beat_ids=regenerated,
                    escalated_beat_ids=[],
                    lessons_applied=applied_ids,
                    lessons_learned=learned,
                    qa_report_path=str(qa_path),
                    manifest_path=str(manifest_path),
                    run_log_path=str(logger.events_path),
                )

            logger.emit(
                agent_role="QAWatcherAgent",
                stage="watch_boundaries",
                event="qa_failed",
                status="error",
                error=f"{len(report.failing_beat_ids)} failing beats",
                metadata={"domain": domain, "failing_beat_ids": report.failing_beat_ids, "attempt": attempt},
            )

            before_cues = tuned_payload.get("presenter", {}).get("delivery_cues", "")
            refinement = self.refiner.run(
                report,
                domain=domain,
                run_id=logger.run_id,
                lessons_dir=self.lessons_dir,
            )
            for dec in refinement["scope_decisions"]:
                logger.emit(
                    agent_role="RefinerAgent",
                    stage="classify_scope",
                    event="scope_classified",
                    status="ok",
                    metadata=dec,
                )

            for lid in refinement["lesson_ids_updated"]:
                if lid not in learned:
                    learned.append(lid)

            tuned_payload, manifest = self.planner.run(
                tuned_payload,
                load_scoped_lessons(domain, lessons_dir=self.lessons_dir),
            )
            after_cues = tuned_payload.get("presenter", {}).get("delivery_cues", "")
            logger.record_refiner_diff(
                lesson_applied=refinement["lesson_ids_updated"],
                prompt_override_diff={
                    "domain": domain,
                    "before": before_cues,
                    "after": after_cues,
                    "scope_decisions": refinement["scope_decisions"],
                },
                failing_beat_ids=report.failing_beat_ids,
            )

            beat_by_id = {b.beat_id: b for b in manifest.beats}
            next_pending: list[Beat] = []
            for bid in report.failing_beat_ids:
                if bid not in beat_by_id:
                    continue
                if retry_counts.get(bid, 0) < self.max_retries_per_beat:
                    retry_counts[bid] = retry_counts.get(bid, 0) + 1
                    next_pending.append(beat_by_id[bid])
                    logger.emit(
                        agent_role="SwarmRunner",
                        stage="retry",
                        event="retry_queued",
                        status="ok",
                        beat_id=bid,
                        metadata={"retry_count": retry_counts[bid], "max_retries": self.max_retries_per_beat},
                    )
                elif bid not in escalated:
                    escalated.append(bid)

            if not next_pending:
                logger.emit(
                    agent_role="SwarmRunner",
                    stage="complete",
                    event="escalated",
                    status="error",
                    error="circuit_breaker_tripped",
                    metadata={"domain": domain, "escalated_beat_ids": escalated or report.failing_beat_ids},
                )
                return SwarmRunResult(
                    job_id=manifest.job_id,
                    domain=domain,
                    run_id=logger.run_id,
                    status="escalated",
                    attempts=attempt,
                    regenerated_beat_ids=regenerated,
                    escalated_beat_ids=escalated or report.failing_beat_ids,
                    lessons_applied=applied_ids,
                    lessons_learned=learned,
                    qa_report_path=str(qa_path),
                    manifest_path=str(manifest_path),
                    run_log_path=str(logger.events_path),
                )

            pending_beats = next_pending
