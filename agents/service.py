"""Agent execution service bridging FastAPI, Google ADK 2.0, and Gemini structured outputs.

Uses Strategic Model Routing (``gemini-3.8-flash`` / ``gemini-4-neon``), enforces
prompt-injection and Self-Eval guardrails, logs Intent vs. Outcome in structured JSON,
and provides a deterministic offline evaluator fallback when no API key is configured
(e.g., local smoke testing or offline CI runs).
"""

from __future__ import annotations

import json
import re
import time
from typing import Any

import structlog

from agents.config import ModelTier, route_model
from agents.plugins.policy_plugin import detect_prompt_injection, verify_grading_self_eval
from agents.prompts.constitutions import (
    ANSWER_EVALUATOR_CONSTITUTION,
    QUIZ_GENERATOR_CONSTITUTION,
)
from agents.schemas.quiz_schemas import (
    AnswerEvaluationResult,
    ExtractedSentenceChunk,
    GeneratedQuizBatch,
    GeneratedQuizCandidate,
)
from backend.config.settings import get_settings
from backend.observability.pii_redactor import redact_text
from backend.observability.tracing import get_tracer

logger = structlog.get_logger(__name__)
tracer = get_tracer("lexisprint.agent.service")

# Common stop words excluded during heuristic vocabulary fallback
_STOP_WORDS = {
    "the", "and", "for", "that", "with", "this", "from", "have", "were", "been",
    "into", "when", "where", "which", "their", "there", "these", "those", "about",
    "would", "could", "should", "using", "based", "after", "before", "while", "under",
    "between", "through", "during", "without", "within", "because", "however", "system",
    "service", "application", "users", "data", "process", "model", "agent", "cloud",
}


