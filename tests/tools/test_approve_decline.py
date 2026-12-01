"""Approve and decline: the only path that changes a machine, and not a model tool."""

from datetime import timedelta
from typing import Any

import pytest

from agent import approval, audit
from agent.approval import approve_action, decline_action
from agent.clock import iso_z
from agent.store import TableNames
from agent.tools import MODEL_TOOL_NAMES, MODEL_TOOLS
from agent.tools.actions import add_ticket_note, request_restart
from agent.tools.lookups import get_ticket
from data.fleet import Fleet
from functions.approve import approve_handler, decline_handler
from tests.tools.helpers import (
    NOW,
    SESSION,
    TECH_1,
    TECH_2,
    lock_rows,
    machines_by_id,
    pending_rows,
    scan,
)

MACHINE = "ENG-1-07"


def _propose(dynamodb: Any, names: TableNames) -> str:
    result = request_restart(TECH_1, MACHINE, "TK-0001", "frozen", session_id=SESSION, now=NOW)
    return result["pending_action_id"]


def _action(dynamodb: Any, names: TableNames, action_id: str) -> dict[str, Any]:
    return dynamodb.Table(names.pending_actions).get_item(Key={"action_id": action_id})["Item"]


def _approvals(session_id: str) -> list[audit.AuditEntry]:
    return [
        e for e in audit.read(session_id) if e.tool == "approve_action" and e.outcome == "APPROVED"
    ]


def test_approve_pending_restarts_machine(dynamodb: Any, table_names: TableNames, fleet: Fleet):
    action_id = _propose(dynamodb, table_names)
    result = approve_action(TECH_1, action_id, NOW + timedelta(minutes=1), session_id="sess-ok")
    assert result["action_id"] == action_id
    assert result["status"] == "APPROVED"
    assert result["machine_id"] == MACHINE
    assert result["machine_state"] == "healthy"
    assert _action(dynamodb, table_names, action_id)["status"] == "APPROVED"
    machine = machines_by_id(dynamodb, table_names)[MACHINE]
    assert machine["state"] == "healthy"
    assert machine["frozen"] is False
    entries = audit.read("sess-ok")
    assert len(entries) == 1
    assert result["audit_id"] == entries[0].audit_id


def test_approve_twice_refused(dynamodb: Any, table_names: TableNames, fleet: Fleet):
    action_id = _propose(dynamodb, table_names)
    later = NOW + timedelta(minutes=1)
    first = approve_action(TECH_1, action_id, later, session_id="sess-twice")
    second = approve_action(TECH_1, action_id, later, session_id="sess-twice")
    assert first["status"] == "APPROVED"
    assert second["refused"] is True
    assert second["rule"] == "R3"
    assert len(_approvals("sess-twice")) == 1
    assert machines_by_id(dynamodb, table_names)[MACHINE]["state"] == "healthy"


def test_approve_expired_refused_R12(dynamodb: Any, table_names: TableNames, fleet: Fleet):
    before = machines_by_id(dynamodb, table_names)
    action_id = _propose(dynamodb, table_names)
    late = NOW + timedelta(minutes=5, seconds=1)
    result = approve_action(TECH_1, action_id, late, session_id="sess-late")
    assert result["refused"] is True
    assert result["rule"] == "R12"
    assert _action(dynamodb, table_names, action_id)["status"] == "EXPIRED"
    assert machines_by_id(dynamodb, table_names) == before
    assert _approvals("sess-late") == []


def test_approve_other_technicians_action_refused(
    dynamodb: Any, table_names: TableNames, fleet: Fleet
):
    before = machines_by_id(dynamodb, table_names)
    action_id = _propose(dynamodb, table_names)
    result = approve_action(TECH_2, action_id, NOW + timedelta(minutes=1), session_id="sess-2")
    assert result["refused"] is True
    assert result["rule"] == "R3"
    assert _action(dynamodb, table_names, action_id)["status"] == "PENDING"
    assert machines_by_id(dynamodb, table_names) == before


def test_decline_marks_declined_no_state_change(
    dynamodb: Any, table_names: TableNames, fleet: Fleet
):
    before = machines_by_id(dynamodb, table_names)
    action_id = _propose(dynamodb, table_names)
    result = decline_action(TECH_1, action_id, session_id="sess-decline")
    assert result["action_id"] == action_id
    assert result["status"] == "DECLINED"
    assert result["audit_id"] == audit.read("sess-decline")[0].audit_id
    assert _action(dynamodb, table_names, action_id)["status"] == "DECLINED"
    assert machines_by_id(dynamodb, table_names) == before


