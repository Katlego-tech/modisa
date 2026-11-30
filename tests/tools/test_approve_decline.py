"""Approve and decline: the only path that changes a machine, and not a model tool."""

from datetime import timedelta
from typing import Any

from agent import audit
from agent.approval import approve_action, decline_action
from agent.store import TableNames
from agent.tools import MODEL_TOOL_NAMES, MODEL_TOOLS
from agent.tools.actions import add_ticket_note, request_restart
from agent.tools.lookups import get_ticket
from data.fleet import Fleet
from functions.approve import approve_handler, decline_handler
from tests.tools.helpers import NOW, SESSION, TECH_1, TECH_2, machines_by_id, scan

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
    assert all(row["status"] == "PENDING" for row in scan(dynamodb, table_names.pending_actions))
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
