"""Root Google ADK 2.0 multi-agent workflow, App configuration, compaction, and plugins.

Exposes ``root_agent`` and ``adk_app`` as standard entrypoints for ``agents-cli``,
``adk web``, ``adk eval``, and the FastAPI backend.
"""

from __future__ import annotations

from google.adk.agents import LlmAgent
from google.adk.apps import App
from google.adk.apps.app import EventsCompactionConfig
from google.adk.runners import Runner
from google.adk.sessions import DatabaseSessionService, InMemorySessionService

from agents.config import ModelTier, route_model
from agents.plugins.observability_plugin import ObservabilityPlugin
from agents.plugins.policy_plugin import PolicyGuardrailPlugin
from agents.prompts.constitutions import COORDINATOR_CONSTITUTION
from agents.sub_agents.answer_evaluator import build_answer_evaluator_agent
from agents.sub_agents.quiz_generator import build_quiz_generator_agent
from agents.sub_agents.review_planner import build_review_planner_agent
from agents.sub_agents.source_ingestion import build_source_ingestion_agent
from agents.tools.hitl_tools import (
    request_source_deletion_confirmation,
    request_wrong_notes_reset_confirmation,
)
from backend.config.settings import get_settings


def build_root_agent() -> LlmAgent:
    """Construct the LexiSprint multi-agent Coordinator with all specialized sub-agents."""
    routing = route_model(
        ModelTier.FAST,
        rationale="Low-latency root orchestration and intent delegation across sub-agents.",
    )
    return LlmAgent(
        name="lexisprint_coordinator",
        model=routing.model_name,
        description="Root coordinator orchestrating source ingestion, quiz generation, grading, and spaced repetition.",
        instruction=COORDINATOR_CONSTITUTION,
        sub_agents=[
            build_source_ingestion_agent(),
            build_quiz_generator_agent(),
            build_answer_evaluator_agent(),
            build_review_planner_agent(),
        ],
        tools=[
            request_source_deletion_confirmation,
            request_wrong_notes_reset_confirmation,
        ],
    )


def build_adk_app(root: LlmAgent | None = None) -> App:
    """Wrap the root agent in an ADK App with History Compaction and Policy/Observability Plugins."""
    settings = get_settings()
    agent = root or build_root_agent()
    return App(
        name="lexisprint_agent",
        root_agent=agent,
        plugins=[
            ObservabilityPlugin(),
            PolicyGuardrailPlugin(pass_threshold=settings.pass_score_threshold),
        ],
        events_compaction_config=EventsCompactionConfig(
            compaction_interval=6,
            overlap_size=2,
        ),
    )


def build_session_service(persistent: bool = True):
    """Create a persistent ADK DatabaseSessionService (with safe in-memory fallback for tests)."""
    settings = get_settings()
    if persistent and settings.adk_session_db_url:
        settings.ensure_data_dir()
        return DatabaseSessionService(db_url=settings.adk_session_db_url)
    return InMemorySessionService()


def build_runner(persistent_sessions: bool = True) -> Runner:
    """Construct a configured ADK Runner with App plugins, compaction, and persistent sessions."""
    return Runner(
        app=build_adk_app(),
        session_service=build_session_service(persistent=persistent_sessions),
    )


# Standard ADK / agents-cli module-level entrypoints
root_agent = build_root_agent()
adk_app = build_adk_app(root_agent)
