from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass(frozen=True)
class Beat:
    beat_id: str
    chapter: int
    chapter_title: str
    role: str  # "intro" | "body" | "outro"
    layout: str  # "fullscreen" | "pip"
    resolution: str  # "720p" | "360p"
    text: str
    word_count: int
    estimated_sec: float
    visual_primitive: str
    content_hash: str
    anchor_ref: str | None = None


@dataclass(frozen=True)
class BeatManifest:
    schema: str
    job_id: str
    title: str
    adapter: str
    background_music: bool
    seam_mode: str
    target_wpm: float
    estimated_total_sec: float
    beats: list[Beat] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class AdapterResult:
    beat_id: str
    provider: str
    video_path: str
    duration_sec: float
    cached: bool
    notes: str = ""


@dataclass(frozen=True)
class QAGateResult:
    gate: str
    passed: bool
    detail: str


@dataclass(frozen=True)
class QAReport:
    job_id: str
    passed: bool
    gates: list[QAGateResult]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
