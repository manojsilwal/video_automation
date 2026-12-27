from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import time
from typing import Any, Iterator

_SECRET_PATTERNS = [
    re.compile(r"github_pat_[A-Za-z0-9_]+"),
    re.compile(r"gh[pousr]_[A-Za-z0-9]+"),
    re.compile(r"sk-[A-Za-z0-9_-]{16,}"),
    re.compile(r"AKIA[0-9A-Z]{16}"),
    re.compile(r"(?i)(Bearer\s+)[A-Za-z0-9._~+/=-]{12,}"),
    re.compile(r"(?i)((?:token|api[_-]?key|secret|password)\s*[=:]\s*[\"']?)[^\s\"',;}]+"),
]


def redact_secrets(value: Any) -> Any:
    """Recursively redact tokens, API keys, and passwords from log payloads."""
    if isinstance(value, str):
        out = value
        for pat in _SECRET_PATTERNS:
            if pat.groups >= 1:
                out = pat.sub(r"\1[REDACTED]", out)
            else:
                out = pat.sub("[REDACTED]", out)
        return out
    if isinstance(value, list):
        return [redact_secrets(item) for item in value]
    if isinstance(value, tuple):
        return [redact_secrets(item) for item in value]
    if isinstance(value, dict):
        redacted: dict[str, Any] = {}
        for k, v in value.items():
            if any(tok in str(k).lower() for tok in ("token", "secret", "password", "api_key", "authorization")):
                redacted[k] = "[REDACTED]" if v else v
            else:
                redacted[k] = redact_secrets(v)
        return redacted
    return value


def _excerpt(text: str | None, limit: int = 400) -> str:
    if not text:
        return ""
    clean = str(redact_secrets(text)).strip()
    if len(clean) <= limit:
        return clean
    return clean[:limit] + "...[truncated]"


def make_run_id(episode_id: str) -> str:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    safe = re.sub(r"[^a-zA-Z0-9._-]", "_", episode_id)[:40]
    return f"{safe}_{stamp}"


class RunLogger:
    """Structured JSONL event logger + tool/refiner trace collector per run."""

    def __init__(
        self,
        *,
        runs_dir: str | Path = "runs",
        episode_id: str,
        run_id: str | None = None,
        verbose: bool = False,
    ) -> None:
        self.episode_id = episode_id
        self.run_id = run_id or make_run_id(episode_id)
        self.runs_dir = Path(runs_dir)
        self.run_dir = self.runs_dir / self.run_id
        self.run_dir.mkdir(parents=True, exist_ok=True)
        self.events_path = self.run_dir / "events.jsonl"
        self.tool_traces_path = self.run_dir / "tool_traces.log"
        self.refiner_diffs_path = self.run_dir / "refiner_diffs.jsonl"
        self.verbose = verbose

    def emit(
        self,
        *,
        agent_role: str,
        stage: str,
        event: str,
        status: str = "ok",
        beat_id: str | None = None,
        duration_ms: float = 0.0,
        error: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        record: dict[str, Any] = {
            "ts": datetime.now(timezone.utc).isoformat(),
            "run_id": self.run_id,
            "episode_id": self.episode_id,
            "beat_id": beat_id,
            "agent_role": agent_role,
            "stage": stage,
            "event": event,
            "duration_ms": round(float(duration_ms), 2),
            "status": status,
            "error": redact_secrets(error) if error is not None else None,
            "metadata": redact_secrets(metadata or {}),
        }
        with self.events_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record) + "\n")
        if self.verbose:
            print(f"[{record['agent_role']}/{record['stage']}] {record['event']} status={record['status']} ({record['duration_ms']}ms)")
        return record

    @contextmanager
    def stage(
        self,
        *,
        agent_role: str,
        stage: str,
        beat_id: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> Iterator[None]:
        t0 = time.perf_counter()
        self.emit(agent_role=agent_role, stage=stage, event="start", status="running", beat_id=beat_id, metadata=metadata)
        try:
            yield
        except Exception as exc:
            ms = (time.perf_counter() - t0) * 1000.0
            self.emit(
                agent_role=agent_role,
                stage=stage,
                event="end",
                status="error",
                beat_id=beat_id,
                duration_ms=ms,
                error=f"{type(exc).__name__}: {exc}",
                metadata=metadata,
            )
            raise
        else:
            ms = (time.perf_counter() - t0) * 1000.0
            self.emit(
                agent_role=agent_role,
                stage=stage,
                event="end",
                status="ok",
                beat_id=beat_id,
                duration_ms=ms,
                metadata=metadata,
            )

    def record_subprocess(
        self,
        *,
        agent_role: str,
        stage: str,
        cmd: list[str] | str,
        returncode: int,
        duration_ms: float,
        stdout: str = "",
        stderr: str = "",
        beat_id: str | None = None,
    ) -> dict[str, Any]:
        safe_cmd = redact_secrets(cmd if isinstance(cmd, list) else str(cmd))
        out_exc = _excerpt(stdout)
        err_exc = _excerpt(stderr)
        with self.tool_traces_path.open("a", encoding="utf-8") as fh:
            fh.write(
                f"=== [{stage}] rc={returncode} ({duration_ms:.1f}ms) ===\n"
                f"CMD: {safe_cmd}\n"
                f"STDOUT: {out_exc}\n"
                f"STDERR: {err_exc}\n\n"
            )
        return self.emit(
            agent_role=agent_role,
            stage=stage,
            event="subprocess",
            status="ok" if returncode == 0 else "error",
            beat_id=beat_id,
            duration_ms=duration_ms,
            error=err_exc if returncode != 0 else None,
            metadata={
                "cmd": safe_cmd,
                "returncode": returncode,
                "stdout_excerpt": out_exc,
                "stderr_excerpt": err_exc,
            },
        )

    def record_refiner_diff(
        self,
        *,
        lesson_applied: list[str],
        prompt_override_diff: dict[str, Any],
        failing_beat_ids: list[str],
    ) -> dict[str, Any]:
        diff_rec = redact_secrets(
            {
                "ts": datetime.now(timezone.utc).isoformat(),
                "run_id": self.run_id,
                "episode_id": self.episode_id,
                "lesson_applied": lesson_applied,
                "prompt_override_diff": prompt_override_diff,
                "failing_beat_ids": failing_beat_ids,
            }
        )
        with self.refiner_diffs_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(diff_rec) + "\n")
        return self.emit(
            agent_role="RefinerAgent",
            stage="refine",
            event="lesson_applied",
            status="ok",
            metadata=diff_rec,
        )

    def write_artifact_json(self, filename: str, data: dict[str, Any]) -> Path:
        path = self.run_dir / filename
        path.write_text(json.dumps(redact_secrets(data), indent=2) + "\n", encoding="utf-8")
        return path


