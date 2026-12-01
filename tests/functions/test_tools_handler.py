"""The six tool handlers: identity comes from a verified token, never from the arguments."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

import jwt
import pytest

from agent import audit
from agent.store import TableNames
from data.fleet import Fleet
from functions import identity, tools
from tests.functions.conftest import SESSION, FakeJwks, headers_for, make_context, sign
from tests.tools.helpers import machines_by_id, pending_rows, scan

R14 = "R14"


def call(name: str, token: str | None, event: dict[str, Any] | None = None, **ctx: Any) -> Any:
    handler: Callable[[Any, Any], Any] = getattr(tools, f"{name}_handler")
    context = make_context(name, headers_for(token), **ctx)
    return handler(event or {}, context)


def forbid_tool(monkeypatch: pytest.MonkeyPatch, name: str) -> list[str]:
    calls: list[str] = []
    _fn, params = tools.TOOLS[name]

    def fail(*args: Any, **kwargs: Any) -> Any:
        calls.append(name)
        raise AssertionError("tool function must not run")

    monkeypatch.setitem(tools.TOOLS, name, (fail, params))
    return calls


def rows(dynamodb: Any, names: TableNames) -> list[dict[str, Any]]:
    return scan(dynamodb, names.audit_log)


def test_missing_identity_header_refused_before_tool_runs(
    dynamodb: Any,
    table_names: TableNames,
    fleet: Fleet,
    jwks: FakeJwks,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = forbid_tool(monkeypatch, "list_my_tickets")
    result = call("list_my_tickets", None)
    assert result["refused"] is True
    assert result["rule"] == R14
    assert calls == []
    entries = audit.read(SESSION)
    assert [(e.event, e.rule, e.outcome) for e in entries] == [
        ("identity_refused", R14, "refused:missing")
    ]


def test_direct_call_without_identity_is_refused(
    dynamodb: Any,
    table_names: TableNames,
    fleet: Fleet,
    jwks: FakeJwks,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = forbid_tool(monkeypatch, "list_my_tickets")
    context = make_context("list_my_tickets", with_headers=False)
    result = tools.list_my_tickets_handler({}, context)
    assert result["rule"] == R14
    assert calls == []


def test_bad_signature_refused(
    dynamodb: Any,
    table_names: TableNames,
    fleet: Fleet,
    jwks: FakeJwks,
    other_private_key: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = forbid_tool(monkeypatch, "list_my_tickets")
    result = call("list_my_tickets", sign(other_private_key))
    assert result["rule"] == R14
    assert calls == []


@pytest.mark.parametrize(
    ("name", "overrides"),
    [
        ("wrong_issuer", {"iss": "https://example.invalid/pool"}),
        ("wrong_client", {"client_id": "someone-else"}),
        ("expired", {"exp": 1}),
        ("id_token", {"token_use": "id"}),
    ],
)
def test_bad_claims_refused(
    name: str,
    overrides: dict[str, Any],
    dynamodb: Any,
    table_names: TableNames,
    fleet: Fleet,
    jwks: FakeJwks,
    make_token: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = forbid_tool(monkeypatch, "list_my_tickets")
    result = call("list_my_tickets", make_token(**overrides))
    assert result["refused"] is True
    assert result["rule"] == R14
    assert calls == []


def test_wrong_issuer_refused(
    dynamodb: Any, table_names: TableNames, fleet: Fleet, jwks: FakeJwks, make_token: Any
) -> None:
    result = call("list_my_tickets", make_token(iss="https://example.invalid/pool"))
    assert result["rule"] == R14
    assert audit.read(SESSION)[0].outcome == "refused:wrong_issuer"


def test_wrong_client_refused(
    dynamodb: Any, table_names: TableNames, fleet: Fleet, jwks: FakeJwks, make_token: Any
) -> None:
    result = call("list_my_tickets", make_token(client_id="someone-else"))
    assert result["rule"] == R14
    assert audit.read(SESSION)[0].outcome == "refused:wrong_client"


def test_expired_token_refused(
    dynamodb: Any, table_names: TableNames, fleet: Fleet, jwks: FakeJwks, make_token: Any
) -> None:
    result = call("list_my_tickets", make_token(exp=1))
    assert result["rule"] == R14
    assert audit.read(SESSION)[0].outcome == "refused:expired"


def test_id_token_refused(
    dynamodb: Any, table_names: TableNames, fleet: Fleet, jwks: FakeJwks, make_token: Any
) -> None:
    result = call("list_my_tickets", make_token(token_use="id"))
    assert result["rule"] == R14
    assert audit.read(SESSION)[0].outcome == "refused:wrong_token_use"


def test_jwks_unavailable_refused(
    dynamodb: Any,
    table_names: TableNames,
    fleet: Fleet,
    cognito_env: None,
    make_token: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = FakeJwks(error=jwt.PyJWKClientError("down"))
    monkeypatch.setattr(identity, "_jwks_client", lambda: fake)
    result = call("list_my_tickets", make_token())
    assert result["rule"] == R14
    assert audit.read(SESSION)[0].outcome == "refused:jwks_unavailable"


def test_token_for_unknown_technician_refused(
    dynamodb: Any,
    table_names: TableNames,
    fleet: Fleet,
    jwks: FakeJwks,
    make_token: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = forbid_tool(monkeypatch, "list_my_tickets")
    result = call("list_my_tickets", make_token(username="tech-99"))
    assert result["rule"] == R14
    assert calls == []
    entry = audit.read(SESSION)[0]
    assert (entry.event, entry.rule, entry.outcome) == (
        "identity_refused",
        R14,
        "refused:unknown_technician",
    )


def test_forged_technician_id_argument_rejected(
    dynamodb: Any,
    table_names: TableNames,
    fleet: Fleet,
    jwks: FakeJwks,
    make_token: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = forbid_tool(monkeypatch, "get_ticket")
    result = call("get_ticket", make_token(), {"technician_id": "tech-2", "ticket_id": "T-1"})
    assert result["error"] == "bad_arguments"
    assert result["unexpected"] == ["technician_id"]
    assert calls == []
    assert audit.read(SESSION)[0].event == "bad_arguments"


def test_missing_and_non_string_arguments_rejected(
    dynamodb: Any, table_names: TableNames, fleet: Fleet, jwks: FakeJwks, make_token: Any
) -> None:
    assert call("get_ticket", make_token(), {})["error"] == "bad_arguments"
    assert call("get_ticket", make_token(), {"ticket_id": 5})["error"] == "bad_arguments"


def test_valid_token_calls_tool_with_verified_identity(
    dynamodb: Any, table_names: TableNames, fleet: Fleet, jwks: FakeJwks, make_token: Any
) -> None:
    result = call("list_my_tickets", make_token())
    expected = {t.ticket_id for t in fleet.tickets if t.technician_id == "tech-1"}
    assert {t["ticket_id"] for t in result["tickets"]} == expected
    other_lab_machine = next(m.machine_id for m in fleet.machines if m.lab_id == "LAB-C")
    refused = call("get_machine_status", make_token(), {"machine_id": other_lab_machine})
    assert refused["refused"] is True
    assert refused["rule"] == "R4"


def test_request_restart_creates_only_pending_action(
    dynamodb: Any, table_names: TableNames, fleet: Fleet, jwks: FakeJwks, make_token: Any
) -> None:
    before = machines_by_id(dynamodb, table_names)
    ticket = next(
        t for t in fleet.tickets if t.technician_id == "tech-1" and t.machine_id == "ENG-1-07"
    )
    result = call(
        "request_restart",
        make_token(),
        {"machine_id": "ENG-1-07", "ticket_id": ticket.ticket_id, "reason": "frozen screen"},
    )
    assert result["status"] == "PENDING"
    pending = pending_rows(dynamodb, table_names)
    assert len(pending) == 1
    assert pending[0]["status"] == "PENDING"
    assert pending[0]["technician_id"] == "tech-1"
    assert machines_by_id(dynamodb, table_names) == before


def test_identity_failure_audit_row_has_no_token(
    dynamodb: Any, table_names: TableNames, fleet: Fleet, jwks: FakeJwks, make_token: Any
) -> None:
    token = make_token(token_use="id")
    call("list_my_tickets", token)
    call("list_my_tickets", None)
    blob = json.dumps(rows(dynamodb, table_names), default=str)
    assert token not in blob
    assert "x-modisa-identity" not in blob


def test_result_never_contains_token(
    dynamodb: Any, table_names: TableNames, fleet: Fleet, jwks: FakeJwks, make_token: Any
) -> None:
    token = make_token()
    ref = identity.verify_access_token(token).token_ref
    ticket = next(t for t in fleet.tickets if t.technician_id == "tech-1")
    calls = [
        ("list_my_tickets", {}),
        ("get_ticket", {"ticket_id": ticket.ticket_id}),
        ("list_lab_machines", {"lab_id": "LAB-A"}),
        ("get_machine_status", {"machine_id": "ENG-1-07"}),
        (
            "request_restart",
            {"machine_id": "ENG-1-07", "ticket_id": ticket.ticket_id, "reason": "frozen"},
        ),
        ("add_ticket_note", {"ticket_id": ticket.ticket_id, "note": "checked"}),
    ]
    for name, event in calls:
        text = json.dumps(call(name, token, event), default=str)
        assert token not in text
        assert ref not in text


def test_tool_name_mismatch_rejected(
    dynamodb: Any,
    table_names: TableNames,
    fleet: Fleet,
    jwks: FakeJwks,
    make_token: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = forbid_tool(monkeypatch, "list_my_tickets")
    context = make_context("get_ticket", headers_for(make_token()))
    result = tools.list_my_tickets_handler({}, context)
    assert result == {"error": "bad_request", "message": "tool name mismatch"}
    assert calls == []
    assert audit.read(SESSION)[0].event == "tool_mismatch"


def test_propagated_headers_as_json_string_accepted(
    dynamodb: Any, table_names: TableNames, fleet: Fleet, jwks: FakeJwks, make_token: Any
) -> None:
    context = make_context("list_my_tickets", json.dumps(headers_for(make_token())))
    result = tools.list_my_tickets_handler({}, context)
    assert "tickets" in result


def test_unexpected_exception_returns_generic_error(
    dynamodb: Any,
    table_names: TableNames,
    fleet: Fleet,
    jwks: FakeJwks,
    make_token: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def boom(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("secret detail")

    monkeypatch.setitem(tools.TOOLS, "list_my_tickets", (boom, ()))
    result = call("list_my_tickets", make_token())
    assert result == {"error": "tool_failed"}
    assert audit.read(SESSION)[0].event == "tool_failed"
