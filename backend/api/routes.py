"""FastAPI REST API endpoints for source ingestion, 10-minute quiz sessions, wrong notes, and HITL."""

from __future__ import annotations

import json
import tempfile
from pathlib import Path
from typing import Literal

import structlog
from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from agents.plugins.async_memory import memory_consolidator
from agents.schemas.quiz_schemas import ExtractedSentenceChunk
from agents.service import agent_service
from agents.tools.hitl_tools import (
    request_source_deletion_confirmation,
    request_wrong_notes_reset_confirmation,
    resolve_pending_confirmation,
)
from agents.tools.ingestion_tools import (
    compute_reading_seconds,
    extract_sentences_from_pdf_file,
    extract_sentences_from_web_url,
    fetch_google_doc_plain_text,
    parse_markdown_document,
)
from agents.tools.learning_tools import (
    record_quiz_attempt_in_wrong_notes,
    search_similar_learning_memories,
)
from backend.config.settings import get_settings
from backend.db.database import get_db_session
from backend.db.models import (
    LearnerMemory,
    PendingConfirmation,
    QuizAttempt,
    QuizItem,
    QuizSession,
    Source,
    WrongAnswerNote,
    utc_now,
)
from backend.db.semantic_memory import SemanticMemoryStore
from backend.observability.pii_redactor import redact_text

logger = structlog.get_logger(__name__)
router = APIRouter(prefix="/api", tags=["lexisprint"])
_semantic_store = SemanticMemoryStore()


# ---------------------------------------------------------------------------
# Request / Response Schemas
# ---------------------------------------------------------------------------


class IngestSourceRequest(BaseModel):
    """JSON payload for ingesting Web URL, Google Docs link, or Markdown text."""

    source_type: Literal["url", "gdocs", "markdown"]
    content_or_url: str = Field(..., min_length=3)
    title: str | None = None
    max_vocab: int = Field(default=8, ge=1, le=20)
    max_reading: int = Field(default=4, ge=1, le=10)


class CreateSessionRequest(BaseModel):
    """Configuration for starting a daily 10-minute quiz session."""

    vocab_count: int = Field(default=7, ge=0, le=20)
    reading_count: int = Field(default=3, ge=0, le=10)
    reading_wpm: int = Field(default=180, ge=80, le=350)


class SubmitAnswerRequest(BaseModel):
    """Subjective answer submission for a quiz item."""

    quiz_item_id: str
    user_answer: str
    elapsed_seconds: int = Field(default=0, ge=0)


class ResolveHITLRequest(BaseModel):
    """Human decision payload for a pending HITL confirmation."""

    approved: bool


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


async def _persist_extracted_source(
    session: AsyncSession,
    extraction: dict,
    *,
    max_vocab: int,
    max_reading: int,
) -> dict:
    """Save extracted source, generate quiz items via Reasoning agent, and index semantic memory."""
    if extraction.get("status") == "error":
        raise HTTPException(status_code=400, detail=extraction)

    settings = get_settings()
    chunks = [ExtractedSentenceChunk.model_validate(c) for c in extraction["chunks"]]

    source = Source(
        user_id=settings.default_user_id,
        title=extraction["title"],
        source_type=extraction["source_type"],
        origin_ref=extraction["origin_ref"],
        raw_text_hash=extraction["text_hash"],
        sentence_count=extraction["total_sentences"],
    )
    session.add(source)
    await session.flush()

    candidates = await agent_service.generate_quiz_items_from_chunks(
        chunks, max_vocab=max_vocab, max_reading=max_reading
    )

    created_items: list[QuizItem] = []
    for cand in candidates:
        word_count = len(cand.target_text.split())
        reading_secs = compute_reading_seconds(word_count, wpm=settings.default_reading_wpm)
        item = QuizItem(
            source_id=source.id,
            quiz_type=cand.quiz_type,
            target_text=cand.target_text,
            context_paragraph=cand.context_paragraph,
            highlight_span=cand.highlight_span,
            word_count=word_count,
            reading_seconds=reading_secs,
            reference_meaning=cand.reference_meaning,
            domain_tag=cand.domain_tag,
        )
        session.add(item)
        created_items.append(item)

    await session.commit()
    for item in created_items:
        await session.refresh(item)
        await _semantic_store.upsert_memory(
            session,
            user_id=settings.default_user_id,
            entry_type="quiz_item",
            reference_id=item.id,
            content_text=f"{item.target_text} | {item.context_paragraph} | {item.reference_meaning}",
            domain_tag=item.domain_tag,
        )

    return {
        "status": "success",
        "source": {
            "id": source.id,
            "title": source.title,
            "source_type": source.source_type,
            "origin_ref": source.origin_ref,
            "sentence_count": source.sentence_count,
            "created_at": source.created_at.isoformat(),
        },
        "generated_quiz_count": len(created_items),
        "vocab_count": sum(1 for i in created_items if i.quiz_type == "vocab"),
        "reading_count": sum(1 for i in created_items if i.quiz_type == "reading"),
    }


