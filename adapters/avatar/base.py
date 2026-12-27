from __future__ import annotations

from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any

from engine.models import AdapterResult, Beat


class AvatarAdapter(ABC):
    """Abstract contract for avatar + voice generation backends."""

    name: str

    @abstractmethod
    def generate_beat(
        self,
        beat: Beat,
        presenter: dict[str, Any],
        constraints: dict[str, Any],
        output_dir: Path,
        *,
        dry_run: bool = True,
    ) -> AdapterResult:
        """Generate or reuse a cached video clip for one Beat."""
