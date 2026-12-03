"""Explicit Pydantic v2 input/output JSON schemas for LexiSprint tools and agents."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class ToolErrorResponse(BaseModel):
    """Structured error response that guides the LLM on how to recover gracefully."""

    model_config = ConfigDict(extra="forbid")

    status: Literal["error"] = "error"
    error_code: str = Field(..., description="Machine-readable error category code.")
    message: str = Field(..., description="Concise human-readable description of the failure.")
    recovery_instruction: str = Field(
        ...,
        description="Actionable recovery guidance for the agent to follow or relay to the user.",
    )


class ExtractedSentenceChunk(BaseModel):
    """A single candidate sentence with 1-2 surrounding context sentences."""

    model_config = ConfigDict(extra="forbid")

    sentence_index: int = Field(..., ge=0)
    target_sentence: str = Field(..., min_length=10)
    context_paragraph: str = Field(..., min_length=10)
    word_count: int = Field(..., ge=1)
    reading_seconds: int = Field(..., ge=6, le=45)


class SourceExtractionResult(BaseModel):
    """Structured output returned by all source ingestion tools."""

    model_config = ConfigDict(extra="forbid")

    status: Literal["success"] = "success"
    source_type: Literal["url", "pdf", "markdown", "gdocs"]
    title: str
    origin_ref: str
    text_hash: str
    total_sentences: int = Field(..., ge=0)
    chunks: list[ExtractedSentenceChunk] = Field(default_factory=list)


class GeneratedQuizCandidate(BaseModel):
    """Structured output schema for QuizGeneratorAgent."""

    model_config = ConfigDict(extra="forbid")

    quiz_type: Literal["vocab", "reading"]
    target_text: str = Field(
        ...,
        description="Target word/expression for vocab, or target sentence for reading.",
    )
    context_paragraph: str = Field(
        ...,
        description="Sentence (vocab) or 3-5 sentence paragraph (reading) containing target_text.",
    )
    highlight_span: str = Field(
        ...,
        description="Exact substring inside context_paragraph to visually highlight.",
    )
    reference_meaning: str = Field(
        ...,
        description="Reference explanation in Korean and English for grading.",
    )
    domain_tag: str = Field(default="software-engineering")


class GeneratedQuizBatch(BaseModel):
    """Batch of generated vocabulary and reading quiz candidates."""

    model_config = ConfigDict(extra="forbid")

    items: list[GeneratedQuizCandidate] = Field(default_factory=list)


class AnswerEvaluationResult(BaseModel):
    """Strict output schema for AnswerEvaluatorAgent subjective grading."""

    model_config = ConfigDict(extra="forbid")

    score: int = Field(..., ge=0, le=100, description="Numeric score from 0 to 100.")
    verdict: Literal["PASS", "FAIL"] = Field(
        ...,
        description="PASS if score >= 70, otherwise FAIL.",
    )
    feedback: str = Field(
        ...,
        min_length=5,
        description="Constructive explanation covering accuracy, nuance, and reference meaning.",
    )
    matched_concepts: list[str] = Field(default_factory=list)
    missing_concepts: list[str] = Field(default_factory=list)
    self_eval_verified: bool = Field(
        default=True,
        description="Whether the grading output passed policy/self-eval consistency checks.",
    )
    grading_mode: Literal["llm", "fallback"] = Field(
        default="llm",
        description="Indicates whether grading was performed by the LLM or deterministic fallback.",
    )


class WrongNoteRecordResult(BaseModel):
    """Structured output for wrong-answer notebook mutations."""

    model_config = ConfigDict(extra="forbid")

    status: Literal["success"] = "success"
    note_id: str
    quiz_item_id: str
    note_status: Literal["active", "graduated"]
    fail_count: int = Field(..., ge=0)
    pass_streak: int = Field(..., ge=0)
    next_review_at: str


class HITLConfirmationRequest(BaseModel):
    """Structured response indicating a high-stakes action is paused for human confirmation."""

    model_config = ConfigDict(extra="forbid")

    status: Literal["confirmation_required"] = "confirmation_required"
    confirmation_id: str
    action_type: str
    description: str
    instruction: str = Field(
        default=(
            "Execution paused pending explicit human confirmation. "
            "Prompt the user to approve or reject this action before proceeding."
        )
    )
