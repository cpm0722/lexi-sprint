"""Guided error handling helpers for ADK tools."""

from __future__ import annotations

from agents.schemas.quiz_schemas import ToolErrorResponse


def build_guided_error(
    error_code: str,
    message: str,
    recovery_instruction: str,
) -> dict:
    """Return a validated JSON-serializable guided error payload for the LLM.

    Args:
        error_code: Machine-readable code (e.g., ``SSRF_BLOCKED``, ``GDOCS_PRIVATE``).
        message: Concise explanation of what failed.
        recovery_instruction: Clear next-step instruction so the LLM can recover
            or guide the user without crashing the turn.

    Returns:
        Dictionary matching ``ToolErrorResponse``.
    """
    return ToolErrorResponse(
        error_code=error_code,
        message=message,
        recovery_instruction=recovery_instruction,
    ).model_dump()
