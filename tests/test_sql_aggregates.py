"""
Phase 5.7: KPIs count every row, not the newest 500.
"""
from __future__ import annotations

import uuid

from backend.models.db_models import CommunicationMessage
from backend.services.communication_service import metrics
from backend.services.database import session_scope
from backend.services.observability_service import build_observability_snapshot

ROWS = 620  # more than storage.DEFAULT_RECORD_LIMIT (500)


def _seed(user_id: str) -> None:
    with session_scope() as db:
        for i in range(ROWS):
            db.add(CommunicationMessage(
                user_id=user_id, channel="whatsapp", content=f"m{i}",
                direction="outbound" if i % 2 else "inbound", status="sent",
                risk_level="high" if i < 40 else "low", intent="question"))


def test_counts_cover_every_row():
    user_id = f"agg-{uuid.uuid4().hex[:10]}"
    _seed(user_id)
    snap = build_observability_snapshot(user_id)
    assert snap["kpis"]["total_messages"] == ROWS
    assert snap["kpis"]["high_risk_alerts"] == 40   # all in the oldest rows
    assert snap["kpis"]["inbound_messages"] == ROWS // 2
    assert len(snap["recent_events"]) == 20

    m = metrics(user_id)
    assert m["total_messages"] == ROWS and m["high_risk_count"] == 40
    assert m["by_intent"] == {"question": ROWS // 2}


def test_care_team_scope_and_empty_team():
    a, b = f"agg-{uuid.uuid4().hex[:10]}", f"agg-{uuid.uuid4().hex[:10]}"
    _seed(a)
    _seed(b)
    assert build_observability_snapshot(user_ids=[a, b])["kpis"]["total_messages"] == 2 * ROWS
    empty = build_observability_snapshot(user_ids=[])
    assert empty["kpis"]["total_messages"] == 0 and empty["scope"] == "care_team"
