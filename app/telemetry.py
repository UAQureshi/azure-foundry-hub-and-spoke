"""OpenTelemetry + structlog bootstrap.

Wires Azure Monitor OpenTelemetry (traces, logs, metrics) and configures
structlog to emit JSON logs that OTel can correlate with active spans.
"""
from __future__ import annotations

import logging
import sys

import structlog
from opentelemetry import trace

from .config import Settings

_tracer: trace.Tracer | None = None


def configure_telemetry(settings: Settings) -> None:
    """Initialise Azure Monitor OTel distro (if configured) and structlog."""
    if settings.telemetry_enabled:
        # Lazy import so local dev without the distro still works.
        from azure.monitor.opentelemetry import configure_azure_monitor

        configure_azure_monitor(
            connection_string=settings.applicationinsights_connection_string,
            resource_attributes={"service.name": settings.otel_service_name},
            logger_name="app",
        )

    _configure_structlog(settings.log_level)


def _configure_structlog(level: str) -> None:
    logging.basicConfig(
        format="%(message)s",
        stream=sys.stdout,
        level=getattr(logging, level.upper(), logging.INFO),
    )
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso"),
            _inject_trace_context,
            structlog.processors.StackInfoRenderer(),
            structlog.processors.format_exc_info,
            structlog.processors.JSONRenderer(),
        ],
        wrapper_class=structlog.make_filtering_bound_logger(
            getattr(logging, level.upper(), logging.INFO)
        ),
        cache_logger_on_first_use=True,
    )


def _inject_trace_context(_, __, event_dict: dict) -> dict:
    span = trace.get_current_span()
    ctx = span.get_span_context() if span else None
    if ctx and ctx.is_valid:
        event_dict["trace_id"] = f"{ctx.trace_id:032x}"
        event_dict["span_id"] = f"{ctx.span_id:016x}"
    return event_dict


def tracer() -> trace.Tracer:
    global _tracer
    if _tracer is None:
        _tracer = trace.get_tracer("agent-hub")
    return _tracer
