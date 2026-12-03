"""Asynchronous background memory consolidation so UI requests never block."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import structlog
from sqlalchemy import select

from backend.db.database import get_session_factory
from backend.db.models import LearnerMemory, QuizItem
from backend.db.semantic_memory import SemanticMemoryStore
from backend.observability.pii_redactor import redact_text

logger = structlog.get_logger(__name__)


class AsyncMemoryConsolidator:
    """Schedules non-blocking background memory updates after quiz attempts."""

    def __init__(self) -> None:
        self._semantic_store = SemanticMemoryStore()
        self._background_tasks: set[asyncio.Task[Any]] = set()

    def schedule_attempt_consolidation(
        self,
        *,
        user_id: str,
        quiz_item_id: str,
        verdict: str,
        score: int,
        user_answer: str,
        feedback: str,
    ) -> asyncio.Task[Any]:
        """Fire-and-track an async background task to consolidate learner memory."""
        task = asyncio.create_task(
            self._consolidate_attempt(
                user_id=user_id,
                quiz_item_id=quiz_item_id,
                verdict=verdict,
                score=score,
                user_answer=user_answer,
                feedback=feedback,
            ),
            name=f"memory-consolidate-{quiz_item_id[:8]}",
        )
        self._background_tasks.add(task)
        task.add_done_callback(self._background_tasks.discard)
        return task

    async def flush(self) -> None:
        """Await all in-flight background memory tasks (useful for graceful shutdown & tests)."""
        if self._background_tasks:
            await asyncio.gather(*list(self._background_tasks), return_exceptions=True)

    async def _consolidate_attempt(
        self,
        *,
        user_id: str,
        quiz_item_id: str,
        verdict: str,
        score: int,
        user_answer: str,
        feedback: str,
    ) -> None:
        """Update persistent learner mastery profile and vector semantic memory."""
        try:
            scrubbed_answer = redact_text(user_answer)
            scrubbed_feedback = redact_text(feedback)

            factory = get_session_factory()
            async with factory() as session:
                item = await session.get(QuizItem, quiz_item_id)
                if item is None:
                    return

                stmt = select(LearnerMemory).where(LearnerMemory.user_id == user_id)
                memory = (await session.execute(stmt)).scalar_one_or_none()
                if memory is None:
                    memory = LearnerMemory(user_id=user_id)
                    session.add(memory)

                weak_domains: dict[str, int] = json.loads(memory.weak_domains_json or "{}")
                memory.total_attempts += 1
                if verdict == "PASS":
                    memory.total_passes += 1
                else:
                    weak_domains[item.domain_tag] = weak_domains.get(item.domain_tag, 0) + 1
                    pattern_line = (
                        f"[{item.domain_tag}] {item.target_text[:60]} -> score={score}"
                    )
                    existing_lines = [
                        line for line in (memory.common_error_patterns or "").splitlines() if line
                    ]
                    existing_lines.append(pattern_line)
                    # Keep bounded sliding window of recent mistake patterns
                    memory.common_error_patterns = "\n".join(existing_lines[-20:])

                memory.weak_domains_json = json.dumps(weak_domains)
                await session.commit()

                # Upsert PII-scrubbed vector entry into persistent semantic memory
                memory_text = (
                    f"{item.quiz_type} | {item.domain_tag} | {item.target_text} | "
                    f"{item.reference_meaning} | {scrubbed_answer} | {scrubbed_feedback}"
                )
                await self._semantic_store.upsert_memory(
                    session,
                    user_id=user_id,
                    entry_type="mistake_pattern" if verdict == "FAIL" else "quiz_item",
                    reference_id=item.id,
                    content_text=memory_text,
                    domain_tag=item.domain_tag,
                )

            logger.info(
                "async_memory_consolidated",
                user_id=user_id,
                quiz_item_id=quiz_item_id,
                verdict=verdict,
                score=score,
            )
        except Exception as exc:  # noqa: BLE001
            logger.error(
                "async_memory_consolidation_failed",
                quiz_item_id=quiz_item_id,
                error_type=type(exc).__name__,
            )


memory_consolidator = AsyncMemoryConsolidator()
