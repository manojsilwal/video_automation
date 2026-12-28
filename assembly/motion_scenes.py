from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
from typing import Any

from engine.models import Beat, BeatManifest

REPO_ROOT = Path(__file__).resolve().parents[1]
RENDER_MOTION_SCRIPT = REPO_ROOT / "scripts" / "render_pictorial_video.mjs"

_PRIMITIVE_TO_SCENE = {
    "generic_comparison_2d": "price_vs_value_bars",
    "generic_formula_2d": "price_calculator",
    "generic_pipeline_2d": "stockmarketbench_demo",
    "generic_cards_2d": "academy_welcome",
}


def _default_motion_card(beat: Beat, label: str | None) -> dict[str, Any]:
    return {
        "scene": _PRIMITIVE_TO_SCENE.get(beat.visual_primitive, "academy_welcome"),
        "kicker": (label or beat.chapter_title).upper()[:36],
        "headline": beat.chapter_title[:52],
        "subtitle": " ".join(beat.text.split()[:12]),
    }


def build_motion_specs(
    manifest: BeatManifest,
    payload: dict[str, Any],
    beat_durations: dict[str, float],
    *,
    custom_scenes_dir: Path | None = None,
    fps: int = 30,
) -> dict[str, Any]:
    """Build the JSON spec used by scripts/render_pictorial_video.mjs for all PiP beats."""
    content = payload.get("content") or {}
    taste = payload.get("taste") or {}
    palette = taste.get("palette") or {"bg": "#070b14", "accent": "#38bdf8", "surface": "#0f172a"}
    pip_cfg = taste.get("pip") or {"diameter_px": 264, "corner": "bottom_right", "caption_safe_pct": 14}
    hints_by_chap: dict[int, dict[str, Any]] = {
        int(h["chapter"]): h for h in (content.get("scene_hints") or [])
    }

    total_beats = len(manifest.beats)
    beats_spec: list[dict[str, Any]] = []
    for idx, beat in enumerate(manifest.beats, start=1):
        if beat.layout != "pip":
            continue
        hint = hints_by_chap.get(beat.chapter) or {}
        card = dict(hint.get("card") or _default_motion_card(beat, hint.get("label")))
        card.setdefault("scene", _PRIMITIVE_TO_SCENE.get(beat.visual_primitive, "academy_welcome"))

        custom_html: str | None = None
        if custom_scenes_dir is not None:
            cand = Path(custom_scenes_dir) / f"{beat.beat_id}.html"
            if cand.exists() and cand.is_file():
                custom_html = str(cand.resolve())

        beats_spec.append(
            {
                "beat_id": beat.beat_id,
                "index": idx,
                "total": total_beats,
                "chapter": beat.chapter,
                "chapter_pill": f"{beat.chapter_title[:24]}  ·  {idx}/{total_beats}",
                "duration_sec": round(float(beat_durations.get(beat.beat_id, beat.estimated_sec or 8.0)), 4),
                "card": card,
                "custom_html_path": custom_html,
            }
        )

    return {
        "job_id": manifest.job_id,
        "title": manifest.title,
        "fps": fps,
        "palette": palette,
        "pip": {
            "diameter_px": int(pip_cfg.get("diameter_px", 264)),
            "right_px": 48,
            "caption_safe_pct": float(pip_cfg.get("caption_safe_pct", 14)),
        },
        "beats": beats_spec,
    }


def render_motion_backgrounds(
    manifest: BeatManifest,
    payload: dict[str, Any],
    beat_durations: dict[str, float],
    output_dir: Path,
    *,
    custom_scenes_dir: Path | None = None,
    fps: int = 30,
) -> dict[str, Any]:
    """Render 30fps animated pictorial MP4 backgrounds and circular PiP alpha mask.

    Returns {} gracefully if Node or Playwright is unavailable.
    """
    spec = build_motion_specs(
        manifest,
        payload,
        beat_durations,
        custom_scenes_dir=custom_scenes_dir,
        fps=fps,
    )
    if not spec["beats"]:
        return {}

    node_bin = os.environ.get("VIDEO_AUTO_GEMINI_NODE_BIN", "node")
    if shutil.which(node_bin) is None or not RENDER_MOTION_SCRIPT.exists():
        return {}
    if not (REPO_ROOT / "scripts" / "node_modules" / "playwright").exists():
        return {}

    output_dir = output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    spec_path = output_dir / "motion_spec.json"
    spec_path.write_text(json.dumps(spec, indent=2) + "\n", encoding="utf-8")

    proc = subprocess.run(
        [node_bin, str(RENDER_MOTION_SCRIPT), "--spec", str(spec_path.resolve()), "--out-dir", str(output_dir)],
        text=True,
        capture_output=True,
        cwd=str(REPO_ROOT / "scripts"),
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(
            f"Motion background render failed ({proc.returncode}):\n{proc.stderr[-1500:]}"
        )

    last_line = next((ln.strip() for ln in reversed(proc.stdout.splitlines()) if ln.strip()), "{}")
    return json.loads(last_line)
