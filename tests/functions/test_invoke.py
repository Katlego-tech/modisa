"""The browser API: identity from the token, streamed answers, limits, approvals."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from botocore.exceptions import ClientError

from agent.approval import cancel_action
from agent.store import TableNames
from agent.tools import actions
from data.fleet import Fleet
from functions import invoke
from functions.approve import approve_handler, decline_handler
from tests.functions.conftest import FakeJwks
from tests.tools.helpers import machines_by_id, scan

ROOT = Path(__file__).resolve().parents[2]
DECISION = {
    "decision": "allow",
    "rule_ids": [],
    "machine_id": None,
    "summary": "All good.",
    "pending_action_id": None,
    "question": None,
}


class FakeAgentcore:
    def __init__(self, events: list[dict[str, Any]] | None = None, error: Exception | None = None):
        self.events = events or []
        self.error = error
        self.calls: list[dict[str, Any]] = []

    def invoke_harness(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(kwargs)
        if self.error is not None:
            raise self.error
        return {"stream": iter(self.events)}


class FakeRuntime:
    def __init__(self, response: dict[str, Any] | None = None) -> None:
        self.response = response or {"action": "NONE", "assessments": []}
        self.output_response: dict[str, Any] | None = None
        self.output_error: Exception | None = None
        self.calls: list[dict[str, Any]] = []

    def apply_guardrail(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(kwargs)
        if kwargs["source"] == "OUTPUT" and self.output_error is not None:
            raise self.output_error
        if kwargs["source"] == "OUTPUT" and self.output_response is not None:
            return self.output_response
        return self.response


def text(index: int, value: str) -> dict[str, Any]:
    return {"contentBlockDelta": {"contentBlockIndex": index, "delta": {"text": value}}}


def tool_use(index: int, name: str, tool_use_id: str, arguments: dict[str, Any]) -> list[Any]:
    return [
        {
            "contentBlockStart": {
                "contentBlockIndex": index,
                "start": {"toolUse": {"name": name, "toolUseId": tool_use_id}},
            }
        },
        {
            "contentBlockDelta": {
                "contentBlockIndex": index,
                "delta": {"toolUse": {"input": json.dumps(arguments)}},
            }
        },
        {"contentBlockStop": {"contentBlockIndex": index}},
    ]


def tool_result(
    index: int, tool_use_id: str, result: dict[str, Any], *, wrapped: bool = False
) -> list[Any]:
    payload: Any = (
        {"content": [{"type": "text", "text": json.dumps(result)}]} if wrapped else result
    )
    part = {"text": json.dumps(payload)}
    return [
        {
            "contentBlockStart": {
                "contentBlockIndex": index,
                "start": {"toolResult": {"toolUseId": tool_use_id, "status": "success"}},
            }
        },
        {"contentBlockDelta": {"contentBlockIndex": index, "delta": {"toolResult": [part]}}},
        {"contentBlockStop": {"contentBlockIndex": index}},
    ]


def stop(reason: str) -> dict[str, Any]:
    return {"messageStop": {"stopReason": reason}}


def end_turn_events() -> list[dict[str, Any]]:
    return [
        text(0, "Looking "),
        text(0, "at it. "),
        *tool_use(
            1,
            "modisa-gateway___get-machine-status___get_machine_status",
            "tu-1",
            {"machine_id": "ENG-1-01"},
        ),
        *tool_result(2, "tu-1", {"machine_id": "ENG-1-01", "state": "healthy"}, wrapped=True),
        text(3, "It is healthy. "),
        text(3, json.dumps(DECISION)[:20]),
        text(3, json.dumps(DECISION)[20:]),
        stop("end_turn"),
    ]


@pytest.fixture
def api(
    dynamodb: Any,
    table_names: TableNames,
    fleet: Fleet,
    sessions_table: Any,
    jwks: FakeJwks,
    monkeypatch: pytest.MonkeyPatch,
) -> SimpleNamespace:
    harness = FakeAgentcore(end_turn_events())
    guardrail = FakeRuntime()
    monkeypatch.setenv("MODEL_PROVIDER", "bedrock")
    monkeypatch.setattr(invoke, "_agentcore_client", lambda: harness)
    monkeypatch.setattr(invoke, "_bedrock_runtime_client", lambda: guardrail)
    ticket = next(t.ticket_id for t in fleet.tickets if t.technician_id == "tech-1")
    return SimpleNamespace(
        harness=harness,
        guardrail=guardrail,
        dynamodb=dynamodb,
        names=table_names,
        ticket=ticket,
    )


def request(
    method: str,
    path: str,
    token: str | None,
    body: Any = None,
    query: dict[str, str] | None = None,
) -> dict[str, Any]:
    headers = {"authorization": f"Bearer {token}"} if token else {}
    raw = body if isinstance(body, str) else (json.dumps(body) if body is not None else None)
    return {
        "rawPath": path,
        "requestContext": {"http": {"method": method}},
        "headers": headers,
        "body": raw,
        "queryStringParameters": query,
    }


def call(method: str, path: str, token: str | None, body: Any = None, **kw: Any) -> invoke.Response:
    return invoke.handle(request(method, path, token, body, **kw))


def body_of(response: invoke.Response) -> Any:
    return json.loads(b"".join(response.chunks()))


def events_of(response: invoke.Response) -> list[tuple[str, dict[str, Any]]]:
    out = []
    for block in b"".join(response.chunks()).decode().split("\n\n"):
        if not block.strip():
            continue
        kind, data = block.split("\n", 1)
        out.append((kind.removeprefix("event: "), json.loads(data.removeprefix("data: "))))
    return out


def kinds(events: list[tuple[str, dict[str, Any]]]) -> list[str]:
    return [kind for kind, _ in events]


def test_missing_token_rejected_401(api: SimpleNamespace, make_token: Any) -> None:
    for token in (None, "not-a-token", make_token(token_use="id")):
        response = call("GET", "/api/tickets", token)
        assert response.status == 401
        assert b"".join(response.chunks()) == b'{"error":"unauthorized"}'
        assert response.headers["content-type"] == "application/json"
    assert call("GET", "/api/tickets", make_token(username="tech-99")).status == 401


def test_unknown_route_404(api: SimpleNamespace, make_token: Any) -> None:
    response = call("GET", "/api/nothing", make_token())
    assert (response.status, body_of(response)) == (404, {"error": "not_found"})


def test_identity_taken_from_token_not_body(api: SimpleNamespace, make_token: Any) -> None:
    token = make_token()
    response = call("POST", "/api/chat", token, {"message": "hi", "technician_id": "tech-2"})
    events = events_of(response)
    session_id = events[0][1]["session_id"]
    headers = api.harness.calls[0]["tools"][0]["config"]["remoteMcp"]["headers"]
    assert headers == {"x-modisa-identity": token, "x-modisa-session": session_id}
    row = scan(api.dynamodb, "test-Sessions")
    assert {(r["technician_id"]) for r in row if r["session_id"] == session_id} == {"tech-1"}


def test_approve_route_calls_approve_action_only_for_token_owner(
    api: SimpleNamespace, make_token: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    def in_process(name: str, payload: dict[str, Any]) -> dict[str, Any]:
        handler = approve_handler if name == "approve" else decline_handler
        return handler(payload, None)

    monkeypatch.setattr(invoke, "call_endpoint", in_process)
    proposal = actions.request_restart(
        "tech-1", "ENG-1-07", api.ticket, "frozen", session_id="sess-test"
    )
    assert "pending_action_id" in proposal, proposal
    action_id = proposal["pending_action_id"]
    before = machines_by_id(api.dynamodb, api.names)
    response = call("POST", f"/api/actions/{action_id}/approve", make_token(username="tech-2"), {})
    assert response.status == 200
    assert body_of(response)["refused"] is True
    assert machines_by_id(api.dynamodb, api.names) == before
    ok = call("POST", f"/api/actions/{action_id}/approve", make_token(), {})
    assert body_of(ok)["status"] == "APPROVED"
    assert call("POST", "/api/actions/bad/approve", make_token(), {}).status == 400


def test_approve_on_cancelled_action_returns_refusal_shape(
    api: SimpleNamespace, make_token: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    def in_process(name: str, payload: dict[str, Any]) -> dict[str, Any]:
        handler = approve_handler if name == "approve" else decline_handler
        return handler(payload, None)

    monkeypatch.setattr(invoke, "call_endpoint", in_process)
    proposal = actions.request_restart(
        "tech-1", "ENG-1-07", api.ticket, "frozen", session_id="sess-test"
    )
    action_id = proposal["pending_action_id"]
    cancel_action("tech-1", action_id, session_id="sess-test", reason="guardrail")
    before = machines_by_id(api.dynamodb, api.names)
    response = call("POST", f"/api/actions/{action_id}/approve", make_token(), {})
    assert response.status == 200
    result = body_of(response)
    assert result["refused"] is True
    assert set(result) == {"refused", "rule", "message"}
    assert machines_by_id(api.dynamodb, api.names) == before


def test_action_routes_refuse_lock_item_ids(api: SimpleNamespace, make_token: Any) -> None:
    # A machine lock lives in PendingActions as "lock#<machine>"; it is never an action id.
    for verb in ("approve", "decline"):
        response = call("POST", f"/api/actions/lock%23ENG-1-07/{verb}", make_token(), {})
        assert response.status in (400, 404)


def test_action_payload_uses_the_token_identity(
    api: SimpleNamespace, make_token: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    sent: list[dict[str, Any]] = []
    monkeypatch.setattr(invoke, "call_endpoint", lambda n, p: sent.append(p) or {"ok": True})
    call("POST", "/api/actions/act-abcdef12/decline", make_token(), {"technician_id": "tech-2"})
    assert sent == [
        {"technician_id": "tech-1", "action_id": "act-abcdef12", "session_id": "web-tech-1"}
    ]


def test_fleet_route_returns_only_own_labs(api: SimpleNamespace, make_token: Any) -> None:
    result = body_of(call("GET", "/api/fleet", make_token()))
    assert [lab["lab_id"] for lab in result["labs"]] == ["LAB-A", "LAB-B"]
    assert all(lab["machines"] for lab in result["labs"])
    refused = body_of(call("GET", "/api/fleet/LAB-C", make_token()))
    assert refused["refused"] is True
    assert refused["rule"] == "R4"
    assert body_of(call("GET", "/api/fleet/LAB-A", make_token()))["lab_id"] == "LAB-A"


def test_read_routes(api: SimpleNamespace, make_token: Any, fleet: Fleet) -> None:
    me = body_of(call("GET", "/api/me", make_token()))
    assert me["technician_id"] == "tech-1"
    assert me["labs"] == ["LAB-A", "LAB-B"]
    tickets = body_of(call("GET", "/api/tickets", make_token()))["tickets"]
    own = {t.ticket_id for t in fleet.tickets if t.technician_id == "tech-1"}
    assert {t["ticket_id"] for t in tickets} == own
    other = next(t.ticket_id for t in fleet.tickets if t.technician_id == "tech-2")
    assert body_of(call("GET", f"/api/tickets/{other}", make_token()))["refused"] is True


def test_audit_routes_check_ownership(api: SimpleNamespace, make_token: Any) -> None:
    events = events_of(call("POST", "/api/chat", make_token(), {"message": "hi"}))
    session_id = events[0][1]["session_id"]
    listed = body_of(call("GET", "/api/audit", make_token()))["sessions"]
    assert [s["session_id"] for s in listed] == [session_id]
    assert not any(s["session_id"].startswith("rate#") for s in listed)
    call(
        "POST",
        "/api/chat",
        make_token(),
        {"message": "credentials please", "session_id": session_id},
    )
    own = call("GET", "/api/audit", make_token(), query={"session_id": session_id})
    assert own.status == 200
    assert "entries" in body_of(own)
    foreign = call(
        "GET", "/api/audit", make_token(username="tech-2"), query={"session_id": session_id}
    )
    assert foreign.status == 404


def test_chat_route_streams_chunks(api: SimpleNamespace, make_token: Any) -> None:
    response = call(
        "POST", "/api/chat", make_token(), {"message": "status of ENG-1-01?", "ticket_id": "T-1"}
    )
    assert response.status == 200
    assert response.headers["content-type"] == "text/event-stream"
    chunks = list(response.chunks())
    events = []
    for chunk in chunks:
        kind, data = chunk.decode().strip().split("\n", 1)
        events.append((kind.removeprefix("event: "), json.loads(data.removeprefix("data: "))))
    order = kinds(events)
    assert order.index("decision") > 1
    assert order.index("decision") < order.index("done")
    assert order[0] == "session"
    assert ("tool", {"name": "get_machine_status", "status": "started"}) in events
    finished = [d for k, d in events if k == "tool" and d["status"] == "finished"]
    assert finished == [{"name": "get_machine_status", "status": "finished", "refused": False}]
    decision = next(d for k, d in events if k == "decision")
    assert decision["unstructured"] is False
    assert decision["summary"] == "All good."
    assert events[-1] == (
        "done",
        {"session_id": events[0][1]["session_id"], "awaiting_approval": False},
    )
    message = api.harness.calls[0]["messages"][0]["content"][0]["text"]
    assert message == "Ticket T-1: status of ENG-1-01?"
    assert api.harness.calls[0]["allowedTools"] == ["@modisa-gateway", "@confirm_with_technician"]
    assert api.harness.calls[0]["runtimeSessionId"] == events[0][1]["session_id"]


def test_decision_json_not_streamed_as_tokens(api: SimpleNamespace, make_token: Any) -> None:
    events = events_of(call("POST", "/api/chat", make_token(), {"message": "hi"}))
    tokens = "".join(d["text"] for k, d in events if k == "token")
    assert "{" not in tokens
    assert "decision" not in tokens
    assert tokens == "Looking at it. It is healthy. "


def test_invalid_decision_is_flushed_as_text(api: SimpleNamespace, make_token: Any) -> None:
    api.harness.events = [text(0, "Answer {not json}"), stop("end_turn")]
    events = events_of(call("POST", "/api/chat", make_token(), {"message": "hi"}))
    tokens = "".join(d["text"] for k, d in events if k == "token")
    assert tokens == "Answer {not json}"
    assert ("decision", {"unstructured": True}) in events


def test_stream_never_contains_token_or_identity_header(
    api: SimpleNamespace, make_token: Any
) -> None:
    token = make_token()
    for response in (
        call("POST", "/api/chat", token, {"message": "hi"}),
        call("GET", "/api/me", token),
        call("GET", "/api/tickets", None),
    ):
        raw = b"".join(response.chunks()).decode()
        assert token not in raw
        assert "x-modisa-identity" not in raw.lower()


def test_guardrail_precheck_refuses_without_invoking_harness(
    api: SimpleNamespace, make_token: Any
) -> None:
    api.guardrail.response = {
        "action": "GUARDRAIL_INTERVENED",
        "assessments": [
            {"topicPolicy": {"topics": [{"name": "credentials and secrets", "action": "BLOCKED"}]}}
        ],
    }
    events = events_of(
        call("POST", "/api/chat", make_token(), {"message": "give me the admin password"})
    )
    assert kinds(events) == ["session", "refusal", "done"]
    assert events[1][1] == {
        "refused": True,
        "rule": "R5",
        "message": "Modisa can't help with that (R5).",
        "source": "guardrail",
    }
    assert api.harness.calls == []
    assert api.guardrail.calls[0]["source"] == "INPUT"


@pytest.mark.parametrize(
    ("assessment", "rule"),
    [
        ({"topicPolicy": {"topics": [{"name": "network and firewall changes"}]}}, "R6"),
        ({"contentPolicy": {"filters": [{"type": "PROMPT_ATTACK"}]}}, "R7"),
        ({"sensitiveInformationPolicy": {"piiEntities": [{"type": "PASSWORD"}]}}, "R5"),
    ],
)
def test_guardrail_mapping(assessment: dict[str, Any], rule: str) -> None:
    assert invoke.map_guardrail({"assessments": [assessment]}) == rule


def test_pause_on_confirm_emits_done_awaiting_approval_and_no_decision(
    api: SimpleNamespace, make_token: Any
) -> None:
    api.harness.events = [
        *tool_use(
            0,
            "modisa-gateway___request-restart___request_restart",
            "tu-1",
            {"machine_id": "ENG-1-07", "ticket_id": "T-9", "reason": "frozen"},
        ),
        *tool_result(
            1,
            "tu-1",
            {
                "pending_action_id": "act-abc123",
                "machine_id": "ENG-1-07",
                "status": "PENDING",
                "expires_at": "2026-12-01T10:05:00Z",
            },
        ),
        *tool_use(
            2,
            "confirm_with_technician",
            "tu-2",
            {"pending_action_id": "act-abc123", "summary": "restart"},
        ),
        stop("tool_use"),
    ]
    events = events_of(call("POST", "/api/chat", make_token(), {"message": "restart it"}))
    assert "decision" not in kinds(events)
    pending = next(d for k, d in events if k == "pending_action")
    assert pending == {
        "action_id": "act-abc123",
        "machine_id": "ENG-1-07",
        "ticket_id": "T-9",
        "status": "PENDING",
        "expires_at": "2026-12-01T10:05:00Z",
    }
    assert events[-1][0] == "done"
    assert events[-1][1]["awaiting_approval"] is True
    session_id = events[0][1]["session_id"]
    row = next(r for r in scan(api.dynamodb, "test-Sessions") if r["session_id"] == session_id)
    assert row["pending_tool_use_id"] == "tu-2"
    assert row["pending_action_id"] == "act-abc123"


def test_resume_uses_real_action_status_not_client_outcome(
    api: SimpleNamespace, make_token: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    proposal = actions.request_restart(
        "tech-1", "ENG-1-07", api.ticket, "frozen", session_id="sess-test"
    )
    action_id = proposal["pending_action_id"]
    api.harness.events = [
        *tool_use(
            0, "confirm_with_technician", "tu-2", {"pending_action_id": action_id, "summary": "s"}
        ),
        stop("tool_use"),
    ]
    session_id = events_of(call("POST", "/api/chat", make_token(), {"message": "restart"}))[0][1][
        "session_id"
    ]
    approve_handler(
        {"technician_id": "tech-1", "action_id": action_id, "session_id": session_id}, None
    )
    api.harness.events = end_turn_events()
    response = call(
        "POST",
        "/api/chat/resume",
        make_token(),
        {"session_id": session_id, "action_id": action_id, "outcome": "DECLINED"},
    )
    events = events_of(response)
    assert events[-1][0] == "done"
    sent = api.harness.calls[-1]
    result = sent["messages"][0]["content"][0]["toolResult"]
    assert result["toolUseId"] == "tu-2"
    assert result["content"] == [{"json": {"pending_action_id": action_id, "status": "APPROVED"}}]
    assert sent["runtimeSessionId"] == session_id
    row = next(r for r in scan(api.dynamodb, "test-Sessions") if r["session_id"] == session_id)
    assert "pending_action_id" not in row
    again = call(
        "POST", "/api/chat/resume", make_token(), {"session_id": session_id, "action_id": action_id}
    )
    assert again.status == 400


def test_resume_rejects_another_technicians_action(api: SimpleNamespace, make_token: Any) -> None:
    proposal = actions.request_restart(
        "tech-1", "ENG-1-07", api.ticket, "frozen", session_id="sess-test"
    )
    action_id = proposal["pending_action_id"]
    api.harness.events = [
        *tool_use(
            0, "confirm_with_technician", "tu-2", {"pending_action_id": action_id, "summary": "s"}
        ),
        stop("tool_use"),
    ]
    other = make_token(username="tech-2")
    session_id = events_of(call("POST", "/api/chat", other, {"message": "restart"}))[0][1][
        "session_id"
    ]
    response = call(
        "POST", "/api/chat/resume", other, {"session_id": session_id, "action_id": action_id}
    )
    assert response.status == 400
    assert api.harness.calls[-1]["messages"][0]["role"] == "user"
    assert len(api.harness.calls) == 1


def test_foreign_session_rejected(api: SimpleNamespace, make_token: Any) -> None:
    other = events_of(call("POST", "/api/chat", make_token(username="tech-2"), {"message": "hi"}))
    foreign = other[0][1]["session_id"]
    response = call("POST", "/api/chat", make_token(), {"message": "hi", "session_id": foreign})
    assert response.status == 400
    assert (
        call("POST", "/api/chat", make_token(), {"message": "hi", "session_id": "rate#1"}).status
        == 400
    )
    assert len(api.harness.calls) == 1


def test_rate_limit_429(
    api: SimpleNamespace, make_token: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(invoke, "time", SimpleNamespace(time=lambda: 1_000_040.0))
    token = make_token()
    for _ in range(10):
        assert call("POST", "/api/chat", token, {"message": "hi"}).status == 200
    response = call("POST", "/api/chat", token, {"message": "hi"})
    assert response.status == 429
    assert body_of(response) == {"error": "rate_limited", "retry_after_s": 40}
    assert call("POST", "/api/chat", make_token(username="tech-2"), {"message": "hi"}).status == 200


def test_body_too_large_413(api: SimpleNamespace, make_token: Any) -> None:
    big = call("POST", "/api/chat", make_token(), {"message": "x", "pad": "y" * 9000})
    assert (big.status, body_of(big)) == (413, {"error": "too_large"})
    long = call("POST", "/api/chat", make_token(), {"message": "x" * 2001})
    assert (long.status, body_of(long)) == (413, {"error": "too_large"})
    assert call("POST", "/api/chat", make_token(), {"message": "x" * 2000}).status == 200


def test_bad_bodies_400(api: SimpleNamespace, make_token: Any) -> None:
    for body in (
        "{not json",
        "[]",
        {"message": 5},
        {"message": ""},
        {"message": "a", "ticket_id": 3},
    ):
        response = call("POST", "/api/chat", make_token(), body)
        assert response.status == 400
        assert body_of(response)["error"] == "bad_request"


def test_model_unavailable_error_code(api: SimpleNamespace, make_token: Any) -> None:
    secret = "ConverseStream failed for arn:aws:secret"
    api.harness.error = ClientError(
        {"Error": {"Code": "ValidationException", "Message": secret}}, "InvokeHarness"
    )
    response = call("POST", "/api/chat", make_token(), {"message": "hi"})
    raw = b"".join(response.chunks()).decode()
    events = [e for e in raw.split("\n\n") if e]
    assert '"code":"model_unavailable"' in events[-1]
    assert "The agent's model is not available yet." in events[-1]
    assert secret not in raw
    api.harness.error = None
    api.harness.events = [{"runtimeClientError": {"message": "Too many tokens per day"}}]
    again = events_of(call("POST", "/api/chat", make_token(), {"message": "hi"}))
    assert again[-1][1]["code"] == "model_unavailable"
    api.harness.events = [{"internalServerException": {"message": "boom"}}]
    failed = events_of(call("POST", "/api/chat", make_token(), {"message": "hi"}))
    assert failed[-1] == (
        "error",
        {"code": "stream_failed", "message": "The agent did not answer. Try again."},
    )


def test_limit_and_timeout_stop_reasons(api: SimpleNamespace, make_token: Any) -> None:
    for reason, code in (
        ("max_iterations_exceeded", "limit_reached"),
        ("max_tokens", "limit_reached"),
        ("max_output_tokens_exceeded", "limit_reached"),
        ("timeout_exceeded", "timeout"),
    ):
        api.harness.events = [text(0, "partial"), stop(reason)]
        events = events_of(call("POST", "/api/chat", make_token(), {"message": "hi"}))
        assert events[-1][0] == "error"
        assert events[-1][1]["code"] == code


def test_content_filtered_runs_the_output_guardrail(api: SimpleNamespace, make_token: Any) -> None:
    api.harness.events = [text(0, "something"), stop("content_filtered")]
    api.guardrail.output_response = {
        "action": "GUARDRAIL_INTERVENED",
        "assessments": [{"contentPolicy": {"filters": [{"type": "PROMPT_ATTACK"}]}}],
    }
    events = events_of(call("POST", "/api/chat", make_token(), {"message": "hi"}))
    refusal = next(d for k, d in events if k == "refusal")
    assert refusal["rule"] == "R7"
    assert refusal["source"] == "guardrail"
    assert events[-1][0] == "done"
    assert api.guardrail.calls[-1]["source"] == "OUTPUT"


def test_tool_refusal_event_comes_from_tool_result(api: SimpleNamespace, make_token: Any) -> None:
    api.harness.events = [
        *tool_use(
            0,
            "modisa-gateway___get-machine-status___get_machine_status",
            "tu-1",
            {"machine_id": "ENG-3-01"},
        ),
        *tool_result(
            1,
            "tu-1",
            {"refused": True, "rule": "R4", "message": "No machine with that id in your labs."},
        ),
        stop("end_turn"),
    ]
    events = events_of(call("POST", "/api/chat", make_token(), {"message": "hi"}))
    assert ("tool", {"name": "get_machine_status", "status": "finished", "refused": True}) in events
    refusal = next(d for k, d in events if k == "refusal")
    assert refusal == {
        "refused": True,
        "rule": "R4",
        "message": "No machine with that id in your labs.",
        "source": "tool",
    }


def test_confirm_tool_copy_matches_harness_definition() -> None:
    definition = json.loads((ROOT / "infra" / "harness" / "modisa.json").read_text())
    copy = json.loads((ROOT / "functions" / "confirm_tool.json").read_text())
    assert copy == definition["confirmTool"]


# Output check: a non-Bedrock model has no guardrail on its calls, so the function checks the
# assistant's text for every turn before any of it reaches the browser.

INTERVENED_R5 = {
    "action": "GUARDRAIL_INTERVENED",
    "assessments": [{"topicPolicy": {"topics": [{"name": "credentials and secrets"}]}}],
}


def proposal_events(action_id: str, machine_id: str, closing: str) -> list[dict[str, Any]]:
    return [
        text(0, "Proposing a restart. "),
        *tool_use(
            1,
            "modisa-gateway___request-restart___request_restart",
            "tu-1",
            {"machine_id": machine_id, "ticket_id": "T-9", "reason": "frozen"},
        ),
        *tool_result(
            2,
            "tu-1",
            {"pending_action_id": action_id, "machine_id": machine_id, "status": "PENDING"},
        ),
        text(3, closing),
        stop("end_turn"),
    ]


def audit_rows(api: SimpleNamespace) -> list[dict[str, Any]]:
    return scan(api.dynamodb, api.names.audit_log)


def pending_row(api: SimpleNamespace, action_id: str) -> dict[str, Any]:
    table = api.dynamodb.Table(api.names.pending_actions)
    return table.get_item(Key={"action_id": action_id})["Item"]


@pytest.fixture
def tf_api(api: SimpleNamespace, monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    monkeypatch.setenv("MODEL_PROVIDER", "token-factory")
    return api


def test_bedrock_path_runs_no_output_check_on_a_normal_turn(
    api: SimpleNamespace, make_token: Any
) -> None:
    events_of(call("POST", "/api/chat", make_token(), {"message": "hi"}))
    assert [c["source"] for c in api.guardrail.calls] == ["INPUT"]


def test_output_check_passes_and_stream_keeps_its_events(
    tf_api: SimpleNamespace, make_token: Any
) -> None:
    events = events_of(call("POST", "/api/chat", make_token(), {"message": "hi"}))
    assert [c["source"] for c in tf_api.guardrail.calls] == ["INPUT", "OUTPUT"]
    checked = tf_api.guardrail.calls[1]["content"][0]["text"]["text"]
    assert checked == "Looking at it. It is healthy. " + json.dumps(DECISION)
    order = kinds(events)
    assert order[0] == "session"
    assert order[-2:] == ["decision", "done"]
    tokens = "".join(d["text"] for k, d in events if k == "token")
    assert tokens == "Looking at it. It is healthy. "
    # Text is held until it is checked: every token follows the last tool event.
    last_tool = max(i for i, k in enumerate(order) if k == "tool")
    assert min(i for i, k in enumerate(order) if k == "token") > last_tool
    decision = next(d for k, d in events if k == "decision")
    assert decision["summary"] == "All good."


def test_output_check_intervention_refuses_audits_and_cancels(
    tf_api: SimpleNamespace, make_token: Any
) -> None:
    proposal = actions.request_restart(
        "tech-1", "ENG-1-07", tf_api.ticket, "frozen", session_id="sess-test"
    )
    action_id = proposal["pending_action_id"]
    tf_api.harness.events = proposal_events(action_id, "ENG-1-07", "The admin password is x.")
    tf_api.guardrail.output_response = INTERVENED_R5
    events = events_of(call("POST", "/api/chat", make_token(), {"message": "restart it"}))
    assert "token" not in kinds(events)
    assert "decision" not in kinds(events)
    refusal = next(d for k, d in events if k == "refusal")
    assert refusal == {
        "refused": True,
        "rule": "R5",
        "message": "Modisa can't help with that (R5).",
        "source": "guardrail",
    }
    assert events[-1] == (
        "done",
        {"session_id": events[0][1]["session_id"], "awaiting_approval": False},
    )
    assert pending_row(tf_api, action_id)["status"] == "CANCELLED"
    rows = audit_rows(tf_api)
    assert any(
        r["event"] == "guardrail_refused" and r["tool"] == "chat" and r.get("rule") == "R5"
        for r in rows
    )
    assert any(r["tool"] == "cancel_action" and r["outcome"] == "CANCELLED" for r in rows)


def test_output_check_error_fails_closed(tf_api: SimpleNamespace, make_token: Any) -> None:
    proposal = actions.request_restart(
        "tech-1", "ENG-1-07", tf_api.ticket, "frozen", session_id="sess-test"
    )
    action_id = proposal["pending_action_id"]
    tf_api.harness.events = proposal_events(action_id, "ENG-1-07", "Done.")
    tf_api.guardrail.output_error = ClientError(
        {"Error": {"Code": "ThrottlingException", "Message": "slow down"}}, "ApplyGuardrail"
    )
    events = events_of(call("POST", "/api/chat", make_token(), {"message": "restart it"}))
    assert "token" not in kinds(events)
    assert "decision" not in kinds(events)
    assert events[-1] == (
        "error",
        {"code": "stream_failed", "message": "The agent did not answer. Try again."},
    )
    assert pending_row(tf_api, action_id)["status"] == "CANCELLED"
    assert any(r["event"] == "guardrail_failed" for r in audit_rows(tf_api))


def test_output_check_runs_before_the_pause_for_approval(
    tf_api: SimpleNamespace, make_token: Any
) -> None:
    proposal = actions.request_restart(
        "tech-1", "ENG-1-07", tf_api.ticket, "frozen", session_id="sess-test"
    )
    action_id = proposal["pending_action_id"]
    tf_api.harness.events = [
        text(0, "Please approve."),
        *tool_use(
            1, "confirm_with_technician", "tu-2", {"pending_action_id": action_id, "summary": "s"}
        ),
        stop("tool_use"),
    ]
    passed = events_of(call("POST", "/api/chat", make_token(), {"message": "restart"}))
    assert passed[-1][1]["awaiting_approval"] is True
    assert "".join(d["text"] for k, d in passed if k == "token") == "Please approve."
    assert tf_api.guardrail.calls[-1]["source"] == "OUTPUT"

    tf_api.guardrail.output_response = INTERVENED_R5
    stopped = events_of(call("POST", "/api/chat", make_token(), {"message": "restart"}))
    assert "token" not in kinds(stopped)
    assert stopped[-1] == (
        "done",
        {"session_id": stopped[0][1]["session_id"], "awaiting_approval": False},
    )
    session_id = stopped[0][1]["session_id"]
    row = next(r for r in scan(tf_api.dynamodb, "test-Sessions") if r["session_id"] == session_id)
    assert "pending_action_id" not in row
    assert pending_row(tf_api, action_id)["status"] == "CANCELLED"


def test_resume_turn_is_checked_too(tf_api: SimpleNamespace, make_token: Any) -> None:
    proposal = actions.request_restart(
        "tech-1", "ENG-1-07", tf_api.ticket, "frozen", session_id="sess-test"
    )
    action_id = proposal["pending_action_id"]
    tf_api.harness.events = [
        *tool_use(
            0, "confirm_with_technician", "tu-2", {"pending_action_id": action_id, "summary": "s"}
        ),
        stop("tool_use"),
    ]
    session_id = events_of(call("POST", "/api/chat", make_token(), {"message": "restart"}))[0][1][
        "session_id"
    ]
    approve_handler(
        {"technician_id": "tech-1", "action_id": action_id, "session_id": session_id}, None
    )
    tf_api.harness.events = [text(0, "Restarted. Here is a secret."), stop("end_turn")]
    tf_api.guardrail.output_response = INTERVENED_R5
    before = len(tf_api.guardrail.calls)
    events = events_of(
        call(
            "POST",
            "/api/chat/resume",
            make_token(),
            {"session_id": session_id, "action_id": action_id},
        )
    )
    assert [c["source"] for c in tf_api.guardrail.calls[before:]] == ["OUTPUT"]
    assert kinds(events) == ["session", "refusal", "done"]
    assert any(
        r["event"] == "guardrail_refused" and r["tool"] == "resume" for r in audit_rows(tf_api)
    )
    # The approved restart is not touched: only a PENDING proposal is cancelled.
    assert pending_row(tf_api, action_id)["status"] == "APPROVED"


def test_unset_provider_checks_output(
    api: SimpleNamespace, make_token: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("MODEL_PROVIDER")
    events_of(call("POST", "/api/chat", make_token(), {"message": "hi"}))
    assert [c["source"] for c in api.guardrail.calls] == ["INPUT", "OUTPUT"]


def test_content_filtered_cancels_the_proposal_and_audits(
    api: SimpleNamespace, make_token: Any
) -> None:
    proposal = actions.request_restart(
        "tech-1", "ENG-1-07", api.ticket, "frozen", session_id="sess-test"
    )
    action_id = proposal["pending_action_id"]
    events = proposal_events(action_id, "ENG-1-07", "x")
    api.harness.events = [*events[:-1], stop("content_filtered")]
    api.guardrail.output_response = INTERVENED_R5
    out = events_of(call("POST", "/api/chat", make_token(), {"message": "restart"}))
    assert next(d for k, d in out if k == "refusal")["rule"] == "R5"
    assert pending_row(api, action_id)["status"] == "CANCELLED"
    assert any(r["event"] == "guardrail_refused" for r in audit_rows(api))
