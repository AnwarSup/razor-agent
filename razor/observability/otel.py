"""OpenTelemetry integration + Prometheus metrics exporter.

Provides:
- OTLP span export (optional, requires opentelemetry-sdk)
- Prometheus /metrics endpoint (stdlib, no deps)
- Telemetry bridge: converts Razor Telemetry → OTLP/Prometheus format
"""

from __future__ import annotations

import threading
import time
from typing import Any


class PrometheusExporter:
    """Prometheus-compatible metrics exporter (zero dependencies).

    Exposes metrics in Prometheus text format from Razor Telemetry.
    Thread-safe.
    """

    def __init__(self, telemetry: Any = None):
        self._telemetry = telemetry
        self._lock = threading.Lock()
        self._custom_metrics: dict[str, tuple[str, str, float]] = {}  # name → (type, help, value)

    def set_telemetry(self, telemetry: Any) -> None:
        """Set telemetry source."""
        self._telemetry = telemetry

    def gauge(self, name: str, value: float, help_text: str = "") -> None:
        """Set a gauge metric."""
        with self._lock:
            self._custom_metrics[name] = ("gauge", help_text, value)

    def counter(self, name: str, value: float, help_text: str = "") -> None:
        """Increment a counter metric."""
        with self._lock:
            if name in self._custom_metrics:
                _, _, current = self._custom_metrics[name]
                self._custom_metrics[name] = ("counter", help_text, current + value)
            else:
                self._custom_metrics[name] = ("counter", help_text, value)

    def render(self) -> str:
        """Render all metrics in Prometheus text format."""
        lines: list[str] = []

        # Custom metrics
        with self._lock:
            for name, (mtype, help_text, value) in self._custom_metrics.items():
                safe_name = name.replace("-", "_").replace(".", "_")
                if help_text:
                    lines.append(f"# HELP {safe_name} {help_text}")
                lines.append(f"# TYPE {safe_name} {mtype}")
                lines.append(f"{safe_name} {value}")

        # Telemetry metrics
        if self._telemetry:
            metrics = self._telemetry.get()
            for key, value in metrics.items():
                if isinstance(value, (int, float)):
                    safe_name = f"razor_{key}".replace("-", "_")
                    mtype = "counter" if "total" in key or "saved" in key else "gauge"
                    lines.append(f"# TYPE {safe_name} {mtype}")
                    lines.append(f"{safe_name} {value}")

        return "\n".join(lines) + "\n"


class OTLPSpanExporter:
    """OTLP span exporter (optional, requires opentelemetry-sdk).

    Falls back gracefully when opentelemetry is not installed.
    """

    def __init__(self, endpoint: str = "http://localhost:4317"):
        self._endpoint = endpoint
        self._tracer = None
        self._available = False
        self._init_sdk()

    def _init_sdk(self) -> None:
        try:
            from opentelemetry import trace
            from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter as _OTLP
            from opentelemetry.sdk.trace import TracerProvider
            from opentelemetry.sdk.trace.export import BatchSpanProcessor

            provider = TracerProvider()
            processor = BatchSpanProcessor(_OTLP(endpoint=self._endpoint))
            provider.add_span_processor(processor)
            trace.set_tracer_provider(provider)
            self._tracer = trace.get_tracer("razor-agent")
            self._available = True
        except ImportError:
            self._available = False

    @property
    def available(self) -> bool:
        return self._available

    def start_span(self, name: str, attributes: dict[str, Any] | None = None) -> Any:
        """Start a new span. Returns context manager."""
        if not self._tracer:
            return _NoOpSpan()
        return self._tracer.start_as_current_span(name, attributes=attributes or {})


class _NoOpSpan:
    """No-op span when OpenTelemetry is not available."""

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass

    def set_attribute(self, key: str, value: Any) -> None:
        pass

    def add_event(self, name: str, attributes: dict | None = None) -> None:
        pass

    def set_status(self, status: Any) -> None:
        pass
