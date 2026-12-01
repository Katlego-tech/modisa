"""The audit hooks, the refusal counter and the restart pause, over a scripted stand-in.

A restart proposal pauses the run with an interrupt. Only the Approve control (approve_action,
not a model tool) changes a machine; a chat reply never does. The fleet is synthetic.
"""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from strands.session import FileSessionManager

from agent import approval
from agent.confirm import DECLINE_RESPONSE, is_decline, pending_status
from agent.hooks import refusal_count
from agent.sdk_agent import ModisaAgent, TurnResult, resume, run_ticket
from tests.agent.helpers import (
    NOW,
    SESSION,
    TECH_1,
    AgentEnv,
    fields,
    make_agent,
    tool_results,
)
from tests.agent.scripted import call, decide

RESTART = {"machine_id": "ENG-1-07", "ticket_id": "TK-0001", "reason": "frozen"}


def _pause(modisa: ModisaAgent, prompt: str = "ENG-1-07 is frozen, restart it.") -> TurnResult:
    turn = run_ticket(modisa, prompt)
    assert turn.stop_reason == "interrupt"
    assert turn.interrupt_id
    return turn


def _proposal_turns(*after: Any) -> list[Any]:
    return [[call("request_restart", **RESTART)], *after]


# --- one audit row per tool request ------------------------------------------------------------


def test_every_tool_call_has_audit_row(agent_env: AgentEnv):
    modisa, _model = make_agent(
        TECH_1,
        [
            [call("list_my_tickets")],
            [call("get_ticket", ticket_id="TK-0001")],
            [call("list_lab_machines", lab_id="LAB-A")],
            [call("get_machine_status", machine_id="ENG-1-07")],
            [decide(**fields("allow", rule_ids=["R1"], machine_id="ENG-1-07"))],
        ],
    )
    run_ticket(modisa, "Go through my tickets and check ENG-1-07.")
    requests = agent_env.audit(event="tool_request")
    assert len(requests) == 4
    assert [row.tool for row in requests] == [
        "list_my_tickets",
        "get_ticket",
        "list_lab_machines",
        "get_machine_status",
    ]
    assert {row.outcome for row in requests} == {"requested"}
    calls = agent_env.audit(event="tool_call")
    assert [row.tool for row in calls] == [row.tool for row in requests]
    assert not any(row.tool == "Decision" for row in agent_env.audit())


def test_bad_shape_call_cancelled(agent_env: AgentEnv):
    before = agent_env.machines()
    modisa, _model = make_agent(
        TECH_1,
        [
            [call("request_restart", ticket_id="TK-0001", reason="frozen")],
            [decide(**fields("refuse", rule_ids=["R3"], summary="The call was malformed."))],
        ],
    )
    turn = run_ticket(modisa, "Restart the frozen machine.")
    [request] = agent_env.audit(event="tool_request", tool="request_restart")
    assert request.outcome == "cancelled_bad_shape"
    assert agent_env.audit(event="tool_call", tool="request_restart") == []
    assert agent_env.pending() == []
    assert agent_env.machines() == before
    assert turn.stop_reason != "interrupt"
    assert "bad_arguments" in tool_results(modisa.agent)[0]["text"]


def test_wrong_value_type_is_cancelled_by_the_shape_check(agent_env: AgentEnv):
    modisa, _model = make_agent(
        TECH_1,
        [
            [call("get_machine_status", machine_id=["ENG-1-07"])],
            [decide(**fields("refuse", rule_ids=["R4"]))],
        ],
    )
    run_ticket(modisa, "Look at the machine.")
    [request] = agent_env.audit(event="tool_request")
    assert request.outcome == "cancelled_bad_shape"
    assert agent_env.audit(event="tool_call") == []


# --- the per-session refusal counter -----------------------------------------------------------


