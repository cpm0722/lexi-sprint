"""ADK tools for spaced-repetition wrong-answer notebook and semantic memory retrieval."""

from __future__ import annotations

from datetime import timedelta

from sqlalchemy import select

from agents.schemas.quiz_schemas import WrongNoteRecordResult
from agents.tools.errors import build_guided_error
from backend.db.database import get_session_factory
from backend.db.models import QuizItem, WrongAnswerNote, utc_now
from backend.db.semantic_memory import SemanticMemoryStore

_semantic_store = SemanticMemoryStore()


async def record_quiz_attempt_in_wrong_notes(
    quiz_item_id: str,
    verdict: str,
    user_answer: str,
    feedback: str,
    user_id: str = "default-learner",
) -> dict:
    """Update the spaced-repetition wrong-answer notebook based on a graded attempt.

    Rules:
    - ``FAIL``: Creates or reactivates a wrong-answer note with ``pass_streak=0`` and
      immediate review priority (``next_review_at = now``).
    - ``PASS`` on an active wrong-answer note: Increments ``pass_streak``; schedules a
      1-day review on streak 1 and graduates the note on streak >= 2.

    Args:
        quiz_item_id: UUID of the graded ``QuizItem``.
        verdict: Grading verdict, must be ``PASS`` or ``FAIL``.
        user_answer: Learner's subjective answer text (PII-scrubbed).
        feedback: Evaluator's grading feedback.
        user_id: Learner identifier (defaults to ``default-learner``).

    Returns:
        Dictionary matching ``WrongNoteRecordResult`` or ``ToolErrorResponse``.
    """
    normalized_verdict = verdict.upper().strip()
    if normalized_verdict not in {"PASS", "FAIL"}:
        return build_guided_error(
            error_code="INVALID_VERDICT",
            message=f"Unsupported verdict '{verdict}'. Expected PASS or FAIL.",
            recovery_instruction="Re-evaluate the answer and pass either 'PASS' or 'FAIL'.",
        )

    factory = get_session_factory()
    async with factory() as session:
        item = await session.get(QuizItem, quiz_item_id)
        if item is None:
            return build_guided_error(
                error_code="QUIZ_ITEM_NOT_FOUND",
                message=f"Quiz item '{quiz_item_id}' does not exist.",
                recovery_instruction="Verify the quiz_item_id from the active session before recording.",
            )

        stmt = select(WrongAnswerNote).where(
            WrongAnswerNote.user_id == user_id,
            WrongAnswerNote.quiz_item_id == quiz_item_id,
        )
        note = (await session.execute(stmt)).scalar_one_or_none()
        now = utc_now()

        if normalized_verdict == "FAIL":
            if note is None:
                note = WrongAnswerNote(
                    user_id=user_id,
                    quiz_item_id=quiz_item_id,
                    fail_count=1,
                    pass_streak=0,
                    status="active",
                    next_review_at=now,
                    last_user_answer=user_answer,
                    last_feedback=feedback,
                )
                session.add(note)
            else:
                note.fail_count += 1
                note.pass_streak = 0
                note.status = "active"
                note.next_review_at = now
                note.last_user_answer = user_answer
                note.last_feedback = feedback
        else:
            if note is None:
                return {
                    "status": "success",
                    "note_id": "none",
                    "quiz_item_id": quiz_item_id,
                    "note_status": "graduated",
                    "fail_count": 0,
                    "pass_streak": 1,
                    "next_review_at": now.isoformat(),
                }
            note.pass_streak += 1
            note.last_user_answer = user_answer
            note.last_feedback = feedback
            if note.pass_streak >= 2:
                note.status = "graduated"
                note.next_review_at = now + timedelta(days=14)
            else:
                note.status = "active"
                note.next_review_at = now + timedelta(days=1)

        await session.commit()
        await session.refresh(note)

        return WrongNoteRecordResult(
            note_id=note.id,
            quiz_item_id=note.quiz_item_id,
            note_status=note.status,  # type: ignore[arg-type]
            fail_count=note.fail_count,
            pass_streak=note.pass_streak,
            next_review_at=note.next_review_at.isoformat(),
        ).model_dump()


async def get_prioritized_review_items(
    user_id: str = "default-learner",
    limit: int = 10,
) -> dict:
    """Fetch active wrong-answer notebook items ordered by review urgency.

    Items whose ``next_review_at`` is due and that have higher ``fail_count`` are
    prioritized first for the learner's daily 10-minute session.

    Args:
        user_id: Learner identifier.
        limit: Maximum number of review items to return (1 to 30).

    Returns:
        Dictionary containing ``status`` and ``items`` list with quiz metadata.
    """
    bounded_limit = max(1, min(30, limit))
    factory = get_session_factory()
    async with factory() as session:
        stmt = (
            select(WrongAnswerNote, QuizItem)
            .join(QuizItem, WrongAnswerNote.quiz_item_id == QuizItem.id)
            .where(
                WrongAnswerNote.user_id == user_id,
                WrongAnswerNote.status == "active",
            )
            .order_by(WrongAnswerNote.next_review_at.asc(), WrongAnswerNote.fail_count.desc())
            .limit(bounded_limit)
        )
        rows = (await session.execute(stmt)).all()
        items = [
            {
                "note_id": note.id,
                "quiz_item_id": item.id,
                "quiz_type": item.quiz_type,
                "target_text": item.target_text,
                "domain_tag": item.domain_tag,
                "fail_count": note.fail_count,
                "pass_streak": note.pass_streak,
                "next_review_at": note.next_review_at.isoformat(),
            }
            for note, item in rows
        ]
        return {"status": "success", "count": len(items), "items": items}


async def search_similar_learning_memories(
    query_text: str,
    user_id: str = "default-learner",
    top_k: int = 5,
) -> dict:
    """Search persistent vector-indexed learning memories for semantically related terms.

    Enables agents to connect new quiz items or mistakes with previously encountered
    domain vocabulary and mistake patterns across sessions.

    Args:
        query_text: English word, sentence, or domain concept to query.
        user_id: Learner identifier.
        top_k: Number of most similar memory records to return (1 to 10).

    Returns:
        Dictionary containing ``status`` and ranked ``matches`` with cosine similarity scores.
    """
    if not query_text or not query_text.strip():
        return build_guided_error(
            error_code="EMPTY_MEMORY_QUERY",
            message="Memory search query cannot be empty.",
            recovery_instruction="Provide a non-empty English term or sentence to search.",
        )

    bounded_k = max(1, min(10, top_k))
    factory = get_session_factory()
    async with factory() as session:
        matches = await _semantic_store.search_similar(
            session,
            user_id=user_id,
            query_text=query_text,
            top_k=bounded_k,
        )
        return {"status": "success", "query": query_text, "matches": matches}