def _serialize_quiz_item(item: QuizItem, reading_wpm: int = 180, is_review: bool = False) -> dict:
    return {
        "id": item.id,
        "source_id": item.source_id,
        "quiz_type": item.quiz_type,
        "target_text": item.target_text,
        "context_paragraph": item.context_paragraph,
        "highlight_span": item.highlight_span,
        "word_count": item.word_count,
        "reading_seconds": compute_reading_seconds(item.word_count, wpm=reading_wpm),
        "domain_tag": item.domain_tag,
        "is_wrong_note_review": is_review,
    }


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------


@router.get("/health")
async def health_check() -> dict:
    """Cloud Run readiness & liveness endpoint."""
    settings = get_settings()
    return {
        "status": "ok",
        "service": settings.otel_service_name,
        "models": {
            "fast": settings.fast_model_name,
            "reasoning": settings.reasoning_model_name,
        },
    }


@router.get("/dashboard")
async def get_dashboard(session: AsyncSession = Depends(get_db_session)) -> dict:
    """Return learner progress overview, wrong-note counts, and model routing metadata."""
    settings = get_settings()
    uid = settings.default_user_id

    sources_count = (
        await session.execute(select(func.count(Source.id)).where(Source.user_id == uid))
    ).scalar_one()
    quiz_count = (await session.execute(select(func.count(QuizItem.id)))).scalar_one()
    active_wrong_count = (
        await session.execute(
            select(func.count(WrongAnswerNote.id)).where(
                WrongAnswerNote.user_id == uid, WrongAnswerNote.status == "active"
            )
        )
    ).scalar_one()
    graduated_wrong_count = (
        await session.execute(
            select(func.count(WrongAnswerNote.id)).where(
                WrongAnswerNote.user_id == uid, WrongAnswerNote.status == "graduated"
            )
        )
    ).scalar_one()

    mem_row = (
        await session.execute(select(LearnerMemory).where(LearnerMemory.user_id == uid))
    ).scalar_one_or_none()

    weak_domains = json.loads(mem_row.weak_domains_json) if mem_row else {}
    total_attempts = mem_row.total_attempts if mem_row else 0
    total_passes = mem_row.total_passes if mem_row else 0
    pass_rate = round((total_passes / total_attempts) * 100, 1) if total_attempts > 0 else 0.0

    return {
        "sources_count": sources_count,
        "quiz_items_count": quiz_count,
        "active_wrong_notes_count": active_wrong_count,
        "graduated_wrong_notes_count": graduated_wrong_count,
        "total_attempts": total_attempts,
        "pass_rate": pass_rate,
        "weak_domains": weak_domains,
        "models": {
            "fast": settings.fast_model_name,
            "reasoning": settings.reasoning_model_name,
        },
    }


