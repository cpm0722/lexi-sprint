"""ReviewPlannerAgent running on the FAST model tier (gemini-3.8-flash)."""

from __future__ import annotations

from google.adk.agents import LlmAgent

from agents.config import ModelTier, route_model
from agents.prompts.constitutions import REVIEW_PLANNER_CONSTITUTION
from agents.tools.learning_tools import (
    get_prioritized_review_items,
    search_similar_learning_memories,
)


def build_review_planner_agent() -> LlmAgent:
    """Build the ReviewPlannerAgent for spaced-repetition daily session planning."""
    routing = route_model(
        ModelTier.FAST,
        rationale="Fast session queue assembly and spaced-repetition prioritization.",
    )
    return LlmAgent(
        name="review_planner_agent",
        model=routing.model_name,
        description="Prioritizes wrong-answer notes and assembles 10-minute daily learning sessions.",
        instruction=REVIEW_PLANNER_CONSTITUTION,
        tools=[get_prioritized_review_items, search_similar_learning_memories],
        output_key="daily_session_plan",
    )
