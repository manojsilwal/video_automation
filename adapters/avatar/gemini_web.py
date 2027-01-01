from __future__ import annotations

import os
from pathlib import Path
import re
import shutil
import subprocess
from typing import Any

from engine.models import AdapterResult, Beat

from .base import AvatarAdapter

REPO_ROOT = Path(__file__).resolve().parents[2]
PROFILE_BASE_DIR = "~/.video-factory/chrome-profiles"
DEFAULT_PROFILE_DIR = f"{PROFILE_BASE_DIR}/gemini-web"
WORKER_SCRIPT = REPO_ROOT / "scripts" / "gemini_web_worker.mjs"
GEMINI_APP_URL = "https://gemini.google.com/app"
DEFAULT_MODEL = "Helium"
DEFAULT_TIMEOUT_SEC = 300

_GEMINI_PROFILE_DIR_RE = re.compile(r"^gemini-web(?:[-_](\d+|[A-Za-z0-9_-]+))?$")


def _expand_profile_entries(raw_entries: list[str] | None) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()
    for entry in raw_entries or []:
        for part in str(entry).split(","):
            cleaned = part.strip()
            if not cleaned:
                continue
            expanded = os.path.expanduser(cleaned)
            if expanded not in seen:
                seen.add(expanded)
                result.append(expanded)
    return result


def _gemini_profile_sort_key(path: Path) -> tuple[int, int, str]:
    name = path.name
    if name == "gemini-web":
        return (0, 0, name)
    match = _GEMINI_PROFILE_DIR_RE.match(name)
    suffix = match.group(1) if match else ""
    if suffix and suffix.isdigit():
        return (1, int(suffix), name)
    return (2, 0, name)


def _list_sibling_gemini_profiles(base_dir: Path) -> list[str]:
    if not base_dir.exists() or not base_dir.is_dir():
        return []
    candidates = [
        child
        for child in base_dir.iterdir()
        if child.is_dir() and _GEMINI_PROFILE_DIR_RE.match(child.name)
    ]
    candidates.sort(key=_gemini_profile_sort_key)
    return [str(child) for child in candidates]


def discover_gemini_profile_pool(
    preferred: list[str] | None = None,
    *,
    allow_failover: bool = True,
    base_dir: str | Path = PROFILE_BASE_DIR,
) -> list[str]:
    """Return an ordered, deduplicated list of Gemini Web Chrome profile dirs.

    Matches sibling `gemini-web*` directories (excluding `aistudio-web`) in
    natural order (`gemini-web`, `gemini-web-2`, `gemini-web-3`, ...).
    """
    pool: list[str] = []
    seen: set[str] = set()

    def _append(path_str: str) -> None:
        if path_str and path_str not in seen:
            seen.add(path_str)
            pool.append(path_str)

    explicit = _expand_profile_entries(preferred)
    if explicit:
        for p in explicit:
            _append(p)
        if allow_failover and len(pool) == 1:
            for sib in _list_sibling_gemini_profiles(Path(pool[0]).parent):
                _append(sib)
        return pool if allow_failover else pool[:1]

    env_dirs_raw = os.environ.get("VIDEO_AUTO_GEMINI_PROFILE_DIRS", "").strip()
    if env_dirs_raw:
        env_tokens = [tok for chunk in env_dirs_raw.split(os.pathsep) for tok in chunk.split(",")]
        for p in _expand_profile_entries(env_tokens):
            _append(p)
        if pool:
            return pool if allow_failover else pool[:1]

    env_single = os.environ.get("VIDEO_AUTO_GEMINI_PROFILE_DIR", "").strip()
    if env_single:
        _append(os.path.expanduser(env_single))

    if allow_failover:
        resolved_base = Path(os.path.expanduser(str(base_dir)))
        for sib in _list_sibling_gemini_profiles(resolved_base):
            _append(sib)

    if not pool:
        _append(os.path.expanduser(DEFAULT_PROFILE_DIR))
    return pool if allow_failover else pool[:1]

_ALLOWED_CUE_KEYWORDS = (
    "below chin",
    "lip",
    "micro-pause",
    "closing pause",
    "unhurried",
    "microphone distance",
)
_META_CUE_BLOCKLIST = (
    "introstudioanchor",
    "720p",
    "refer exclusively",
    "teach 1 to 2",
    "everyday example",
    "plain layman",
)
_REDUNDANT_MUSIC_RE = re.compile(
    r",?\s*zero\s+(?:background music|ambient noise|sound effects)",
    re.IGNORECASE,
)


