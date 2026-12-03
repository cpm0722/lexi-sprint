"""FastAPI application entrypoint with OpenTelemetry instrumentation and SPA static serving."""

from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path

import structlog
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor

from agents.plugins.async_memory import memory_consolidator
from backend.api.routes import router as api_router
from backend.config.settings import get_settings
from backend.db.database import init_db
from backend.observability.logging import configure_structured_logging
from backend.observability.tracing import configure_tracing

logger = structlog.get_logger(__name__)
FRONTEND_DIST = Path(__file__).resolve().parent.parent / "frontend" / "dist"


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Initialize structured logging, OpenTelemetry tracing, and async DB on startup."""
    settings = get_settings()
    configure_structured_logging(settings.log_level)
    configure_tracing(settings)
    await init_db()
    logger.info(
        "lexisprint_backend_started",
        app_env=settings.app_env,
        fast_model=settings.fast_model_name,
        reasoning_model=settings.reasoning_model_name,
    )
    yield
    await memory_consolidator.flush()
    logger.info("lexisprint_backend_stopped")


def create_app() -> FastAPI:
    """Create and configure the FastAPI application."""
    app = FastAPI(
        title="LexiSprint Agent API",
        description="Google ADK 2.0 domain English vocabulary & reading comprehension learning agent.",
        version="0.1.0",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.include_router(api_router)
    FastAPIInstrumentor.instrument_app(app)

    if FRONTEND_DIST.exists() and (FRONTEND_DIST / "index.html").exists():
        assets_dir = FRONTEND_DIST / "assets"
        if assets_dir.exists():
            app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

        @app.get("/{full_path:path}", include_in_schema=False)
        async def serve_spa(full_path: str):
            candidate = FRONTEND_DIST / full_path
            if full_path and candidate.exists() and candidate.is_file():
                return FileResponse(candidate)
            return FileResponse(FRONTEND_DIST / "index.html")

    return app


app = create_app()
