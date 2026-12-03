"""QuizGeneratorAgent running on the REASONING model tier (gemini-4-neon)."""

from __future__ import annotations

from google.adk.agents import LlmAgent

from agents.config import ModelTier, route_model
from agents.prompts.constitutions import QUIZ_GENERATOR_CONSTITUTION
from agents.schemas.quiz_schemas import GeneratedQuizBatch


def build_quiz_generator_agent() -> LlmAgent:
    """Build the QuizGeneratorAgent with strict Pydantic output schema."""
    routing = route_model(
        ModelTier.REASONING,
        rationale="Domain-specific vocabulary selection and bilingual reference meaning synthesis.",
    )
    return LlmAgent(
        name="quiz_generator_agent",
        model=routing.model_name,
        description="Synthesizes domain vocabulary and reading comprehension quiz items from extracted sentences.",
        instruction=QUIZ_GENERATOR_CONSTITUTION,
        output_schema=GeneratedQuizBatch,
        output_key="generated_quiz_batch",
    )
