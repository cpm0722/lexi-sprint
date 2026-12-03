"""End-to-end FastAPI integration tests covering ingestion, daily quiz, wrong notes, memory, and HITL."""

from __future__ import annotations

import pytest
from httpx import ASGITransport, AsyncClient

from agents.plugins.async_memory import memory_consolidator
from backend.main import create_app

SAMPLE_MD = """
# Engineering Notes
Idempotent operations ensure that retrying a failed network call never creates duplicate records.
Backpressure mechanisms allow overloaded consumers to signal upstream producers to throttle traffic.
Distributed tracing correlates spans across microservices to diagnose tail latency bottlenecks.
"""


@pytest.mark.asyncio
async def test_full_learning_lifecycle_and_hitl_flow():
    app = create_app()
    transport = ASGITransport(app=app)

    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # 1. Health check
        health = await client.get("/api/health")
        assert health.status_code == 200
        assert health.json()["models"]["fast"] == "gemini-3.8-flash"
        assert health.json()["models"]["reasoning"] == "gemini-4-neon"

        # 2. Ingest Markdown source
        ingest = await client.post(
            "/api/sources/ingest",
            json={
                "source_type": "markdown",
                "title": "Distributed Systems 101",
                "content_or_url": SAMPLE_MD,
                "max_vocab": 3,
                "max_reading": 2,
            },
        )
        assert ingest.status_code == 200
        ingest_data = ingest.json()
        source_id = ingest_data["source"]["id"]
        assert ingest_data["generated_quiz_count"] >= 3

        # 3. Create daily 10-minute session
        sess = await client.post(
            "/api/sessions/daily",
            json={"vocab_count": 3, "reading_count": 2, "reading_wpm": 180},
        )
        assert sess.status_code == 200
        sess_data = sess.json()
        session_id = sess_data["session_id"]
        first_item = sess_data["items"][0]

        # 4. Submit an intentionally wrong answer -> expect FAIL + Wrong Answer Note creation
        submit = await client.post(
            f"/api/sessions/{session_id}/submit",
            json={
                "quiz_item_id": first_item["id"],
                "user_answer": "완전히 관련 없는 오답입니다",
                "elapsed_seconds": 12,
            },
        )
        assert submit.status_code == 200
        submit_data = submit.json()
        assert submit_data["evaluation"]["verdict"] == "FAIL"
        assert submit_data["wrong_note"]["note_status"] == "active"

        # 5. Flush async memory consolidation & verify semantic vector search
        await memory_consolidator.flush()
        mem_search = await client.get("/api/memory/search", params={"q": "idempotent network"})
        assert mem_search.status_code == 200
        assert len(mem_search.json()["matches"]) >= 1

        # 6. Verify wrong note appears in notebook
        notes = await client.get("/api/wrong-notes", params={"status": "active"})
        assert notes.status_code == 200
        assert len(notes.json()["notes"]) == 1

        # 7. Request source deletion -> MUST pause with HITL confirmation_required
        del_req = await client.delete(f"/api/sources/{source_id}")
        assert del_req.status_code == 200
        del_payload = del_req.json()
        assert del_payload["status"] == "confirmation_required"
        conf_id = del_payload["confirmation_id"]

        # Source still exists before human approval
        sources_before = await client.get("/api/sources")
        assert len(sources_before.json()["sources"]) == 1

        # 8. Approve HITL confirmation -> source is now deleted
        confirm = await client.post(f"/api/hitl/confirm/{conf_id}", json={"approved": True})
        assert confirm.status_code == 200
        assert confirm.json()["status"] == "approved"

        sources_after = await client.get("/api/sources")
        assert len(sources_after.json()["sources"]) == 0
