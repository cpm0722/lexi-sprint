"""Human-in-the-Loop (HITL) ADK tools requiring explicit confirmation for high-stakes actions.

Implements native ADK ``ToolContext.request_confirmation`` when executed inside an ADK
runner, alongside persistent ``PendingConfirmation`` records for REST/UI confirmation modals.
"""

from __future__ import annotations

import json
from typing import Any

from agents.schemas.quiz_schemas import HITLConfirmationRequest
from agents.tools.errors import build_guided_error
from backend.db.database import get_session_factory
from backend.db.models import PendingConfirmation, Source, WrongAnswerNote, utc_now


async def _create_pending_confirmation(
    *,
    user_id: str,
    action_type: str,
    description: str,
    payload: dict[str, Any],
) -> PendingConfirmation:
    factory = get_session_factory()
    async with factory() as session:
        record = PendingConfirmation(
            user_id=user_id,
            action_type=action_type,
            description=description,
            payload_json=json.dumps(payload),
            status="pending",
        )
        session.add(record)
        await session.commit()
        await session.refresh(record)
        return record


async def request_source_deletion_confirmation(
    source_id: str,
    user_id: str = "default-learner",
    tool_context: Any | None = None,
) -> dict:
    """Delete a learning source ONLY after explicit human confirmation (HITL gate).

    High-stakes destructive action: deletes the source and all associated quiz items.
    If not yet confirmed, pauses execution via ADK ``tool_context.request_confirmation``
    (when available) and records a ``PendingConfirmation`` token for UI approval.

    Args:
        source_id: UUID of the ``Source`` to delete.
        user_id: Learner identifier.
        tool_context: Optional ADK ``ToolContext`` for native confirmation pause/resume.

    Returns:
        ``HITLConfirmationRequest`` payload if awaiting approval, deletion confirmation
        dict if approved, or ``ToolErrorResponse`` if the source does not exist.
    """
    factory = get_session_factory()
    async with factory() as session:
        source = await session.get(Source, source_id)
        if source is None:
            return build_guided_error(
                error_code="SOURCE_NOT_FOUND",
                message=f"Source '{source_id}' was not found.",
                recovery_instruction="List available sources first and verify the source_id.",
            )
        source_title = source.title

    # Check native ADK ToolConfirmation state if running inside ADK Runner
    tool_confirmation = getattr(tool_context, "tool_confirmation", None) if tool_context else None
    if tool_confirmation is None:
        record = await _create_pending_confirmation(
            user_id=user_id,
            action_type="delete_source",
            description=f"Delete source '{source_title}' and all its generated quiz items.",
            payload={"source_id": source_id},
        )
        if tool_context is not None and hasattr(tool_context, "request_confirmation"):
            tool_context.request_confirmation(
                hint=f"Confirm permanent deletion of source '{source_title}' (ID: {source_id})?",
                payload={"confirmation_id": record.id, "source_id": source_id},
            )
        return HITLConfirmationRequest(
            confirmation_id=record.id,
            action_type="delete_source",
            description=record.description,
        ).model_dump()

    if not getattr(tool_confirmation, "confirmed", False):
        return {
            "status": "cancelled",
            "action_type": "delete_source",
            "message": f"Deletion of source '{source_title}' was rejected by the user.",
        }

    async with factory() as session:
        source = await session.get(Source, source_id)
        if source:
            await session.delete(source)
            await session.commit()

    return {
        "status": "executed",
        "action_type": "delete_source",
        "source_id": source_id,
        "message": f"Source '{source_title}' and its quiz items were permanently deleted.",
    }


