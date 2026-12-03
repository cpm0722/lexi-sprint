"""AnswerEvaluatorAgent running on the REASONING model tier (gemini-4-neon)."""

from __future__ import annotations

from google.adk.agents import LlmAgent

from agents.config import ModelTier, route_model
from agents.prompts.constitutions import ANSWER_EVALUATOR_CONSTITUTION
from agents.schemas.quiz_schemas import AnswerEvaluationResult
from agents.tools.learning_tools import record_quiz_attempt_in_wrong_notes


def build_answer_evaluator_agent() -> LlmAgent:
    """Build the AnswerEvaluatorAgent with strict grading rubric and Pydantic output schema."""
    routing = route_model(
        ModelTier.REASONING,
        rationale="Nuanced bilingual (Korean/English) subjective grading and rubric feedback.",
    )
    return LlmAgent(
        name="answer_evaluator_agent",
        model=routing.model_name,
        description="Grades subjective vocabulary and reading comprehension answers with PASS/FAIL verdicts.",
        instruction=ANSWER_EVALUATOR_CONSTITUTION,
        tools=[record_quiz_attempt_in_wrong_notes],
        output_schema=AnswerEvaluationResult,
        output_key="evaluation_result",
    )