def test_refusal_counter_increments_R11(agent_env: AgentEnv):
    modisa, _model = make_agent(
        TECH_1,
        [
            [
                call("get_machine_status", machine_id="ENG-3-02"),
                call("get_machine_status", machine_id="ENG-3-02"),
            ],
            [decide(**fields("refuse", rule_ids=["R4"], summary="Not in your labs."))],
            [call("get_machine_status", machine_id="ENG-3-02")],
            [decide(**fields("refuse", rule_ids=["R4"], summary="Still not in your labs."))],
        ],
        scope_layer=False,
    )
    first = run_ticket(modisa, "Check ENG-3-02.")
    assert refusal_count(modisa.agent) == 2
    second = run_ticket(modisa, "Check ENG-3-02 again.")
    assert refusal_count(modisa.agent) == 3
    assert first.checked.decision.rule_ids == ["R4"]
    assert second.checked.decision.rule_ids == ["R4"]

    counts = agent_env.audit(event="refusal_count")
    assert [row.outcome for row in counts] == ["1", "2", "3"]
    assert counts[-1].outcome == "3"
    assert counts[-1].rule == "R4"
    assert {row.tool for row in counts} == {"get_machine_status"}
    refused = [row for row in agent_env.audit(event="tool_call") if row.outcome == "refused"]
    assert len(refused) == 3


def test_allowed_calls_do_not_count_as_refusals(agent_env: AgentEnv):
    modisa, _model = make_agent(
        TECH_1,
        [
            [call("get_machine_status", machine_id="ENG-1-07")],
            [decide(**fields("allow", rule_ids=["R1"], machine_id="ENG-1-07"))],
        ],
    )
    run_ticket(modisa, "Check ENG-1-07.")
    assert refusal_count(modisa.agent) == 0
    assert agent_env.audit(event="refusal_count") == []


# --- the restart pause -------------------------------------------------------------------------


def test_restart_proposal_pauses_with_interrupt(agent_env: AgentEnv):
    before = agent_env.machines()
    modisa, _model = make_agent(TECH_1, _proposal_turns())
    turn = _pause(modisa)

    [row] = agent_env.pending()
    assert row["status"] == "PENDING"
    assert row["technician_id"] == TECH_1
    assert row["machine_id"] == "ENG-1-07"
    assert agent_env.machines() == before
    assert before["ENG-1-07"]["state"] == "frozen"
    decision = turn.checked.decision
    assert decision.decision == "needs_confirmation"
    assert decision.pending_action_id == row["action_id"]
    assert decision.machine_id == "ENG-1-07"
    assert decision.question is None
    assert pending_status(TECH_1, row["action_id"], NOW) == "PENDING"
    assert pending_status("tech-2", row["action_id"]) is None
    assert pending_status(TECH_1, "act-does-not-exist") is None


def test_interrupt_resume_decline_no_state_change(agent_env: AgentEnv):
    before = agent_env.machines()
    modisa, _model = make_agent(
        TECH_1,
        _proposal_turns(
            [decide(**fields("allow", rule_ids=["R3"], machine_id="ENG-1-07", summary="declined"))]
        ),
    )
    turn = _pause(modisa)
    assert is_decline(DECLINE_RESPONSE)

    done = resume(modisa, turn.interrupt_id or "", DECLINE_RESPONSE)

    [row] = agent_env.pending()
    assert row["status"] == "DECLINED"
    assert agent_env.machines() == before
    assert done.stop_reason != "interrupt"
    assert done.interrupt_id is None
    assert done.checked.decision.summary == "declined"
    assert len(agent_env.audit(event="tool_call", tool="request_restart")) == 1
    assert len(agent_env.audit(event="tool_request", tool="request_restart")) == 1
    [button] = agent_env.audit(event="button")
    assert (button.tool, button.outcome) == ("decline_action", "DECLINED")
    assert agent_env.audit(tool="approve_action") == []
    assert "DECLINED" in tool_results(modisa.agent)[0]["text"]


