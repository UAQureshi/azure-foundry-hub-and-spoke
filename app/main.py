"""FastAPI entry point."""
from __future__ import annotations

from contextlib import asynccontextmanager

import structlog
from fastapi import FastAPI

from .agents.foundry_client import shutdown_foundry_agents
from .agents.hub import Hub
from .api import chat, health
from .config import get_settings
from .telemetry import configure_telemetry

log = structlog.get_logger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    configure_telemetry(settings)

    # Instrument frameworks after Azure Monitor is configured.
    try:
        from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
        from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor

        FastAPIInstrumentor.instrument_app(app)
        HTTPXClientInstrumentor().instrument()
    except Exception:  # noqa: BLE001 - don't block startup on instrumentation
        log.warning("telemetry.instrumentation_failed", exc_info=True)

    app.state.settings = settings
    app.state.hub = Hub(settings)
    log.info(
        "startup.ready",
        foundry_enabled=settings.foundry_enabled,
        telemetry_enabled=settings.telemetry_enabled,
    )
    try:
        yield
    finally:
        await shutdown_foundry_agents()
        log.info("shutdown.complete")


app = FastAPI(
    title="Agent Hub",
    version="0.1.0",
    description="Hub-and-spoke multi-agent retail banking demo.",
    lifespan=lifespan,
)

app.include_router(health.router)
app.include_router(chat.router)
