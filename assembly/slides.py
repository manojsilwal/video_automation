from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
from typing import Any

from engine.models import Beat, BeatManifest

REPO_ROOT = Path(__file__).resolve().parents[1]
RENDER_SCRIPT = REPO_ROOT / "scripts" / "render_slides.mjs"


def _default_card_for_beat(beat: Beat, label: str | None) -> dict[str, Any]:
    """Domain-agnostic fallback card derived purely from beat metadata."""
    clean_words = beat.text.strip().split()
    snippet = " ".join(clean_words[:12]) + ("…" if len(clean_words) > 12 else "")
    return {
        "type": "hero_card",
        "kicker": (label or beat.chapter_title).upper()[:36],
        "headline": beat.chapter_title[:48],
        "highlight": label or beat.chapter_title[:32],
        "subtitle": snippet,
    }


def build_slide_specs(manifest: BeatManifest, payload: dict[str, Any]) -> dict[str, Any]:
    """Build the JSON spec used by scripts/render_slides.mjs for all PiP beats."""
    content = payload.get("content") or {}
    taste = payload.get("taste") or {}
    palette = taste.get("palette") or {"bg": "#070b14", "accent": "#38bdf8", "surface": "#0f172a"}
    pip_cfg = taste.get("pip") or {"diameter_px": 264, "corner": "bottom_right", "caption_safe_pct": 14}
    hints_by_chap: dict[int, dict[str, Any]] = {
        int(h["chapter"]): h for h in (content.get("scene_hints") or [])
    }

    total_beats = len(manifest.beats)
    slides: list[dict[str, Any]] = []
    for idx, beat in enumerate(manifest.beats, start=1):
        if beat.layout != "pip":
            continue
        hint = hints_by_chap.get(beat.chapter) or {}
        card = hint.get("card") or _default_card_for_beat(beat, hint.get("label"))
        slides.append(
            {
                "beat_id": beat.beat_id,
                "chapter": beat.chapter,
                "chapter_pill": f"{beat.chapter_title[:24]}  ·  {idx}/{total_beats}",
                "card": card,
            }
        )

    return {
        "job_id": manifest.job_id,
        "title": manifest.title,
        "palette": palette,
        "pip": {
            "diameter_px": int(pip_cfg.get("diameter_px", 264)),
            "right_px": 48,
            "caption_safe_pct": float(pip_cfg.get("caption_safe_pct", 14)),
        },
        "slides": slides,
    }


def render_slides(
    manifest: BeatManifest,
    payload: dict[str, Any],
    output_dir: Path,
) -> dict[str, Any]:
    """Render Obsidian Institutional slide PNGs and circular PiP alpha mask.

    Returns {} gracefully if Node or Playwright is unavailable.
    """
    spec = build_slide_specs(manifest, payload)
    if not spec["slides"]:
        return {}

    node_bin = os.environ.get("VIDEO_AUTO_GEMINI_NODE_BIN", "node")
    if shutil.which(node_bin) is None or not RENDER_SCRIPT.exists():
        return {}
    if not (REPO_ROOT / "scripts" / "node_modules" / "playwright").exists():
        return {}

    output_dir = output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    spec_path = output_dir / "slides_spec.json"
    spec_path.write_text(json.dumps(spec, indent=2) + "\n", encoding="utf-8")

    proc = subprocess.run(
        [node_bin, str(RENDER_SCRIPT), "--spec", str(spec_path.resolve()), "--out-dir", str(output_dir)],
        text=True,
        capture_output=True,
        cwd=str(REPO_ROOT / "scripts"),
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(
            f"Slide render failed ({proc.returncode}):\n{proc.stderr[-1500:]}"
        )

    last_line = next((ln.strip() for ln in reversed(proc.stdout.splitlines()) if ln.strip()), "{}")
    return json.loads(last_line)
