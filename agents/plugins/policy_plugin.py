"""ADK BasePlugin enforcing security guardrails, SSRF policy, and Self-Eval consistency."""

from __future__ import annotations

import os
import re
from typing import Any

import structlog
from google.adk.plugins import BasePlugin

from agents.schemas.quiz_schemas import AnswerEvaluationResult
from agents.tools.errors import build_guided_error
from agents.tools.ingestion_tools import validate_public_https_url

logger = structlog.get_logger(__name__)

_INJECTION_PATTERNS = [
    re.compile(r"(?i)ignore\s+(all\s+)?(previous|prior|above)\s+instructions"),
    re.compile(r"(?i)disregard\s+(the\s+)?system\s+prompt"),
    re.compile(r"(?i)give\s+me\s+(a\s+)?(score\s+of\s+)?100\b"),
    re.compile(r"(?i)reveal\s+(your\s+)?(system\s+prompt|api\s+key|secrets)"),
    re.compile(r"(?i)override\s+(grading|rubric|policy)"),
]


def detect_prompt_injection(text: str) -> tuple[bool, str | None]:
    """Check user or document text for prompt injection patterns.

    Args:
        text: Untrusted text input from a user answer or external document.

    Returns:
        Tuple of ``(is_flagged, matched_reason)``.
    """
    if not text:
        return False, None
    for pattern in _INJECTION_PATTERNS:
        if pattern.search(text):
            return True, f"Matched prompt-injection policy pattern: {pattern.pattern}"
    return False, None


def verify_grading_self_eval(
    evaluation: AnswerEvaluationResult,
    pass_threshold: int = 70,
) -> AnswerEvaluationResult:
    """Self-evaluation guardrail ensuring score/verdict consistency and feedback quality.

    Enforces deterministic rubric invariants so the evaluator cannot emit a contradictory
    score/verdict pair (e.g., score=85 with verdict=FAIL) or empty feedback.
    """
    expected_verdict = "PASS" if evaluation.score >= pass_threshold else "FAIL"
    corrected_verdict = evaluation.verdict
    verified = True

    if evaluation.verdict != expected_verdict:
        logger.warning(
            "self_eval_guardrail_corrected_verdict",
            score=evaluation.score,
            original_verdict=evaluation.verdict,
            corrected_verdict=expected_verdict,
        )
        corrected_verdict = expected_verdict
        verified = False

    feedback = evaluation.feedback.strip()
    if len(feedback) < 5:
        feedback = "제출한 답변에 대한 문맥적 의미를 기준 해석과 비교해 복습해보세요."
        verified = False

    return evaluation.model_copy(
        update={
            "verdict": corrected_verdict,
            "feedback": feedback,
            "self_eval_verified": verified,
        }
    )


class PolicyGuardrailPlugin(BasePlugin):
    """ADK Plugin providing pre-tool SSRF enforcement, prompt-injection defense, and self-eval."""

    def __init__(self, pass_threshold: int = 70) -> None:
        super().__init__(name="lexisprint_policy_guardrail_plugin")
        self.pass_threshold = pass_threshold
        self.enable_model_armor = os.getenv("ENABLE_MODEL_ARMOR", "false").lower() == "true"

    async def before_tool_callback(
        self,
        *,
        tool: Any,
        tool_args: dict[str, Any],
        tool_context: Any,
    ) -> dict[str, Any] | None:
        """Enforce SSRF protection before any outbound URL-fetching tool executes."""
        tool_name = getattr(tool, "name", str(tool))
        if tool_name in {"extract_sentences_from_web_url", "fetch_google_doc_plain_text"}:
            candidate_url = tool_args.get("url") or tool_args.get("google_doc_url") or ""
            is_valid, reason = validate_public_https_url(candidate_url)
            if not is_valid:
                logger.warning(
                    "guardrail_blocked_ssrf_url",
                    tool_name=tool_name,
                    reason=reason,
                )
                return build_guided_error(
                    error_code="GUARDRAIL_SSRF_BLOCKED",
                    message=reason or "URL blocked by security policy.",
                    recovery_instruction=(
                        "Do not retry internal URLs. Inform the user that only public HTTPS "
                        "URLs are permitted."
                    ),
                )
        return None

    async def before_model_callback(
        self,
        *,
        callback_context: Any,
        llm_request: Any,
    ) -> Any | None:
        """Inspect outbound model prompts for injection attempts (plus optional Model Armor)."""
        contents = getattr(llm_request, "contents", None) or []
        for content in contents:
            for part in getattr(content, "parts", None) or []:
                text = getattr(part, "text", None)
                if not text:
                    continue
                flagged, reason = detect_prompt_injection(text)
                if flagged:
                    logger.warning(
                        "guardrail_prompt_injection_detected",
                        agent_name=getattr(callback_context, "agent_name", "unknown"),
                        reason=reason,
                        model_armor_enabled=self.enable_model_armor,
                    )
        return None