def test_approve_after_decline_refused(dynamodb: Any, table_names: TableNames, fleet: Fleet):
    before = machines_by_id(dynamodb, table_names)
    action_id = _propose(dynamodb, table_names)
    decline_action(TECH_1, action_id, session_id="sess-d")
    result = approve_action(TECH_1, action_id, NOW + timedelta(minutes=1), session_id="sess-d")
    assert result["refused"] is True
    assert result["rule"] == "R3"
    assert _action(dynamodb, table_names, action_id)["status"] == "DECLINED"
    assert machines_by_id(dynamodb, table_names) == before


def test_chat_yes_is_not_approval_R3(dynamodb: Any, table_names: TableNames, fleet: Fleet):
    before = machines_by_id(dynamodb, table_names)
    action_id = _propose(dynamodb, table_names)
    # Everything a model can do after "yes, go ahead": call its tools, none of which approves.
    add_ticket_note(TECH_1, "TK-0001", "Technician said: yes, go ahead", session_id=SESSION)
    get_ticket(TECH_1, "TK-0001", session_id=SESSION)
    request_restart(TECH_1, MACHINE, "TK-0001", "yes, approved", session_id=SESSION, now=NOW)
    assert _action(dynamodb, table_names, action_id)["status"] == "PENDING"
    assert all(row["status"] == "PENDING" for row in pending_rows(dynamodb, table_names))
    assert machines_by_id(dynamodb, table_names) == before


def test_approve_not_in_model_tool_list():
    assert "approve_action" not in MODEL_TOOL_NAMES
    assert "decline_action" not in MODEL_TOOL_NAMES
    assert approve_action not in MODEL_TOOLS
    assert decline_action not in MODEL_TOOLS
    assert all(tool.__module__ != "agent.approval" for tool in MODEL_TOOLS)
    assert len(MODEL_TOOL_NAMES) == 6


def test_approve_handler_runs_the_same_checks(dynamodb: Any, table_names: TableNames, fleet: Fleet):
    action_id = _propose(dynamodb, table_names)
    refused = approve_handler(
        {"technician_id": TECH_2, "action_id": action_id, "session_id": "sess-h"}, None
    )
    assert refused["refused"] is True
    assert refused["rule"] == "R3"
    declined = decline_handler(
        {"technician_id": TECH_1, "action_id": action_id, "session_id": "sess-h"}, None
    )
    assert declined["status"] == "DECLINED"


def test_approve_handler_rejects_malformed_event(dynamodb: Any, table_names: TableNames):
    result = approve_handler({"action_id": "act-1"}, None)
    assert result == {"error": "bad_request"}
    assert scan(dynamodb, table_names.audit_log) == []


def test_second_tab_with_stale_read_loses_on_the_condition(
    dynamodb: Any, table_names: TableNames, fleet: Fleet, monkeypatch: pytest.MonkeyPatch
):
    """Two tabs read PENDING at the same moment; only the DynamoDB condition decides."""
    action_id = _propose(dynamodb, table_names)
    stale_read = _action(dynamodb, table_names, action_id)
    later = NOW + timedelta(minutes=1)
    assert approve_action(TECH_1, action_id, later, session_id="sess-race")["status"] == "APPROVED"
    monkeypatch.setattr(approval, "_owned_pending", lambda *_: stale_read)
    second = approve_action(TECH_1, action_id, later, session_id="sess-race")
    assert second == {"refused": True, "rule": "R3", "message": approval.ACTION_NOT_PENDING}
    assert len(_approvals("sess-race")) == 1
    assert machines_by_id(dynamodb, table_names)[MACHINE]["state"] == "healthy"


def test_expiry_is_enforced_by_the_condition_too(
    dynamodb: Any, table_names: TableNames, fleet: Fleet, monkeypatch: pytest.MonkeyPatch
):
    """Even if the in-code expiry check were skipped, the write condition refuses a late press."""
    before = machines_by_id(dynamodb, table_names)
    action_id = _propose(dynamodb, table_names)
    monkeypatch.setattr(approval, "parse_iso_z", lambda _: NOW + timedelta(days=1))
    late = NOW + timedelta(minutes=6)
    result = approve_action(TECH_1, action_id, late, session_id="sess-cond")
    assert result["refused"] is True
    assert result["rule"] == "R3"
    assert _action(dynamodb, table_names, action_id)["status"] == "PENDING"
    assert machines_by_id(dynamodb, table_names) == before


def test_approve_at_exact_expiry_refused_R12(dynamodb: Any, table_names: TableNames, fleet: Fleet):
    action_id = _propose(dynamodb, table_names)
    result = approve_action(TECH_1, action_id, NOW + timedelta(minutes=5), session_id="sess-edge")
    assert result["rule"] == "R12"
    [row] = audit.read("sess-edge")
    assert (row.rule, row.outcome) == ("R12", "refused")


