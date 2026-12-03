"""SQLAlchemy Async ORM models for LexiSprint learning state and memory."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def utc_now() -> datetime:
    """Return timezone-aware UTC timestamp."""
    return datetime.now(timezone.utc)


def new_uuid() -> str:
    """Return a string UUID4 identifier."""
    return str(uuid.uuid4())


class Base(DeclarativeBase):
    """Declarative base for all ORM models."""


class Source(Base):
    """A registered learning source (Web URL, PDF, Markdown, or Google Docs)."""

    __tablename__ = "sources"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    user_id: Mapped[str] = mapped_column(String(64), default="default-learner", index=True)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    source_type: Mapped[str] = mapped_column(String(32), nullable=False)  # url|pdf|markdown|gdocs
    origin_ref: Mapped[str] = mapped_column(Text, nullable=False)
    raw_text_hash: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    sentence_count: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)

    quiz_items: Mapped[list[QuizItem]] = relationship(
        back_populates="source", cascade="all, delete-orphan"
    )


class QuizItem(Base):
    """A vocabulary or reading comprehension quiz item extracted from a source."""

    __tablename__ = "quiz_items"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    source_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("sources.id", ondelete="CASCADE"), index=True
    )
    quiz_type: Mapped[str] = mapped_column(String(16), nullable=False, index=True)  # vocab|reading
    target_text: Mapped[str] = mapped_column(Text, nullable=False)
    context_paragraph: Mapped[str] = mapped_column(Text, nullable=False)
    highlight_span: Mapped[str] = mapped_column(Text, nullable=False)
    word_count: Mapped[int] = mapped_column(Integer, default=0)
    reading_seconds: Mapped[int] = mapped_column(Integer, default=10)
    reference_meaning: Mapped[str] = mapped_column(Text, nullable=False)
    domain_tag: Mapped[str] = mapped_column(String(64), default="general-tech")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)

    source: Mapped[Source] = relationship(back_populates="quiz_items")
    attempts: Mapped[list[QuizAttempt]] = relationship(
        back_populates="quiz_item", cascade="all, delete-orphan"
    )
    wrong_notes: Mapped[list[WrongAnswerNote]] = relationship(
        back_populates="quiz_item", cascade="all, delete-orphan"
    )


class QuizSession(Base):
    """A daily 10-minute learning session with fixed question allocation."""

    __tablename__ = "quiz_sessions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    user_id: Mapped[str] = mapped_column(String(64), default="default-learner", index=True)
    status: Mapped[str] = mapped_column(String(16), default="active")  # active|completed
    total_count: Mapped[int] = mapped_column(Integer, default=10)
    vocab_count: Mapped[int] = mapped_column(Integer, default=7)
    reading_count: Mapped[int] = mapped_column(Integer, default=3)
    item_ids_json: Mapped[str] = mapped_column(Text, default="[]")
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    attempts: Mapped[list[QuizAttempt]] = relationship(
        back_populates="session", cascade="all, delete-orphan"
    )


class QuizAttempt(Base):
    """A single subjective quiz answer attempt graded by the AnswerEvaluatorAgent."""

    __tablename__ = "quiz_attempts"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    session_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("quiz_sessions.id", ondelete="CASCADE"), index=True
    )
    quiz_item_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("quiz_items.id", ondelete="CASCADE"), index=True
    )
    user_answer: Mapped[str] = mapped_column(Text, nullable=False)
    score: Mapped[int] = mapped_column(Integer, nullable=False)
    verdict: Mapped[str] = mapped_column(String(8), nullable=False)  # PASS|FAIL
    feedback: Mapped[str] = mapped_column(Text, nullable=False)
    elapsed_seconds: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)

    session: Mapped[QuizSession] = relationship(back_populates="attempts")
    quiz_item: Mapped[QuizItem] = relationship(back_populates="attempts")


class WrongAnswerNote(Base):
    """Spaced-repetition wrong-answer notebook entry."""

    __tablename__ = "wrong_answer_notes"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    user_id: Mapped[str] = mapped_column(String(64), default="default-learner", index=True)
    quiz_item_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("quiz_items.id", ondelete="CASCADE"), index=True
    )
    fail_count: Mapped[int] = mapped_column(Integer, default=1)
    pass_streak: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(16), default="active", index=True)  # active|graduated
    next_review_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    last_user_answer: Mapped[str] = mapped_column(Text, default="")
    last_feedback: Mapped[str] = mapped_column(Text, default="")
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now
    )

    quiz_item: Mapped[QuizItem] = relationship(back_populates="wrong_notes")


class LearnerMemory(Base):
    """Long-term consolidated learner mastery profile updated asynchronously."""

    __tablename__ = "learner_memory"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    user_id: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    weak_domains_json: Mapped[str] = mapped_column(Text, default="{}")
    common_error_patterns: Mapped[str] = mapped_column(Text, default="")
    total_attempts: Mapped[int] = mapped_column(Integer, default=0)
    total_passes: Mapped[int] = mapped_column(Integer, default=0)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now
    )


class SemanticMemoryEntry(Base):
    """Persistent vector-indexed memory record for semantic similarity retrieval."""

    __tablename__ = "semantic_memory_entries"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    user_id: Mapped[str] = mapped_column(String(64), default="default-learner", index=True)
    entry_type: Mapped[str] = mapped_column(String(32), index=True)  # quiz_item|mistake_pattern
    reference_id: Mapped[str] = mapped_column(String(36), index=True)
    content_text: Mapped[str] = mapped_column(Text, nullable=False)
    domain_tag: Mapped[str] = mapped_column(String(64), default="general-tech")
    embedding_json: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class PendingConfirmation(Base):
    """Human-in-the-Loop (HITL) pending confirmation state for high-stakes actions."""

    __tablename__ = "pending_confirmations"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    user_id: Mapped[str] = mapped_column(String(64), default="default-learner", index=True)
    action_type: Mapped[str] = mapped_column(String(64), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    payload_json: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(16), default="pending")  # pending|approved|rejected
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
