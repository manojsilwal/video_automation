from __future__ import annotations

import json
from pathlib import Path
import re
from typing import Any

SCHEMA_PATH = Path(__file__).resolve().parent.parent / "schemas" / "video_request.v1.json"
HEX_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
JOB_ID_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9._-]{2,80}$")


def load_json(path: str | Path) -> dict[str, Any]:
    with Path(path).open("r", encoding="utf-8") as fh:
        data = json.load(fh)
    if not isinstance(data, dict):
        raise ValueError(f"Expected JSON object in {path}")
    return data


def validate_request(payload: dict[str, Any]) -> list[str]:
    """Validate a video_request.v1 payload. Uses jsonschema if installed, plus semantic checks."""
    errors: list[str] = []

    try:
        import jsonschema  # type: ignore

        schema = load_json(SCHEMA_PATH)
        validator = jsonschema.Draft202012Validator(schema)
        for err in sorted(validator.iter_errors(payload), key=lambda e: list(e.path)):
            loc = ".".join(str(p) for p in err.path) or "$"
            errors.append(f"{loc}: {err.message}")
    except ImportError:
        errors.extend(_stdlib_validate(payload))

    # Semantic cross-field checks
    dur = payload.get("duration") or {}
    if isinstance(dur, dict):
        mn, tgt, mx = dur.get("min_sec"), dur.get("target_sec"), dur.get("max_sec")
        if all(isinstance(v, (int, float)) for v in (mn, tgt, mx)):
            if not (mn <= tgt <= mx):
                errors.append("duration: expected min_sec <= target_sec <= max_sec")

    content = payload.get("content") or {}
    if isinstance(content, dict):
        md = str(content.get("source_markdown", ""))
        forbidden = content.get("forbidden_terms") or []
        replacements = content.get("brand_replacements") or {}
        for term in forbidden:
            if term and term in md and term not in replacements:
                errors.append(
                    f"content.forbidden_terms: '{term}' appears in source_markdown without a brand_replacements entry"
                )

    return errors


def _stdlib_validate(p: dict[str, Any]) -> list[str]:
    errs: list[str] = []
    required_top = ["schema", "job_id", "content", "duration", "taste", "presenter", "constraints", "outputs"]
    for key in required_top:
        if key not in p:
            errs.append(f"$: missing required key '{key}'")
    if errs:
        return errs

    if p["schema"] != "video_request.v1":
        errs.append("schema: must equal 'video_request.v1'")
    if not JOB_ID_RE.match(str(p["job_id"])):
        errs.append("job_id: must match ^[a-zA-Z0-9][a-zA-Z0-9._-]{2,80}$")

    taste = p["taste"]
    if not isinstance(taste, dict) or not HEX_RE.match(str(taste.get("palette", {}).get("bg", ""))):
        errs.append("taste.palette.bg: must be a #RRGGBB hex string")
    if not isinstance(taste, dict) or not HEX_RE.match(str(taste.get("palette", {}).get("accent", ""))):
        errs.append("taste.palette.accent: must be a #RRGGBB hex string")

    presenter = p["presenter"]
    if presenter.get("adapter") not in {"gemini_web", "flow_browser_pool", "qwen3_latentsync"}:
        errs.append("presenter.adapter: unsupported adapter")
    if presenter.get("auth_mode") not in {"browser_login_only", "local_gpu"}:
        errs.append("presenter.auth_mode: unsupported auth_mode")

    constraints = p["constraints"]
    if not isinstance(constraints.get("background_music"), bool):
        errs.append("constraints.background_music: must be boolean")
    if constraints.get("seam_mode") not in {"auto", "broadcast_cut", "morph"}:
        errs.append("constraints.seam_mode: must be auto, broadcast_cut, or morph")

    return errs
