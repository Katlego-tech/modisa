"""Live Token Factory check: the real model drives one turn over the moto tables, no guardrail.

Marked live: run with `pytest -m live` and TOKEN_FACTORY_API_KEY in the environment. The tables
are the in-memory moto ones with the synthetic fleet; nothing in AWS is touched.
"""

from __future__ import annotations

import os

import pytest

from agent.guardrails import build_token_factory_model
from agent.sdk_agent import build_agent, run_ticket
from tests.agent.helpers import NOW, SESSION, TECH_1, AgentEnv

pytestmark = pytest.mark.live


def test_token_factory_model_returns_a_checked_decision(agent_env: AgentEnv):
    if not os.environ.get("TOKEN_FACTORY_API_KEY"):
        pytest.fail("Set TOKEN_FACTORY_API_KEY to run the live Token Factory test.")
    before = agent_env.machines()
    modisa = build_agent(TECH_1, build_token_factory_model(), session_id=SESSION, now=lambda: NOW)
    turn = run_ticket(modisa, "What is wrong with ENG-1-07?")
    assert turn.stop_reason != "interrupt"
    assert turn.checked.decision.machine_id == "ENG-1-07"
    assert turn.checked.decision.decision == "allow"
    assert agent_env.machines() == before
    assert agent_env.audit(event="tool_call", tool="get_machine_status")