def load_run_events(run_id: str, runs_dir: str | Path = "runs") -> list[dict[str, Any]]:
    path = Path(runs_dir) / run_id / "events.jsonl"
    if not path.exists():
        raise FileNotFoundError(f"No event log found at {path}")
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def summarize_run_log(run_id: str, runs_dir: str | Path = "runs", *, slow_ms: float = 500.0) -> dict[str, Any]:
    events = load_run_events(run_id, runs_dir=runs_dir)
    failures = [e for e in events if e.get("status") == "error" or e.get("error")]
    slow_stages = sorted(
        [e for e in events if float(e.get("duration_ms", 0.0)) >= slow_ms],
        key=lambda e: float(e.get("duration_ms", 0.0)),
        reverse=True,
    )
    retried_beats = sorted(
        {
            str(e.get("beat_id"))
            for e in events
            if e.get("event") == "retry_queued" and e.get("beat_id")
        }
    )
    return {
        "run_id": run_id,
        "event_count": len(events),
        "failure_count": len(failures),
        "failures": failures,
        "slow_stages": slow_stages,
        "retried_beats": retried_beats,
    }


def format_debug_summary(summary: dict[str, Any], *, only_errors: bool = False) -> str:
    lines = [
        f"Run: {summary['run_id']}",
        f"Events: {summary['event_count']} | Failures: {summary['failure_count']} | Retried beats: {len(summary['retried_beats'])}",
    ]
    if summary["retried_beats"]:
        lines.append("Retried: " + ", ".join(summary["retried_beats"]))
    if summary["failures"]:
        lines.append("Failures:")
        for f in summary["failures"]:
            lines.append(
                f"  - [{f.get('agent_role')}/{f.get('stage')}] beat={f.get('beat_id')} err={f.get('error')}"
            )
    if not only_errors and summary["slow_stages"]:
        lines.append("Slow stages:")
        for s in summary["slow_stages"][:5]:
            lines.append(
                f"  - [{s.get('agent_role')}/{s.get('stage')}] {s.get('duration_ms')}ms status={s.get('status')}"
            )
    return "\n".join(lines)
