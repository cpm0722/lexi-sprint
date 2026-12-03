"""OpenTelemetry distributed tracing setup for FastAPI and Google ADK spans."""

from __future__ import annotations

import structlog
from opentelemetry import trace
from opentelemetry.sdk.resources import SERVICE_NAME, Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor, ConsoleSpanExporter

from backend.config.settings import AppSettings

logger = structlog.get_logger(__name__)
_configured = False


def configure_tracing(settings: AppSettings) -> trace.Tracer:
    """Initialize OpenTelemetry TracerProvider with Console, OTLP, or Cloud Trace exporter."""
    global _configured
    if _configured:
        return trace.get_tracer(settings.otel_service_name)

    resource = Resource.create({SERVICE_NAME: settings.otel_service_name})
    provider = TracerProvider(resource=resource)

    exporter_type = settings.otel_exporter_type.lower().strip()
    if exporter_type == "otlp" and settings.otel_exporter_otlp_endpoint:
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter

        exporter = OTLPSpanExporter(endpoint=settings.otel_exporter_otlp_endpoint)
        provider.add_span_processor(BatchSpanProcessor(exporter))
        logger.info("otel_exporter_configured", exporter="otlp")
    elif exporter_type == "cloud_trace":
        try:
            from opentelemetry.exporter.cloud_trace import CloudTraceSpanExporter  # type: ignore

            exporter = CloudTraceSpanExporter(project_id=settings.google_cloud_project or None)
            provider.add_span_processor(BatchSpanProcessor(exporter))
            logger.info("otel_exporter_configured", exporter="cloud_trace")
        except ImportError:
            logger.warning(
                "cloud_trace_exporter_unavailable_using_console",
                hint="Install opentelemetry-exporter-gcp-trace for direct Cloud Trace export.",
            )
            provider.add_span_processor(BatchSpanProcessor(ConsoleSpanExporter()))
    elif exporter_type == "console":
        # Lightweight console exporter for local dev when explicitly requested
        if settings.app_env != "test":
            provider.add_span_processor(BatchSpanProcessor(ConsoleSpanExporter()))

    trace.set_tracer_provider(provider)
    _configured = True
    return trace.get_tracer(settings.otel_service_name)


def get_tracer(name: str = "lexisprint-agent") -> trace.Tracer:
    """Return an OpenTelemetry tracer instance."""
    return trace.get_tracer(name)