@router.post("/sources/ingest")
async def ingest_source(
    payload: IngestSourceRequest,
    session: AsyncSession = Depends(get_db_session),
) -> dict:
    """Ingest a Web URL, public Google Docs link, or Markdown text and generate quiz items."""
    if payload.source_type == "url":
        extraction = await extract_sentences_from_web_url(payload.content_or_url)
    elif payload.source_type == "gdocs":
        extraction = await fetch_google_doc_plain_text(payload.content_or_url)
    else:
        extraction = parse_markdown_document(
            payload.content_or_url, title=payload.title or "Markdown Notes"
        )

    return await _persist_extracted_source(
        session,
        extraction,
        max_vocab=payload.max_vocab,
        max_reading=payload.max_reading,
    )


@router.post("/sources/upload")
async def upload_source_file(
    file: UploadFile = File(...),
    title: str | None = Form(default=None),
    max_vocab: int = Form(default=8),
    max_reading: int = Form(default=4),
    session: AsyncSession = Depends(get_db_session),
) -> dict:
    """Upload a PDF or Markdown file and generate domain quiz items."""
    filename = file.filename or "uploaded_doc"
    suffix = Path(filename).suffix.lower()
    raw_bytes = await file.read()

    if suffix == ".pdf":
        with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tmp:
            tmp.write(raw_bytes)
            tmp_path = tmp.name
        try:
            extraction = extract_sentences_from_pdf_file(tmp_path, title=title or Path(filename).stem)
        finally:
            Path(tmp_path).unlink(missing_ok=True)
    elif suffix in {".md", ".markdown", ".txt"}:
        text = raw_bytes.decode("utf-8", errors="ignore")
        extraction = parse_markdown_document(text, title=title or Path(filename).stem)
    else:
        raise HTTPException(
            status_code=400,
            detail={
                "status": "error",
                "error_code": "UNSUPPORTED_FILE_TYPE",
                "message": f"Unsupported file extension '{suffix}'.",
                "recovery_instruction": "Upload a .pdf, .md, or .txt file.",
            },
        )

    return await _persist_extracted_source(
        session,
        extraction,
        max_vocab=max_vocab,
        max_reading=max_reading,
    )


@router.get("/sources")
async def list_sources(session: AsyncSession = Depends(get_db_session)) -> dict:
    """List all registered learning sources with their generated quiz counts."""
    settings = get_settings()
    stmt = (
        select(Source, func.count(QuizItem.id))
        .outerjoin(QuizItem, QuizItem.source_id == Source.id)
        .where(Source.user_id == settings.default_user_id)
        .group_by(Source.id)
        .order_by(Source.created_at.desc())
    )
    rows = (await session.execute(stmt)).all()
    return {
        "sources": [
            {
                "id": src.id,
                "title": src.title,
                "source_type": src.source_type,
                "origin_ref": src.origin_ref,
                "sentence_count": src.sentence_count,
                "quiz_count": count,
                "created_at": src.created_at.isoformat(),
            }
            for src, count in rows
        ]
    }


@router.delete("/sources/{source_id}")
async def request_delete_source(source_id: str) -> dict:
    """Request Human-in-the-Loop (HITL) confirmation before deleting a source."""
    settings = get_settings()
    result = await request_source_deletion_confirmation(
        source_id=source_id, user_id=settings.default_user_id
    )
    if result.get("status") == "error":
        raise HTTPException(status_code=404, detail=result)
    return result