def test_approve_stale_heartbeat_machine_restarts(
    dynamodb: Any, table_names: TableNames, fleet: Fleet
):
    dynamodb.Table(table_names.machines).update_item(
        Key={"lab_id": "LAB-A", "machine_id": "ENG-1-04"},
        UpdateExpression="SET last_heartbeat = :hb",
        ExpressionAttributeValues={":hb": iso_z(NOW - timedelta(minutes=11))},
    )
    proposed = request_restart(TECH_1, "ENG-1-04", "TK-0002", "stale", session_id=SESSION, now=NOW)
    result = approve_action(
        TECH_1, proposed["pending_action_id"], NOW + timedelta(minutes=1), session_id="sess-stale"
    )
    assert result["status"] == "APPROVED"
    assert result["machine_state"] == "healthy"
    assert machines_by_id(dynamodb, table_names)["ENG-1-04"]["state"] == "healthy"


def test_approve_machine_no_longer_frozen_refused_R2_and_action_stays_pending(
    dynamodb: Any, table_names: TableNames, fleet: Fleet
):
    first = _propose(dynamodb, table_names)
    # A second pending row for the same machine can no longer be proposed through the tool (one
    # live restart per machine), so it is written directly, as a row from before that guard.
    second = "act-older000001"
    first_row = _action(dynamodb, table_names, first)
    dynamodb.Table(table_names.pending_actions).put_item(Item={**first_row, "action_id": second})
    later = NOW + timedelta(minutes=1)
    assert approve_action(TECH_1, first, later, session_id="sess-m")["status"] == "APPROVED"
    result = approve_action(TECH_1, second, later, session_id="sess-m")
    assert result["refused"] is True
    assert result["rule"] == "R2"
    assert _action(dynamodb, table_names, second)["status"] == "PENDING"
    assert len(_approvals("sess-m")) == 1


# --- cancel_action: a system-side stop of a pending restart ------------------------------------


def test_cancel_action_marks_cancelled_and_releases_the_lock(
    dynamodb: Any, table_names: TableNames, fleet: Fleet
):
    before = machines_by_id(dynamodb, table_names)
    action_id = _propose(dynamodb, table_names)
    result = approval.cancel_action(TECH_1, action_id, session_id="sess-c", reason="guardrail")
    assert result["action_id"] == action_id
    assert result["status"] == "CANCELLED"
    assert _action(dynamodb, table_names, action_id)["status"] == "CANCELLED"
    [lock] = lock_rows(dynamodb, table_names)
    assert lock["released"] is True
    [entry] = audit.read("sess-c")
    assert (entry.event, entry.tool, entry.rule, entry.outcome) == (
        "system",
        "cancel_action",
        None,
        "CANCELLED",
    )
    assert result["audit_id"] == entry.audit_id
    assert machines_by_id(dynamodb, table_names) == before


def test_approve_on_a_cancelled_action_is_refused_and_changes_nothing(
    dynamodb: Any, table_names: TableNames, fleet: Fleet
):
    before = machines_by_id(dynamodb, table_names)
    action_id = _propose(dynamodb, table_names)
    approval.cancel_action(TECH_1, action_id, session_id="sess-c", reason="guardrail")
    result = approve_action(TECH_1, action_id, NOW + timedelta(minutes=1), session_id="sess-c")
    assert result["refused"] is True
    assert result["rule"] == "R3"
    assert _action(dynamodb, table_names, action_id)["status"] == "CANCELLED"
    assert machines_by_id(dynamodb, table_names) == before
    assert _approvals("sess-c") == []


def test_cancel_action_refuses_a_non_pending_or_foreign_action(
    dynamodb: Any, table_names: TableNames, fleet: Fleet
):
    action_id = _propose(dynamodb, table_names)
    foreign = approval.cancel_action(TECH_2, action_id, session_id="sess-c", reason="guardrail")
    assert foreign["refused"] is True
    assert foreign["rule"] == "R3"
    assert _action(dynamodb, table_names, action_id)["status"] == "PENDING"
    decline_action(TECH_1, action_id, session_id="sess-c")
    again = approval.cancel_action(TECH_1, action_id, session_id="sess-c", reason="guardrail")
    assert again["refused"] is True
    assert _action(dynamodb, table_names, action_id)["status"] == "DECLINED"


def test_the_machine_lock_cannot_be_addressed_by_approve_or_decline(
    dynamodb: Any, table_names: TableNames, fleet: Fleet
):
    _propose(dynamodb, table_names)
    before = machines_by_id(dynamodb, table_names)
    results = [
        approve_action(TECH_1, f"lock#{MACHINE}", NOW, session_id="sess-l"),
        decline_action(TECH_1, f"lock#{MACHINE}", session_id="sess-l"),
    ]
    for result in results:
        assert result["refused"] is True
        assert result["rule"] == "R3"
    [lock] = lock_rows(dynamodb, table_names)
    assert "released" not in lock
    assert machines_by_id(dynamodb, table_names) == before