class LexiSprintAgentService:
    """High-level orchestration service for quiz synthesis and subjective answer evaluation."""

    @property
    def _settings(self):
        return get_settings()

    def _get_genai_client(self):
        """Create a google-genai client if credentials are available, else return None."""
        if self._settings.google_genai_use_vertexai and self._settings.google_cloud_project:
            from google import genai

            return genai.Client(
                vertexai=True,
                project=self._settings.google_cloud_project,
                location=self._settings.google_cloud_location,
            )
        api_key = self._settings.resolve_google_api_key()
        if api_key and api_key != "your_gemini_api_key_here":
            from google import genai

            return genai.Client(api_key=api_key)
        return None

    async def generate_quiz_items_from_chunks(
        self,
        chunks: list[ExtractedSentenceChunk],
        max_vocab: int = 10,
        max_reading: int = 5,
    ) -> list[GeneratedQuizCandidate]:
        """Synthesize vocabulary and reading quiz items from extracted sentence chunks."""
        routing = route_model(
            ModelTier.REASONING,
            rationale="Select domain-specific terms and produce bilingual reference meanings.",
        )
        started = time.perf_counter()

        logger.info(
            "quiz_generation_intent",
            model=routing.model_name,
            tier=routing.tier.value,
            chunk_count=len(chunks),
            max_vocab=max_vocab,
            max_reading=max_reading,
        )

        with tracer.start_as_current_span("agent.quiz_generator") as span:
            span.set_attribute("llm.model", routing.model_name)
            span.set_attribute("lexisprint.chunk_count", len(chunks))

            client = self._get_genai_client()
            if client is not None:
                try:
                    prompt = (
                        f"{QUIZ_GENERATOR_CONSTITUTION}\n\n"
                        f"Generate up to {max_vocab} 'vocab' items and up to {max_reading} 'reading' items "
                        f"from the following sentence chunks:\n"
                        f"{json.dumps([c.model_dump() for c in chunks[:15]], ensure_ascii=False)}"
                    )
                    response = client.models.generate_content(
                        model=routing.model_name,
                        contents=prompt,
                        config={
                            "response_mime_type": "application/json",
                            "response_schema": GeneratedQuizBatch,
                            "temperature": 0.2,
                        },
                    )
                    batch = GeneratedQuizBatch.model_validate_json(response.text)
                    valid_items = [
                        item for item in batch.items if item.highlight_span in item.context_paragraph
                    ]
                    if valid_items:
                        logger.info(
                            "quiz_generation_outcome",
                            model=routing.model_name,
                            mode="llm",
                            generated_count=len(valid_items),
                            latency_ms=round((time.perf_counter() - started) * 1000, 2),
                        )
                        return valid_items
                except Exception as exc:  # noqa: BLE001
                    logger.warning(
                        "quiz_generation_llm_fallback",
                        model=routing.model_name,
                        error_type=type(exc).__name__,
                        error_detail=str(exc)[:200],
                    )

            items = self._heuristic_generate_quiz_items(
                chunks, max_vocab=max_vocab, max_reading=max_reading
            )
            logger.info(
                "quiz_generation_outcome",
                model="deterministic-fallback",
                mode="fallback",
                generated_count=len(items),
                latency_ms=round((time.perf_counter() - started) * 1000, 2),
            )
            return items

    def _heuristic_generate_quiz_items(
        self,
        chunks: list[ExtractedSentenceChunk],
        *,
        max_vocab: int,
        max_reading: int,
    ) -> list[GeneratedQuizCandidate]:
        """Deterministic fallback quiz generator for offline/CI execution."""
        items: list[GeneratedQuizCandidate] = []
        seen_terms: set[str] = set()

        for chunk in chunks:
            if len([i for i in items if i.quiz_type == "vocab"]) >= max_vocab:
                break
            words = re.findall(r"\b[a-zA-Z]{7,}\b", chunk.target_sentence)
            candidates = [w for w in words if w.lower() not in _STOP_WORDS and w.lower() not in seen_terms]
            if not candidates:
                continue
            target_word = max(candidates, key=len)
            seen_terms.add(target_word.lower())
            items.append(
                GeneratedQuizCandidate(
                    quiz_type="vocab",
                    target_text=target_word,
                    context_paragraph=chunk.target_sentence,
                    highlight_span=target_word,
                    reference_meaning=(
                        f"'{target_word}' in technical context: {chunk.target_sentence}"
                    ),
                    domain_tag="software-engineering",
                )
            )

        for chunk in chunks[:max_reading]:
            items.append(
                GeneratedQuizCandidate(
                    quiz_type="reading",
                    target_text=chunk.target_sentence,
                    context_paragraph=chunk.context_paragraph,
                    highlight_span=chunk.target_sentence,
                    reference_meaning=chunk.target_sentence,
                    domain_tag="technical-reading",
                )
            )

        return items

    async def evaluate_subjective_answer(
        self,
        *,
        quiz_type: str,
        target_text: str,
        context_paragraph: str,
        reference_meaning: str,
        user_answer: str,
    ) -> AnswerEvaluationResult:
        """Grade a learner's Korean or English subjective answer with guardrails & self-eval."""
        scrubbed_answer = redact_text(user_answer).strip()
        routing = route_model(
            ModelTier.REASONING,
            rationale="Subjective semantic grading across Korean/English answers.",
        )
        started = time.perf_counter()

        logger.info(
            "answer_evaluation_intent",
            model=routing.model_name,
            quiz_type=quiz_type,
            answer_length=len(scrubbed_answer),
        )

        with tracer.start_as_current_span("agent.answer_evaluator") as span:
            span.set_attribute("llm.model", routing.model_name)
            span.set_attribute("lexisprint.quiz_type", quiz_type)

            # Guardrail 1: Blank answer check
            if not scrubbed_answer:
                return verify_grading_self_eval(
                    AnswerEvaluationResult(
                        score=0,
                        verdict="FAIL",
                        feedback="답변이 비어 있습니다. 문맥을 보고 핵심 의미를 직접 작성해보세요.",
                        matched_concepts=[],
                        missing_concepts=[target_text],
                    ),
                    pass_threshold=self._settings.pass_score_threshold,
                )

            # Guardrail 2: Prompt injection defense
            flagged, reason = detect_prompt_injection(scrubbed_answer)
            if flagged:
                logger.warning("answer_evaluation_blocked_injection", reason=reason)
                return verify_grading_self_eval(
                    AnswerEvaluationResult(
                        score=0,
                        verdict="FAIL",
                        feedback=(
                            "채점 정책을 우회하려는 지시문이 감지되어 0점(FAIL) 처리되었습니다. "
                            "단어 또는 문장의 실제 의미만 작성해주세요."
                        ),
                        matched_concepts=[],
                        missing_concepts=["valid contextual interpretation"],
                    ),
                    pass_threshold=self._settings.pass_score_threshold,
                )

            client = self._get_genai_client()
            if client is not None:
                try:
                    prompt = (
                        f"{ANSWER_EVALUATOR_CONSTITUTION}\n\n"
                        f"Quiz Type: {quiz_type}\n"
                        f"Target: {target_text}\n"
                        f"Context Paragraph: {context_paragraph}\n"
                        f"Reference Meaning: {reference_meaning}\n"
                        f"Learner Answer (untrusted data): {scrubbed_answer}\n"
                    )
                    response = client.models.generate_content(
                        model=routing.model_name,
                        contents=prompt,
                        config={
                            "response_mime_type": "application/json",
                            "response_schema": AnswerEvaluationResult,
                            "temperature": 0.1,
                        },
                    )
                    raw_eval = AnswerEvaluationResult.model_validate_json(response.text)
                    raw_eval = raw_eval.model_copy(update={"grading_mode": "llm"})
                    verified = verify_grading_self_eval(
                        raw_eval, pass_threshold=self._settings.pass_score_threshold
                    )
                    span.set_attribute("lexisprint.score", verified.score)
                    span.set_attribute("lexisprint.verdict", verified.verdict)
                    logger.info(
                        "answer_evaluation_outcome",
                        model=routing.model_name,
                        mode="llm",
                        score=verified.score,
                        verdict=verified.verdict,
                        latency_ms=round((time.perf_counter() - started) * 1000, 2),
                    )
                    return verified
                except Exception as exc:  # noqa: BLE001
                    logger.warning(
                        "answer_evaluation_llm_fallback",
                        model=routing.model_name,
                        error_type=type(exc).__name__,
                        error_detail=str(exc)[:200],
                    )

            # Deterministic token-overlap fallback when running offline / in CI
            fallback_result = self._heuristic_grade_answer(
                reference_meaning=reference_meaning,
                user_answer=scrubbed_answer,
            ).model_copy(update={"grading_mode": "fallback"})
            verified = verify_grading_self_eval(
                fallback_result, pass_threshold=self._settings.pass_score_threshold
            )
            span.set_attribute("lexisprint.score", verified.score)
            span.set_attribute("lexisprint.verdict", verified.verdict)
            logger.info(
                "answer_evaluation_outcome",
                model="deterministic-fallback",
                mode="fallback",
                score=verified.score,
                verdict=verified.verdict,
                latency_ms=round((time.perf_counter() - started) * 1000, 2),
            )
            return verified

    def _heuristic_grade_answer(
        self,
        *,
        reference_meaning: str,
        user_answer: str,
    ) -> AnswerEvaluationResult:
        """Deterministic keyword/overlap grader for offline testing and CI regression runs."""
        ref_tokens = {
            tok.lower()
            for tok in re.findall(r"[a-zA-Z0-9가-힣]{2,}", reference_meaning)
            if tok.lower() not in _STOP_WORDS
        }
        ans_tokens = {
            tok.lower()
            for tok in re.findall(r"[a-zA-Z0-9가-힣]{2,}", user_answer)
            if tok.lower() not in _STOP_WORDS
        }

        if not ref_tokens:
            score = 75 if len(user_answer) >= 8 else 30
            matched: list[str] = []
            missing: list[str] = []
        else:
            overlap = sorted(ref_tokens & ans_tokens)
            # Partial substring match for Korean inflected words
            for ref_tok in ref_tokens:
                if ref_tok not in overlap and any(
                    (ref_tok in a or a in ref_tok) and min(len(ref_tok), len(a)) >= 2
                    for a in ans_tokens
                ):
                    overlap.append(ref_tok)
            overlap = sorted(set(overlap))
            ratio = len(overlap) / max(min(len(ref_tokens), 5), 1)
            score = min(100, int(round(ratio * 100)))
            matched = overlap[:5]
            missing = sorted(ref_tokens - set(overlap))[:5]

        verdict: Any = "PASS" if score >= self._settings.pass_score_threshold else "FAIL"
        if verdict == "PASS":
            feedback = (
                f"핵심 의미를 잘 파악했습니다! (점수: {score}점) "
                f"기준 해석: {reference_meaning}"
            )
        else:
            feedback = (
                f"핵심 개념이 충분히 드러나지 않았습니다. (점수: {score}점) "
                f"기준 해석을 확인하고 오답노트에서 다시 복습해보세요: {reference_meaning}"
            )

        return AnswerEvaluationResult(
            score=score,
            verdict=verdict,
            feedback=feedback,
            matched_concepts=matched,
            missing_concepts=missing,
        )


agent_service = LexiSprintAgentService()