@router.post("/sessions/daily")
async def create_daily_session(
    payload: CreateSessionRequest,
    session: AsyncSession = Depends(get_db_session),
) -> dict:
    """Assemble a focused 10-minute daily session prioritizing due wrong-answer notes."""
    settings = get_settings()
    uid = settings.default_user_id

    # 1. Fetch active wrong-answer notes ordered by urgency
    review_stmt = (
        select(WrongAnswerNote, QuizItem)
        .join(QuizItem, WrongAnswerNote.quiz_item_id == QuizItem.id)
        .where(WrongAnswerNote.user_id == uid, WrongAnswerNote.status == "active")
        .order_by(WrongAnswerNote.next_review_at.asc(), WrongAnswerNote.fail_count.desc())
    )
    review_rows = (await session.execute(review_stmt)).all()

    selected_vocab: list[tuple[QuizItem, bool]] = []
    selected_reading: list[tuple[QuizItem, bool]] = []
    used_ids: set[str] = set()

    for _, item in review_rows:
        if item.quiz_type == "vocab" and len(selected_vocab) < payload.vocab_count:
            selected_vocab.append((item, True))
            used_ids.add(item.id)
        elif item.quiz_type == "reading" and len(selected_reading) < payload.reading_count:
            selected_reading.append((item, True))
            used_ids.add(item.id)

    # 2. Fill remaining slots with fresh items from user's sources
    fresh_stmt = (
        select(QuizItem)
        .join(Source, QuizItem.source_id == Source.id)
        .where(Source.user_id == uid)
        .order_by(QuizItem.created_at.desc())
    )
    fresh_items = (await session.execute(fresh_stmt)).scalars().all()

    for item in fresh_items:
        if item.id in used_ids:
            continue
        if item.quiz_type == "vocab" and len(selected_vocab) < payload.vocab_count:
            selected_vocab.append((item, False))
            used_ids.add(item.id)
        elif item.quiz_type == "reading" and len(selected_reading) < payload.reading_count:
            selected_reading.append((item, False))
            used_ids.add(item.id)

    combined = selected_vocab + selected_reading
    if not combined:
        raise HTTPException(
            status_code=400,
            detail={
                "status": "error",
                "error_code": "NO_QUIZ_ITEMS_AVAILABLE",
                "message": "No quiz items available yet. Please ingest at least one source first.",
                "recovery_instruction": "Add a Web URL, PDF, Markdown note, or Google Docs link on the Sources tab.",
            },
        )

    quiz_session = QuizSession(
        user_id=uid,
        status="active",
        total_count=len(combined),
        vocab_count=len(selected_vocab),
        reading_count=len(selected_reading),
        item_ids_json=json.dumps([item.id for item, _ in combined]),
    )
    session.add(quiz_session)
    await session.commit()
    await session.refresh(quiz_session)

    return {
        "session_id": quiz_session.id,
        "status": quiz_session.status,
        "total_count": quiz_session.total_count,
        "vocab_count": quiz_session.vocab_count,
        "reading_count": quiz_session.reading_count,
        "items": [
            _serialize_quiz_item(item, reading_wpm=payload.reading_wpm, is_review=is_rev)
            for item, is_rev in combined
        ],
    }


@router.post("/sessions/{session_id}/submit")
async def submit_quiz_answer(
    session_id: str,
    payload: SubmitAnswerRequest,
    session: AsyncSession = Depends(get_db_session),
) -> dict:
    """Grade a subjective answer via AnswerEvaluatorAgent, update wrong notes, and trigger async memory."""
    settings = get_settings()
    quiz_session = await session.get(QuizSession, session_id)
    if quiz_session is None:
        raise HTTPException(status_code=404, detail="Quiz session not found.")

    item = await session.get(QuizItem, payload.quiz_item_id)
    if item is None:
        raise HTTPException(status_code=404, detail="Quiz item not found.")

    scrubbed_answer = redact_text(payload.user_answer)
    evaluation = await agent_service.evaluate_subjective_answer(
        quiz_type=item.quiz_type,
        target_text=item.target_text,
        context_paragraph=item.context_paragraph,
        reference_meaning=item.reference_meaning,
        user_answer=scrubbed_answer,
    )

    attempt = QuizAttempt(
        session_id=session_id,
        quiz_item_id=item.id,
        user_answer=scrubbed_answer,
        score=evaluation.score,
        verdict=evaluation.verdict,
        feedback=evaluation.feedback,
        elapsed_seconds=payload.elapsed_seconds,
    )
    session.add(attempt)

    # Mark session completed if all items answered
    attempt_count = (
        await session.execute(
            select(func.count(QuizAttempt.id)).where(QuizAttempt.session_id == session_id)
        )
    ).scalar_one()
    if attempt_count + 1 >= quiz_session.total_count:
        quiz_session.status = "completed"
        quiz_session.completed_at = utc_now()

    await session.commit()

    # Update spaced-repetition wrong-answer notebook
    wrong_note_result = await record_quiz_attempt_in_wrong_notes(
        quiz_item_id=item.id,
        verdict=evaluation.verdict,
        user_answer=scrubbed_answer,
        feedback=evaluation.feedback,
        user_id=settings.default_user_id,
    )

    # Non-blocking async memory consolidation (never blocks UI response)
    memory_consolidator.schedule_attempt_consolidation(
        user_id=settings.default_user_id,
        quiz_item_id=item.id,
        verdict=evaluation.verdict,
        score=evaluation.score,
        user_answer=scrubbed_answer,
        feedback=evaluation.feedback,
    )

    return {
        "attempt_id": attempt.id,
        "quiz_item_id": item.id,
        "evaluation": evaluation.model_dump(),
        "reference_meaning": item.reference_meaning,
        "wrong_note": wrong_note_result,
        "session_status": quiz_session.status,
    }


