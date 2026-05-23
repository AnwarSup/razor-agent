"""Prometheus metrics endpoint for Razor Agent API."""

from __future__ import annotations

from fastapi import APIRouter, Response
from razor.observability.otel import PrometheusExporter

router = APIRouter(tags=["metrics"])

_exporter = PrometheusExporter()


def get_exporter() -> PrometheusExporter:
    return _exporter


@router.get("/metrics")
def metrics() -> Response:
    """Prometheus-compatible metrics endpoint."""
    return Response(
        content=_exporter.render(),
        media_type="text/plain; version=0.0.4; charset=utf-8",
    )
