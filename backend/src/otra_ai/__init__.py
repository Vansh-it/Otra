"""OTRA's AI runtime: one orchestrator, sequential provider fallback, grounded context.

Imports are lazy on purpose. ``otra_ai.snapshot`` is used by the news pipeline,
and the FastAPI app imports the news store; importing the app here would make
that dependency circular depending on which module a caller imports first.
"""

from __future__ import annotations

from typing import Any

__all__ = ["AIBrain", "AISettings", "create_app"]


def __getattr__(name: str) -> Any:
    if name == "create_app":
        from .app import create_app

        return create_app
    if name == "AIBrain":
        from .brain import AIBrain

        return AIBrain
    if name == "AISettings":
        from .settings import AISettings

        return AISettings
    raise AttributeError(f"module 'otra_ai' has no attribute {name!r}")
