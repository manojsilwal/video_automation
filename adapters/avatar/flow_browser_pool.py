from __future__ import annotations

from pathlib import Path
from typing import Any

from engine.models import AdapterResult, Beat

from .base import AvatarAdapter


class FlowBrowserPoolAdapter(AvatarAdapter):
    """Browser-login-only Google Flow (15s Omni 1.2 Flash) + overflow pool stub."""

    name = "flow_browser_pool"

    def build_prompt(self, beat: Beat, presenter: dict[str, Any], constraints: dict[str, Any]) -> str:
        cues = presenter.get("delivery_cues", "calm 145 WPM mentor tone")
        music_clause = "zero background music, zero sound effects" if not constraints["background_music"] else ""
        anchor_clause = (
            "Establish clean master studio background, lighting, and wardrobe."
            if beat.anchor_ref is None
            else f"Use exact same studio background, lighting, and wardrobe as {beat.anchor_ref}."
        )
        return (
            f"{presenter['character_ref']} | {anchor_clause} "
            f"Locked tripod medium close-up, zero camera movement. "
            f"Delivery: {cues}, {music_clause}. "
            f'Speak verbatim: "{beat.text}" '
            "End on a gentle 0.4-second micro-pause looking steadily at the lens."
        )

    def generate_beat(
        self,
        beat: Beat,
        presenter: dict[str, Any],
        constraints: dict[str, Any],
        output_dir: Path,
        *,
        dry_run: bool = True,
    ) -> AdapterResult:
        output_dir.mkdir(parents=True, exist_ok=True)
        out_path = output_dir / f"{beat.beat_id}_{beat.content_hash[:8]}.mp4"
        if out_path.exists():
            return AdapterResult(
                beat_id=beat.beat_id,
                provider=self.name,
                video_path=str(out_path),
                duration_sec=beat.estimated_sec,
                cached=True,
                notes="cache_hit",
            )
        if dry_run:
            return AdapterResult(
                beat_id=beat.beat_id,
                provider=self.name,
                video_path=str(out_path),
                duration_sec=beat.estimated_sec,
                cached=False,
                notes=(
                    "dry_run: route order flow-mcp (reserve>="
                    f"{constraints['flow_credit_reserve']}) -> gemini_web -> aistudio_web (image-only)"
                ),
            )
        raise NotImplementedError(
            "Wire this stub to your migrated browser_media_router.py + browser_media_worker.mjs (see MIGRATION.md)."
        )
