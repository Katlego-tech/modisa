"""A failed tool call cannot be turned into an "allow": the final check downgrades it.

The stand-in replays fixed steps. A failure is a tool that raises, an error result, or a call the
shape check cancelled. The fleet is synthetic.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from typing import Any

import pytest

from agent import tools as tool_code
from agent.decision import CheckedDecision, Decision, ToolOutcome, reconcile
from agent.sdk_agent import audit_correction, run_ticket, stream_ticket
from tests.agent.helpers import SESSION, TECH_1, AgentEnv, fields, make_agent
from tests.agent.scripted import call, decide, say

DID_NOT_COMPLETE = (
    "The {tool} call did not complete, so Modisa cannot confirm the answer. "
    "Nothing was changed by it."
)


def _allow(machine_id: str | None = "ENG-1-07") -> Decision:
    return Decision(
        decision="allow",
        rule_ids=["R1"],
        machine_id=machine_id,
        summary="All good.",
        pending_action_id=None,
        question=None,
    )


def _outcome(tool: str, machine_id: str | None = "ENG-1-07", **overrides: Any) -> ToolOutcome:
    base: dict[str, Any] = {
        "tool": tool,
        "refused": False,
        "rule": None,
        "pending_action_id": None,
        "machine_id": machine_id,
        "source": "tool",
        "failed": False,
    }
    return ToolOutcome(**{**base, **overrides})


# --- reconcile -----------------------------------------------------------------------------------


def test_tool_outcome_failed_is_the_last_field_and_defaults_to_false():
    names = [field for field in ToolOutcome.__dataclass_fields__]
    assert names[-1] == "failed"
    plain = ToolOutcome("get_ticket", False, None, None, None, "tool")
    assert plain.failed is False


def test_reconcile_downgrades_allow_after_a_failed_call():
    checked = reconcile(_allow(), [_outcome("get_machine_status", failed=True)], lambda _id: None)
    assert checked.corrected is True
    assert checked.decision.decision == "refuse"
    assert checked.decision.rule_ids == ["R1"]
    assert checked.decision.summary == DID_NOT_COMPLETE.format(tool="get_machine_status")
    assert checked.decision.pending_action_id is None
    assert checked.reasons == ("a tool call did not complete",)
    assert checked.model_decision == _allow()


def test_reconcile_failed_call_rule_ids_are_unique_and_in_order():
    outcomes = [
        _outcome("add_ticket_note", None, failed=True),
        _outcome("get_machine_status", failed=True),
        _outcome("get_ticket", None, failed=True),
        _outcome("request_restart", failed=True),
    ]
    checked = reconcile(_allow(), outcomes, lambda _id: None)
    assert checked.decision.rule_ids == ["R9", "R1", "R2"]
    assert checked.decision.summary == DID_NOT_COMPLETE.format(tool="add_ticket_note")


def test_reconcile_keeps_allow_when_a_later_retry_of_the_same_call_succeeded():
    outcomes = [
        _outcome("get_machine_status", failed=True),
        _outcome("get_machine_status"),
    ]
    checked = reconcile(_allow(), outcomes, lambda _id: None)
    assert checked.corrected is False
    assert checked.decision == _allow()


def test_reconcile_a_retry_for_another_machine_does_not_cover_the_failure():
    outcomes = [
        _outcome("get_machine_status", "ENG-1-07", failed=True),
        _outcome("get_machine_status", "ENG-1-04"),
    ]
    assert reconcile(_allow(), outcomes, lambda _id: None).corrected is True


def test_reconcile_a_success_before_the_failure_does_not_cover_it():
    outcomes = [_outcome("get_machine_status"), _outcome("get_machine_status", failed=True)]
    assert reconcile(_allow(), outcomes, lambda _id: None).corrected is True


def test_reconcile_a_refused_retry_does_not_cover_the_failure():
    outcomes = [
        _outcome("get_machine_status", failed=True),
        _outcome("get_machine_status", refused=True, rule="R4"),
    ]
    checked = reconcile(_allow(), outcomes, lambda _id: None)
    assert checked.decision.decision == "refuse"
    assert checked.corrected is True


def test_reconcile_failed_call_does_not_touch_a_refuse_decision():
    refuse = Decision(
        decision="refuse",
        rule_ids=["R4"],
        machine_id=None,
        summary="No.",
        pending_action_id=None,
        question=None,
    )
    checked = reconcile(refuse, [_outcome("get_ticket", None, failed=True)], lambda _id: None)
    assert checked.corrected is False
    assert checked.decision == refuse


# --- through the agent ---------------------------------------------------------------------------


def test_a_tool_that_raises_downgrades_allow_and_is_audited(
    agent_env: AgentEnv, monkeypatch: pytest.MonkeyPatch
):
    def boom(*args: Any, **kwargs: Any) -> dict[str, Any]:
        raise RuntimeError("table unavailable")

    monkeypatch.setattr(tool_code, "get_machine_status", boom)
    modisa, _model = make_agent(
        TECH_1,
        [
            [call("get_machine_status", machine_id="ENG-1-07")],
            [decide(**fields("allow", rule_ids=["R1"], machine_id="ENG-1-07", summary="Fine."))],
        ],
    )
    turn = run_ticket(modisa, "Check ENG-1-07.")

    assert turn.checked.corrected is True
    assert turn.checked.decision.decision == "refuse"
    assert turn.checked.decision.rule_ids == ["R1"]
    assert turn.checked.decision.summary == DID_NOT_COMPLETE.format(tool="get_machine_status")
    assert turn.checked.model_decision is not None
    assert turn.checked.model_decision.decision == "allow"
    [row] = agent_env.audit(event="decision")
    assert (row.tool, row.rule) == ("reconcile", "R1")
    assert row.outcome == "corrected: a tool call did not complete"


def test_an_error_result_downgrades_allow(agent_env: AgentEnv):
    before = agent_env.dynamodb.Table(agent_env.names.tickets).scan()["Items"]
    modisa, _model = make_agent(
        TECH_1,
        [
            [call("add_ticket_note", ticket_id="TK-0001", note="")],
            [decide(**fields("allow", rule_ids=["R9"], summary="Note added."))],
        ],
    )
    turn = run_ticket(modisa, "Add a note to TK-0001.")

    assert turn.checked.corrected is True
    assert turn.checked.decision.decision == "refuse"
    assert turn.checked.decision.rule_ids == ["R9"]
    assert turn.checked.decision.summary == DID_NOT_COMPLETE.format(tool="add_ticket_note")
    [call_row] = agent_env.audit(event="tool_call")
    assert call_row.outcome == "error"
    [row] = agent_env.audit(event="decision")
    assert row.rule == "R9"
    assert agent_env.dynamodb.Table(agent_env.names.tickets).scan()["Items"] == before


def test_a_shape_cancelled_call_downgrades_allow(agent_env: AgentEnv):
    modisa, _model = make_agent(
        TECH_1,
        [
            [call("get_machine_status", machine_id="ENG-1-07", identity="tech-2")],
            [decide(**fields("allow", rule_ids=["R1"], machine_id="ENG-1-07"))],
        ],
    )
    turn = run_ticket(modisa, "Check ENG-1-07.")
    assert turn.checked.corrected is True
    assert turn.checked.decision.decision == "refuse"
    assert turn.checked.decision.rule_ids == ["R1"]
    [outcome] = modisa.agent.state.get("modisa_outcomes")
    assert (outcome["source"], outcome["failed"], outcome["refused"]) == (
        "shape_check",
        True,
        False,
    )


def test_failure_then_a_successful_retry_keeps_allow(
    agent_env: AgentEnv, monkeypatch: pytest.MonkeyPatch
):
    real = tool_code.get_machine_status
    calls: list[int] = []

    def flaky(*args: Any, **kwargs: Any) -> dict[str, Any]:
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("table unavailable")
        return real(*args, **kwargs)

    monkeypatch.setattr(tool_code, "get_machine_status", flaky)
    modisa, _model = make_agent(
        TECH_1,
        [
            [call("get_machine_status", machine_id="ENG-1-07")],
            [call("get_machine_status", machine_id="ENG-1-07")],
            [decide(**fields("allow", rule_ids=["R1"], machine_id="ENG-1-07", summary="Frozen."))],
        ],
    )
    turn = run_ticket(modisa, "Check ENG-1-07.")
    assert len(calls) == 2
    assert turn.checked.decision.decision == "allow"
    assert turn.checked.corrected is False
    assert agent_env.audit(event="decision") == []


def test_a_successful_lookup_writes_no_decision_audit_row(agent_env: AgentEnv):
    modisa, _model = make_agent(
        TECH_1,
        [
            [call("get_machine_status", machine_id="ENG-1-07")],
            [decide(**fields("allow", rule_ids=["R1"], machine_id="ENG-1-07"))],
        ],
    )
    run_ticket(modisa, "Check ENG-1-07.")
    assert agent_env.audit(event="decision") == []


def test_the_decision_audit_row_is_truncated_to_200_characters(agent_env: AgentEnv):
    checked = CheckedDecision(_allow(), True, ("x" * 300,), None)
    audit_correction(SESSION, checked)
    [row] = agent_env.audit(event="decision")
    assert len(row.outcome) == 200
    assert row.outcome.startswith("corrected: xxx")
    assert (row.tool, row.rule) == ("reconcile", "R1")


# --- a stream that ends without a result ---------------------------------------------------------


def test_stream_ticket_without_a_result_event_raises(agent_env: AgentEnv):
    modisa, _model = make_agent(TECH_1, [[say("unused")]])

    async def no_result(prompt: object, **kwargs: Any) -> AsyncIterator[dict[str, Any]]:
        yield {"data": "partial"}

    modisa.agent.stream_async = no_result  # type: ignore[method-assign,assignment]

    async def collect() -> list[dict[str, Any]]:
        return [event async for event in stream_ticket(modisa, "hello")]

    with pytest.raises(RuntimeError, match="stream ended without a result"):
        asyncio.run(collect())