async def request_wrong_notes_reset_confirmation(
    user_id: str = "default-learner",
    tool_context: Any | None = None,
) -> dict:
    """Reset the learner's entire wrong-answer notebook ONLY after human confirmation.

    High-stakes destructive action: clears all spaced-repetition wrong-answer notes.
    Pauses for explicit user approval via ADK ``tool_context.request_confirmation``
    and persists a confirmation request token.

    Args:
        user_id: Learner identifier whose wrong-answer notebook will be cleared.
        tool_context: Optional ADK ``ToolContext`` for native confirmation pause/resume.

    Returns:
        ``HITLConfirmationRequest`` payload if awaiting approval, or execution summary
        once confirmed.
    """
    tool_confirmation = getattr(tool_context, "tool_confirmation", None) if tool_context else None
    if tool_confirmation is None:
        record = await _create_pending_confirmation(
            user_id=user_id,
            action_type="reset_wrong_notes",
            description="Permanently clear all wrong-answer notebook entries and reset review streaks.",
            payload={"user_id": user_id},
        )
        if tool_context is not None and hasattr(tool_context, "request_confirmation"):
            tool_context.request_confirmation(
                hint="Confirm resetting your entire wrong-answer notebook? This cannot be undone.",
                payload={"confirmation_id": record.id, "user_id": user_id},
            )
        return HITLConfirmationRequest(
            confirmation_id=record.id,
            action_type="reset_wrong_notes",
            description=record.description,
        ).model_dump()

    if not getattr(tool_confirmation, "confirmed", False):
        return {
            "status": "cancelled",
            "action_type": "reset_wrong_notes",
            "message": "Wrong-answer notebook reset was cancelled by the user.",
        }

    from sqlalchemy import delete

    factory = get_session_factory()
    async with factory() as session:
        result = await session.execute(
            delete(WrongAnswerNote).where(WrongAnswerNote.user_id == user_id)
        )
        await session.commit()
        deleted_count = result.rowcount or 0

    return {
        "status": "executed",
        "action_type": "reset_wrong_notes",
        "deleted_count": deleted_count,
        "message": f"Cleared {deleted_count} wrong-answer notebook entries.",
    }


async def resolve_pending_confirmation(
    confirmation_id: str,
    approved: bool,
) -> dict:
    """Resolve a persisted HITL confirmation request and execute the action if approved.

    Args:
        confirmation_id: UUID of the ``PendingConfirmation`` record.
        approved: ``True`` to execute the paused action, ``False`` to reject it.

    Returns:
        Result dictionary describing the executed or rejected action.
    """
    from sqlalchemy import delete

    factory = get_session_factory()
    async with factory() as session:
        record = await session.get(PendingConfirmation, confirmation_id)
        if record is None:
            return build_guided_error(
                error_code="CONFIRMATION_NOT_FOUND",
                message=f"Confirmation request '{confirmation_id}' was not found.",
                recovery_instruction="Ask the user to retry the action to generate a fresh confirmation.",
            )
        if record.status != "pending":
            return build_guided_error(
                error_code="CONFIRMATION_ALREADY_RESOLVED",
                message=f"Confirmation '{confirmation_id}' was already {record.status}.",
                recovery_instruction="Inform the user that this confirmation has already been processed.",
            )

        record.status = "approved" if approved else "rejected"
        record.resolved_at = utc_now()
        payload = json.loads(record.payload_json)
        action_type = record.action_type

        if not approved:
            await session.commit()
            return {
                "status": "rejected",
                "confirmation_id": confirmation_id,
                "action_type": action_type,
                "message": "Action cancelled by user.",
            }

        execution_detail = ""
        if action_type == "delete_source":
            source = await session.get(Source, payload["source_id"])
            if source:
                title = source.title
                await session.delete(source)
                execution_detail = f"Deleted source '{title}'."
            else:
                execution_detail = "Source was already deleted."
        elif action_type == "reset_wrong_notes":
            res = await session.execute(
                delete(WrongAnswerNote).where(WrongAnswerNote.user_id == payload["user_id"])
            )
            execution_detail = f"Reset {res.rowcount or 0} wrong-answer notes."

        await session.commit()
        return {
            "status": "approved",
            "confirmation_id": confirmation_id,
            "action_type": action_type,
            "message": execution_detail,
        }
