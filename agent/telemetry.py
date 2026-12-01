"""OpenTelemetry set-up for the Strands agent. Called once by the hosting entrypoint."""

from __future__ import annotations

import os

from strands.telemetry import StrandsTelemetry


def setup_telemetry(*, otlp: bool | None = None, console: bool = False) -> StrandsTelemetry:
    """Create the (global) tracer provider and the exporters asked for.

    OTLP is on when `otlp` is True, or when it is None and OTEL_EXPORTER_OTLP_ENDPOINT is set.
    """
    use_otlp = bool(os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT")) if otlp is None else otlp
    telemetry = StrandsTelemetry()
    if use_otlp:
        telemetry.setup_otlp_exporter()
    if console:
        telemetry.setup_console_exporter()
    telemetry.setup_meter(enable_console_exporter=console, enable_otlp_exporter=use_otlp)
    return telemetry
