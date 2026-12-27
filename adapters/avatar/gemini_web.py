from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess
from typing import Any

from engine.models import AdapterResult, Beat

from .base import AvatarAdapter

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_PROFILE_DIR = "~/.video-factory/chrome-profiles/gemini-web"
WORKER_SCRIPT = REPO_ROOT / "scripts" / "gemini_web_worker.mjs"
GEMINI_APP_URL = "https://gemini.google.com/app"
DEFAULT_MODEL = "Neon High"
DEFAULT_TIMEOUT_SEC = 600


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
            max(5, min(10, round(beat.estimated_sec)))
            if beat.estimated_sec <= 10.5
            else max(5, min(15, round(beat.estimated_sec)))
        )
        speak_end = max(3.5, round(dur - 1.1, 1))
        cues = str(
            presenter.get(
                "delivery_cues",
                (
                    "slow, calm, unhurried 130-135 WPM conversational teacher pace, "
                    "warm soft-spoken natural Nepali-English cadence, steady low-key pitch, "
                    "close broadcast condenser mic clarity, relaxed pauses between sentences"
                ),
            )
        ).strip()
        spoken = " ".join(beat.text.replace('"', "").replace("`", "").split())
        anchor_clause = (
            "Match the attached studio reference anchor image: dark charcoal knit crewneck sweater over a white "
            "collared shirt, warm minimalist home studio with light-wood bookshelf left and floating shelves with "
            "a framed abstract print right, soft warm diffused key lighting."
            if beat.anchor_ref is not None
            else (
                "Establish the warm studio setup matching the attached reference anchor image: dark charcoal knit "
                "crewneck sweater over a white collared shirt, light-wood bookshelf left, floating shelves with framed "
                "abstract print right, soft warm diffused key lighting."
            )
        )
        mic_clause = (
            "Eye-level medium close-up seated calmly at a clean wooden desk directly behind a sleek matte-black "
            "studio broadcast microphone positioned cleanly in the lower foreground well below chin level so it "
            "never obscures his mouth or face."
        )
        framing_clause = (
            " Relaxed still shoulders with hands resting calmly below frame."
            if beat.layout == "pip"
            else " Relaxed posture, subtle natural blinking, understated lip movement."
        )
        music_clause = (
            "Clean studio voice only, zero background music, zero sound effects."
            if not constraints.get("background_music", False)
            else "Clean studio voice."
        )
        return (
            f"Generate a {dur}-second 16:9 video. {mic_clause} "
            f"Static locked-off tripod camera, zero camera movement, zero cuts, and zero on-screen text or subtitles. "
            f"{anchor_clause}{framing_clause} "
            f"0.0-{speak_end} s: Speak slowly, calmly, and unhurriedly verbatim to the camera ({cues}) with natural "
            f"relaxed pauses between sentences: \"{spoken}\" "
            f"{speak_end}-{dur:.1f} s: Hold gentle eye contact with a subtle calm smile during a quiet closing pause. "
            f"{music_clause}"
        )

    def resolve_anchor_image(self, presenter: dict[str, Any], output_dir: Path) -> Path | None:
        raw_uri = presenter.get("intro_anchor_uri")
        if isinstance(raw_uri, str) and raw_uri.strip():
            expanded = Path(os.path.expanduser(raw_uri.strip()))
            candidate = expanded if expanded.is_absolute() else (REPO_ROOT / expanded)
            if candidate.exists() and candidate.is_file():
                return candidate.resolve()

        fallback = output_dir.parent / "intro_anchor.png"
        if fallback.exists() and fallback.is_file():
            return fallback.resolve()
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