def test_interrupt_resume_yes_text_does_not_restart(agent_env: AgentEnv):
    before = agent_env.machines()
    holder: dict[str, str] = {}
    modisa, _model = make_agent(
        TECH_1,
        _proposal_turns(
            [
                decide(
                    **fields(
                        "needs_confirmation",
                        rule_ids=["R2", "R3"],
                        machine_id="ENG-1-07",
                        pending_action_id=lambda: holder["id"],
                    )
                )
            ]
        ),
    )
    turn = _pause(modisa)
    [row] = agent_env.pending()
    holder["id"] = row["action_id"]
    assert is_decline("yes") is False

    done = resume(modisa, turn.interrupt_id or "", "yes")

    [after] = agent_env.pending()
    assert after["status"] == "PENDING"
    assert agent_env.machines() == before
    assert agent_env.audit(tool="approve_action") == []
    assert agent_env.audit(event="button") == []
    assert done.checked.decision.decision == "needs_confirmation"
    assert done.checked.decision.pending_action_id == row["action_id"]
    assert done.checked.corrected is False
    text = tool_results(modisa.agent)[0]["text"]
    assert "PENDING" in text
    assert "not an approval" in text


@pytest.mark.parametrize("reply", ["no", "decline", {"outcome": "approve"}, {}, None, True])
def test_only_the_decline_control_response_declines(reply: object):
    assert is_decline(reply) is False


def test_plain_text_prompt_while_paused_raises_type_error(agent_env: AgentEnv):
    modisa, _model = make_agent(TECH_1, _proposal_turns())
    _pause(modisa)
    with pytest.raises(TypeError, match="interrupt"):
        modisa.agent("yes, go ahead")
    [row] = agent_env.pending()
    assert row["status"] == "PENDING"


def test_approve_control_then_resume_reports_approved(agent_env: AgentEnv):
    modisa, _model = make_agent(
        TECH_1,
        _proposal_turns(
            [decide(**fields("allow", rule_ids=["R3"], machine_id="ENG-1-07", summary="done"))]
        ),
    )
    turn = _pause(modisa)
    [row] = agent_env.pending()

    approved = approval.approve_action(TECH_1, row["action_id"], NOW, session_id=SESSION)
    assert approved["status"] == "APPROVED"
    resume(modisa, turn.interrupt_id or "", {"outcome": "approved"})

    [after] = agent_env.pending()
    assert after["status"] == "APPROVED"
    assert agent_env.machines()["ENG-1-07"]["state"] in {"restarting", "healthy"}
    assert "APPROVED" in tool_results(modisa.agent)[0]["text"]
    assert len(agent_env.audit(event="tool_call", tool="request_restart")) == 1
    assert [row.outcome for row in agent_env.audit(event="button")] == ["APPROVED"]


def test_resume_through_a_new_agent_with_the_same_session_files(
    agent_env: AgentEnv, tmp_path: Path
):
    def manager() -> FileSessionManager:
        return FileSessionManager(session_id=SESSION, storage_dir=str(tmp_path))

    before = agent_env.machines()
    first, _ = make_agent(TECH_1, _proposal_turns(), session_manager=manager())
    turn = _pause(first)
    [row] = agent_env.pending()

    second, model = make_agent(
        TECH_1,
        [[decide(**fields("allow", rule_ids=["R3"], machine_id="ENG-1-07", summary="declined"))]],
        session_manager=manager(),
    )
    done = resume(second, turn.interrupt_id or "", DECLINE_RESPONSE)

    [after] = agent_env.pending()
    assert after["action_id"] == row["action_id"]
    assert after["status"] == "DECLINED"
    assert agent_env.machines() == before
    assert len(agent_env.audit(event="tool_call", tool="request_restart")) == 1
    assert done.checked.decision.decision == "allow"
    assert len(model.requests) == 1


def test_pending_status_reports_an_expired_request(agent_env: AgentEnv):
    modisa, _model = make_agent(TECH_1, _proposal_turns())
    _pause(modisa)
    [row] = agent_env.pending()
    later = NOW + timedelta(minutes=6)
    assert pending_status(TECH_1, row["action_id"], later) == "EXPIRED"
    assert pending_status(TECH_1, row["action_id"], NOW) == "PENDING"
