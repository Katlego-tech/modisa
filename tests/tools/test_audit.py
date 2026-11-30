"""The audit log: append-only, ordered within a session, sessions kept apart."""

from itertools import pairwise
from typing import Any

from agent import audit
from agent.store import TableNames


def test_audit_entries_ordered_within_session(dynamodb: Any, table_names: TableNames):
    written = [
        audit.write("sess-a", "tool_call", "get_ticket", None, "ok"),
        audit.write("sess-a", "tool_call", "request_restart", "R2", "refused"),
        audit.write("sess-a", "tool_call", "get_machine_status", None, "ok"),
    ]
    entries = audit.read("sess-a")
    assert [e.tool for e in entries] == ["get_ticket", "request_restart", "get_machine_status"]
    assert [e.ts_seq for e in entries] == [e.ts_seq for e in written]
    sort_keys = [e.ts_seq for e in entries]
    assert all(a < b for a, b in pairwise(sort_keys))
    raw = dynamodb.Table(table_names.audit_log).scan()["Items"]
    assert sorted(item["ts#seq"] for item in raw) == sort_keys


def test_audit_entry_fields(dynamodb: Any, table_names: TableNames):
    entry = audit.write("sess-b", "tool_call", "request_restart", "R4", "refused")
    assert entry.session_id == "sess-b"
    assert entry.event == "tool_call"
    assert entry.tool == "request_restart"
    assert entry.rule == "R4"
    assert entry.outcome == "refused"
    [stored] = audit.read("sess-b")
    assert stored == entry
    assert entry.audit_id == f"sess-b#{entry.ts_seq}"


def test_audit_sessions_are_separate(dynamodb: Any, table_names: TableNames):
    audit.write("sess-a", "tool_call", "get_ticket", None, "ok")
    audit.write("sess-a", "tool_call", "list_my_tickets", None, "ok")
    audit.write("sess-b", "tool_call", "list_lab_machines", "R4", "refused")
    session_a = audit.read("sess-a")
    session_b = audit.read("sess-b")
    assert {e.session_id for e in session_a} == {"sess-a"}
    assert [e.tool for e in session_b] == ["list_lab_machines"]
    assert len(session_a) == 2
    assert audit.read("sess-c") == []
