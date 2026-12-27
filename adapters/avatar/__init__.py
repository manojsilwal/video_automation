from __future__ import annotations

from .base import AvatarAdapter
from .flow_browser_pool import FlowBrowserPoolAdapter
from .gemini_web import GeminiWebAdapter
from .qwen3_latentsync import Qwen3LatentSyncAdapter

_REGISTRY: dict[str, type[AvatarAdapter]] = {
    "gemini_web": GeminiWebAdapter,
    "flow_browser_pool": FlowBrowserPoolAdapter,
    "qwen3_latentsync": Qwen3LatentSyncAdapter,
}


def get_adapter(name: str) -> AvatarAdapter:
    cls = _REGISTRY.get(name)
    if cls is None:
        raise ValueError(f"Unknown avatar adapter: {name!r}. Options: {sorted(_REGISTRY)}")
    return cls()


__all__ = [
    "AvatarAdapter",
    "GeminiWebAdapter",
    "FlowBrowserPoolAdapter",
    "Qwen3LatentSyncAdapter",
    "get_adapter",
]
