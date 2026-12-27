from __future__ import annotations

from typing import Any

from engine.orchestrator import run_job
from engine.planner import build_manifest
from engine.validator import validate_request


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

    return mcp


if __name__ == "__main__":
    build_mcp_server().run()
