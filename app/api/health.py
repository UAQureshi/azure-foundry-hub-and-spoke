"""Liveness and readiness endpoints."""
from __future__ import annotations

from fastapi import APIRouter, Depends

from ..config import Settings, get_settings
from ..models import Health

router = APIRouter(tags=["health"])


@router.get("/healthz", response_model=Health)
def healthz(settings: Settings = Depends(get_settings)) -> Health:
    return Health(
        status="ok",
        foundry_enabled=settings.foundry_enabled,
        telemetry_enabled=settings.telemetry_enabled,
    )


@router.get("/readyz", response_model=Health)
def readyz(settings: Settings = Depends(get_settings)) -> Health:
    return Health(
        status="ok" if settings.foundry_enabled else "degraded",
        foundry_enabled=settings.foundry_enabled,
        telemetry_enabled=settings.telemetry_enabled,
    )
