"""ADK BasePlugin capturing Intent vs. Outcome structured logs and OpenTelemetry spans."""

from __future__ import annotations

import time
from typing import Any

import structlog
from google.adk.plugins import BasePlugin

from backend.observability.pii_redactor import redact_payload
from backend.observability.tracing import get_tracer

logger = structlog.get_logger(__name__)


class ObservabilityPlugin(BasePlugin):
    """Logs explicit tool intent before execution and actual outcome after execution."""

    def __init__(self) -> None:
        super().__init__(name="lexisprint_observability_plugin")
        self._tool_start_times: dict[str, float] = {}
        self._tracer = get_tracer("lexisprint.adk.plugin")

    async def before_tool_callback(
        self,
        *,
        tool: Any,
        tool_args: dict[str, Any],
        tool_context: Any,
    ) -> dict[str, Any] | None:
        """Record the agent's explicit intent and scrubbed arguments prior to tool execution."""
        tool_name = getattr(tool, "name", str(tool))
        invocation_id = getattr(tool_context, "invocation_id", "unknown")
        key = f"{invocation_id}:{tool_name}"
        self._tool_start_times[key] = time.perf_counter()

        logger.info(
            "agent_tool_intent",
            agent_name=getattr(tool_context, "agent_name", "unknown"),
            invocation_id=invocation_id,
            tool_name=tool_name,
            intended_args=redact_payload(tool_args),
        )
        return None

    async def after_tool_callback(
        self,
        *,
        tool: Any,
        tool_args: dict[str, Any],
        tool_context: Any,
        result: dict[str, Any],
    ) -> dict[str, Any] | None:
        """Record the actual tool execution outcome, latency, and status."""
        tool_name = getattr(tool, "name", str(tool))
        invocation_id = getattr(tool_context, "invocation_id", "unknown")
        key = f"{invocation_id}:{tool_name}"
        started = self._tool_start_times.pop(key, None)
        latency_ms = round((time.perf_counter() - started) * 1000, 2) if started else 0.0

        outcome_status = result.get("status", "unknown") if isinstance(result, dict) else "ok"
        with self._tracer.start_as_current_span(f"adk.tool.{tool_name}") as span:
            span.set_attribute("adk.tool.name", tool_name)
            span.set_attribute("adk.tool.status", str(outcome_status))
            span.set_attribute("adk.tool.latency_ms", latency_ms)

        logger.info(
            "agent_tool_outcome",
            agent_name=getattr(tool_context, "agent_name", "unknown"),
            invocation_id=invocation_id,
            tool_name=tool_name,
            outcome_status=outcome_status,
            latency_ms=latency_ms,
            error_code=result.get("error_code") if isinstance(result, dict) else None,
        )
        return None
