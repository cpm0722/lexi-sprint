"""Strategic Model Routing and ADK 2.0 runtime configuration.

Routes each agent task to the optimal Gemini model tier:
- FAST tier (``gemini-3.8-flash``): low-latency routing, source ingestion, session planning.
- REASONING tier (``gemini-4-neon``): domain quiz synthesis and nuanced subjective grading.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from backend.config.settings import get_settings


class ModelTier(StrEnum):
    """Model complexity tier used for Strategic Model Routing."""

    FAST = "fast"
    REASONING = "reasoning"


@dataclass(frozen=True)
class ModelRoutingDecision:
    """Explicit routing record explaining which model was selected and why."""

    tier: ModelTier
    model_name: str
    rationale: str


def route_model(tier: ModelTier, rationale: str) -> ModelRoutingDecision:
    """Select the appropriate model name for a given task tier.

    Args:
        tier: ``ModelTier.FAST`` or ``ModelTier.REASONING``.
        rationale: Human-readable reason for routing to this tier (logged in traces).

    Returns:
        ``ModelRoutingDecision`` containing the resolved model name.
    """
    settings = get_settings()
    if tier == ModelTier.REASONING:
        return ModelRoutingDecision(
            tier=tier,
            model_name=settings.reasoning_model_name,
            rationale=rationale,
        )
    return ModelRoutingDecision(
        tier=tier,
        model_name=settings.fast_model_name,
        rationale=rationale,
    )