def _clean_delivery_cues(raw_cues: str) -> str:
    """Keep concise vocal/framing cues and strip planner/pipeline meta-strings."""
    segments = [s.strip() for s in str(raw_cues or "").split(";") if s.strip()]
    kept: list[str] = []
    seen: set[str] = set()
    for idx, seg in enumerate(segments):
        seg_l = seg.lower()
        if any(bad in seg_l for bad in _META_CUE_BLOCKLIST):
            continue
        if idx > 0 and not any(ok in seg_l for ok in _ALLOWED_CUE_KEYWORDS):
            continue
        cleaned = _REDUNDANT_MUSIC_RE.sub("", seg).strip(" ,.;")
        if not cleaned:
            continue
        key = cleaned.lower()
        if key in seen:
            continue
        seen.add(key)
        candidate = "; ".join([*kept, cleaned])
        if kept and len(candidate) > 210:
            break
        kept.append(cleaned)
    result = "; ".join(kept)
    if len(result) > 210:
        result = result[:210].rsplit(" ", 1)[0].rstrip(" ,.;")
    return result


class GeminiWebAdapter(AvatarAdapter):
    """Browser-login-only Gemini Web App (https://gemini.google.com/app) video adapter.

    Uses a persistent Desktop Chrome profile driven by scripts/gemini_web_worker.mjs
    with zero API keys and zero Google Flow credits.
    """

    name = "gemini_web"

    def build_prompt(
        self,
        beat: Beat,
        presenter: dict[str, Any],
        constraints: dict[str, Any],
    ) -> str:
        dur = (
            10
            if beat.estimated_sec <= 10.5
            else max(5, min(15, round(beat.estimated_sec)))
        )
        if dur == 10:
            speak_end = min(8.2, max(6.8, round((beat.word_count / 130.0) * 60.0 + 0.8, 1)))
        else:
            speak_end = max(3.5, round(dur - 1.1, 1))
        default_cues = (
            "slow, calm, unhurried 130 WPM conversational teacher pace, "
            "warm soft-spoken voice, steady low-key pitch, close studio mic clarity, "
            "relaxed pauses between sentences"
        )
        cues = _clean_delivery_cues(str(presenter.get("delivery_cues") or default_cues)) or default_cues
        spoken = " ".join(beat.text.replace('"', "").replace("`", "").split())
        framing_clause = (
            "with relaxed still shoulders and hands resting calmly below frame."
            if beat.layout == "pip"
            else "with relaxed still posture and natural blinking."
        )
        music_clause = (
            "Clean studio voice only, zero background music, zero sound effects."
            if not constraints.get("background_music", False)
            else "Clean studio voice."
        )
        return (
            f"Generate a {dur}-second 16:9 video. Animate this studio portrait with a static locked-off "
            f"eye-level camera, zero cuts, zero on-screen text. "
            f"Keep the exact studio background, lighting, wardrobe, and desk microphone from the attached image, "
            f"{framing_clause} "
            f"0.0-{speak_end} s: Speaks slowly and unhurriedly to camera ({cues}): \"{spoken}\" "
            f"{speak_end}-{dur:.1f} s: Calm eye contact and subtle warm smile closing pause. "
            f"{music_clause}"
        )

    def resolve_anchor_image(self, presenter: dict[str, Any], output_dir: Path) -> Path | None:
        for key in ("intro_anchor_uri", "character_ref"):
            raw_uri = presenter.get(key)
            if isinstance(raw_uri, str) and raw_uri.strip() and not raw_uri.strip().startswith("@"):
                expanded = Path(os.path.expanduser(raw_uri.strip()))
                candidate = expanded if expanded.is_absolute() else (REPO_ROOT / expanded)
                if candidate.exists() and candidate.is_file():
                    return candidate.resolve()

        fallback = output_dir.parent / "intro_anchor.png"
        if fallback.exists() and fallback.is_file():
            return fallback.resolve()

        default_anchor = REPO_ROOT / "avatars" / "manoj" / "studio_mic_anchor.png"
        if default_anchor.exists() and default_anchor.is_file():
            return default_anchor.resolve()
        return None

    def build_worker_command(
        self,
        beat: Beat,
        prompt: str,
        out_path: Path,
        anchor_path: Path | None,
        *,
        profile_dir: str | None = None,
        cdp_port: int | None = None,
        model: str | None = None,
        headless: bool = False,
        timeout_sec: int = DEFAULT_TIMEOUT_SEC,
    ) -> list[str]:
        node_bin = os.environ.get("VIDEO_AUTO_GEMINI_NODE_BIN", "node")
        duration = max(5, min(15, round(beat.estimated_sec)))
        resolved_model = (
            os.environ.get("VIDEO_AUTO_GEMINI_MODEL", DEFAULT_MODEL) if model is None else model
        ).strip()
        cmd = [
            node_bin,
            str(WORKER_SCRIPT),
            "generate",
            "--out",
            str(out_path),
            "--prompt",
            prompt,
            "--duration",
            str(duration),
            "--aspect-ratio",
            "16:9",
            "--timeout-sec",
            str(timeout_sec),
        ]
        if resolved_model:
            cmd.extend(["--model", resolved_model])
        if anchor_path is not None:
            cmd.extend(["--ref-image", str(anchor_path)])
        if cdp_port:
            cmd.extend(["--cdp-port", str(cdp_port)])
        else:
            resolved_profile = os.path.expanduser(
                profile_dir or os.environ.get("VIDEO_AUTO_GEMINI_PROFILE_DIR", DEFAULT_PROFILE_DIR)
            )
            cmd.extend(["--profile-dir", resolved_profile])
        if headless:
            cmd.append("--headless")
        return cmd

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
        canonical_path = output_dir / f"{beat.beat_id}.mp4"
        hashed_path = output_dir / f"{beat.beat_id}_{beat.content_hash[:8]}.mp4"

        for existing in (canonical_path, hashed_path):
            if existing.exists() and existing.stat().st_size > 0:
                return AdapterResult(
                    beat_id=beat.beat_id,
                    provider=self.name,
                    video_path=str(existing),
                    duration_sec=beat.estimated_sec,
                    cached=True,
                    notes="cache_hit",
                )

        prompt = self.build_prompt(beat, presenter, constraints)
        anchor_path = self.resolve_anchor_image(presenter, output_dir)

        if dry_run:
            return AdapterResult(
                beat_id=beat.beat_id,
                provider=self.name,
                video_path=str(canonical_path),
                duration_sec=beat.estimated_sec,
                cached=False,
                notes=f"dry_run: gemini_web ({GEMINI_APP_URL}) anchor={anchor_path or 'none'}",
            )

        if not WORKER_SCRIPT.exists():
            raise RuntimeError(f"Gemini Web worker script missing: {WORKER_SCRIPT}")

        node_bin = os.environ.get("VIDEO_AUTO_GEMINI_NODE_BIN", "node")
        if shutil.which(node_bin) is None:
            raise RuntimeError(
                f"Node runtime not found on PATH ({node_bin!r}). Install Node.js 18+ to run gemini_web."
            )

        cdp_raw = os.environ.get("VIDEO_AUTO_GEMINI_CDP_PORT", "").strip()
        cdp_port = int(cdp_raw) if cdp_raw.isdigit() and int(cdp_raw) > 0 else None
        headless = os.environ.get("VIDEO_AUTO_GEMINI_HEADLESS", "").strip().lower() in {
            "1",
            "true",
            "yes",
        }
        timeout_raw = os.environ.get("VIDEO_AUTO_GEMINI_TIMEOUT_SEC", "").strip()
        timeout_sec = int(timeout_raw) if timeout_raw.isdigit() and int(timeout_raw) > 0 else DEFAULT_TIMEOUT_SEC

        cmd = self.build_worker_command(
            beat,
            prompt,
            canonical_path,
            anchor_path,
            cdp_port=cdp_port,
            headless=headless,
            timeout_sec=timeout_sec,
        )
        proc = subprocess.run(cmd, check=False, capture_output=True, text=True)
        if proc.returncode != 0 or not canonical_path.exists() or canonical_path.stat().st_size == 0:
            raise RuntimeError(
                "Gemini Web generation failed.\n"
                f"Command: {' '.join(cmd)}\n"
                f"Exit code: {proc.returncode}\n"
                f"Stdout:\n{proc.stdout.strip()}\n"
                f"Stderr:\n{proc.stderr.strip()}\n"
                "Setup checks:\n"
                "  1. cd scripts && PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD=1 npm install\n"
                "  2. python3 -m entrypoints.cli gemini-login"
            )

        return AdapterResult(
            beat_id=beat.beat_id,
            provider=self.name,
            video_path=str(canonical_path),
            duration_sec=beat.estimated_sec,
            cached=False,
            notes="generated_via_gemini_web",
        )
