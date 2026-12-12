"""Run the AI runtime: ``cd backend && python -m otra_ai``."""

from __future__ import annotations

import uvicorn

from .app import create_app
from .settings import AISettings


def main() -> None:
    settings = AISettings()
    uvicorn.run(
        create_app(settings),
        host=settings.ai_host,
        port=settings.ai_port,
        log_level="info",
    )


if __name__ == "__main__":
    main()