@router.get("/wrong-notes")
async def list_wrong_notes(
    status: Literal["active", "graduated", "all"] = Query(default="active"),
    session: AsyncSession = Depends(get_db_session),
) -> dict:
    """List wrong-answer notebook entries with review priority and mastery streaks."""
    settings = get_settings()
    stmt = (
        select(WrongAnswerNote, QuizItem)
        .join(QuizItem, WrongAnswerNote.quiz_item_id == QuizItem.id)
        .where(WrongAnswerNote.user_id == settings.default_user_id)
        .order_by(WrongAnswerNote.next_review_at.asc(), WrongAnswerNote.fail_count.desc())
    )
    if status != "all":
        stmt = stmt.where(WrongAnswerNote.status == status)

    rows = (await session.execute(stmt)).all()
    return {
        "notes": [
            {
                "id": note.id,
                "quiz_item_id": item.id,
                "quiz_type": item.quiz_type,
                "target_text": item.target_text,
                "context_paragraph": item.context_paragraph,
                "highlight_span": item.highlight_span,
                "reference_meaning": item.reference_meaning,
                "domain_tag": item.domain_tag,
                "fail_count": note.fail_count,
                "pass_streak": note.pass_streak,
                "status": note.status,
                "next_review_at": note.next_review_at.isoformat(),
                "last_user_answer": note.last_user_answer,
                "last_feedback": note.last_feedback,
            }
            for note, item in rows
        ]
    }


@router.post("/wrong-notes/reset")
async def request_reset_wrong_notes() -> dict:
    """Request Human-in-the-Loop (HITL) confirmation before resetting wrong-answer notes."""
    settings = get_settings()
    return await request_wrong_notes_reset_confirmation(user_id=settings.default_user_id)


@router.get("/hitl/pending")
async def list_pending_confirmations(session: AsyncSession = Depends(get_db_session)) -> dict:
    """List unresolved Human-in-the-Loop confirmation requests."""
    settings = get_settings()
    stmt = (
        select(PendingConfirmation)
        .where(
            PendingConfirmation.user_id == settings.default_user_id,
            PendingConfirmation.status == "pending",
        )
        .order_by(PendingConfirmation.created_at.desc())
    )
    rows = (await session.execute(stmt)).scalars().all()
    return {
        "confirmations": [
            {
                "id": rec.id,
                "action_type": rec.action_type,
                "description": rec.description,
                "status": rec.status,
                "created_at": rec.created_at.isoformat(),
            }
            for rec in rows
        ]
    }


@router.post("/hitl/confirm/{confirmation_id}")
async def confirm_hitl_action(confirmation_id: str, payload: ResolveHITLRequest) -> dict:
    """Approve or reject a paused HITL confirmation request."""
    result = await resolve_pending_confirmation(
        confirmation_id=confirmation_id, approved=payload.approved
    )
    if result.get("status") == "error":
        raise HTTPException(status_code=400, detail=result)
    return result


@router.get("/memory/search")
async def search_memory(q: str = Query(..., min_length=1), top_k: int = Query(default=5, ge=1, le=10)) -> dict:
    """Query persistent vector-indexed semantic memory for related domain terms."""
    settings = get_settings()
    return await search_similar_learning_memories(
        query_text=q, user_id=settings.default_user_id, top_k=top_k
    )
