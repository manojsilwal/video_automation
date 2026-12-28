from __future__ import annotations

from typing import Any

from engine.harness import AgentHarness
from engine.orchestrator import run_job
from engine.planner import build_manifest
from engine.validator import validate_request
from qa.refiner import refine_from_report
from qa.video_inspector import append_findings_to_report, inspect_video, parse_finding_spec


def build_mcp_server() -> Any:
    """Create an MCP server exposing video_automation tools (requires optional [mcp] extra)."""
    from mcp.server.fastmcp import FastMCP  # type: ignore

    mcp = FastMCP("video-automation")

    @mcp.tool()
    def validate_video_request(payload: dict[str, Any]) -> dict[str, Any]:
        errors = validate_request(payload)
        return {"valid": len(errors) == 0, "errors": errors}

    @mcp.tool()
    def plan_video_job(payload: dict[str, Any]) -> dict[str, Any]:
        errors = validate_request(payload)
        if errors:
            raise ValueError(errors)
        return build_manifest(payload).to_dict()

    @mcp.tool()
    def submit_video_job(payload: dict[str, Any], dry_run: bool = True) -> dict[str, Any]:
        return run_job(payload, dry_run=dry_run)

    @mcp.tool()
    def run_agent_harness(
        payload: dict[str, Any],
        live: bool = False,
        beats: list[str] | None = None,
        limit: int = 0,
        resume: bool = True,
        model: str | None = None,
        skip_assemble: bool = False,
        run_whisper: bool = True,
    ) -> dict[str, Any]:
        """Run the resumable closed-loop AgentHarness (generate -> QA -> refine -> assemble -> final QA)."""
        harness = AgentHarness(run_whisper=run_whisper)
        return harness.run(
            payload,
            dry_run=not live,
            beats_filter=beats,
            limit=limit,
            resume=resume,
            model=model,
            skip_assemble=skip_assemble,
        ).to_dict()

    @mcp.tool()
    def get_harness_status(job_id: str, jobs_dir: str = "jobs") -> dict[str, Any]:
        """Read checkpointed harness_state.json for a job."""
        state = AgentHarness(jobs_dir=jobs_dir).load_state(job_id)
        if state is None:
            return {"found": False, "job_id": job_id}
        return {"found": True, "state": state}

    @mcp.tool()
    def watch_video_qa(
        video_path: str,
        mode: str = "clip",
        beat_id: str = "episode",
        expected_script: str | None = None,
        zero_bgm: bool = True,
        run_whisper: bool = True,
    ) -> dict[str, Any]:
        """Run full-length ffprobe/ffmpeg/PCM/Whisper QA on a video file."""
        return inspect_video(
            video_path,
            mode=mode,
            beat_id=beat_id,
            expected_script=expected_script,
            zero_bgm=zero_bgm,
            run_whisper=run_whisper,
        )

    @mcp.tool()
    def submit_qa_feedback(
        report_path: str,
        findings: list[str],
        domain: str = "investor_academy",
        auto_refine: bool = True,
    ) -> dict[str, Any]:
        """Append multimodal QA findings ('<ts>|<severity>|<category>|<beat_id>|<detail>') and auto-refine lessons."""
        parsed = [parse_finding_spec(spec) for spec in findings]
        updated = append_findings_to_report(report_path, parsed, mark_visual_checked=True)
        result: dict[str, Any] = {"report": updated}
        if auto_refine and not updated["passed"]:
            result["refinement"] = refine_from_report(
                updated,
                domain=domain,
                run_id=str(updated.get("job_id", "feedback")),
            )
        return result

    return mcp


if __name__ == "__main__":
    build_mcp_server().run()
