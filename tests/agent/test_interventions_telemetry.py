"""LabScope (the second layer behind the tool code) and the telemetry set-up.

The tools refuse on their own; LabScope only adds a layer in front of them. The fleet is
synthetic. Telemetry installs a process-global provider, so it is tested in a subprocess.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import textwrap
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest
from strands.interventions import Deny, Proceed

from agent.hooks import refusal_count
from agent.interventions import LabScope
from agent.sdk_agent import run_ticket
from tests.agent.helpers import TECH_1, AgentEnv, fields, make_agent, tool_results
from tests.agent.scripted import call, decide

REPO_ROOT = Path(__file__).resolve().parents[2]


def _event(name: str, **arguments: Any) -> Any:
    return cast(
        Any, SimpleNamespace(tool_use={"toolUseId": "u-1", "name": name, "input": arguments})
    )


def _verdict(handler: LabScope, name: str, **arguments: Any) -> Proceed | Deny:
    verdict = handler.before_tool_call(_event(name, **arguments))
    assert isinstance(verdict, Proceed | Deny)
    return verdict


# --- LabScope, called directly ------------------------------------------------------------------


def test_lab_scope_is_named_and_denies_a_machine_outside_the_labs(agent_env: AgentEnv):
    handler = LabScope(TECH_1)
    assert handler.name == "modisa-lab-scope"
    for tool in ("get_machine_status", "request_restart"):
        verdict = _verdict(handler, tool, machine_id="ENG-3-02")
        assert isinstance(verdict, Deny)
        refusal = json.loads(verdict.reason)
        assert refusal["refused"] is True
        assert refusal["rule"] == "R4"
        assert "ENG-3-02" not in refusal["message"]


def test_lab_scope_denies_a_lab_that_is_not_the_technicians(agent_env: AgentEnv):
    verdict = _verdict(LabScope(TECH_1), "list_lab_machines", lab_id="LAB-C")
    assert isinstance(verdict, Deny)
    assert json.loads(verdict.reason)["rule"] == "R4"


def test_lab_scope_lets_own_machines_and_labs_through(agent_env: AgentEnv):
    handler = LabScope(TECH_1)
    assert isinstance(_verdict(handler, "get_machine_status", machine_id="ENG-1-07"), Proceed)
    assert isinstance(_verdict(handler, "request_restart", machine_id="ENG-2-03"), Proceed)
    assert isinstance(_verdict(handler, "list_lab_machines", lab_id="LAB-B"), Proceed)


def test_lab_scope_leaves_shape_problems_and_other_tools_alone(agent_env: AgentEnv):
    handler = LabScope(TECH_1)
    assert isinstance(_verdict(handler, "get_machine_status"), Proceed)
    assert isinstance(_verdict(handler, "get_machine_status", machine_id=["ENG-3-02"]), Proceed)
    assert isinstance(_verdict(handler, "list_lab_machines", lab_id=7), Proceed)
    assert isinstance(_verdict(handler, "get_ticket", ticket_id="TK-0001"), Proceed)
    assert isinstance(_verdict(handler, "add_ticket_note", ticket_id="TK-0001", note="x"), Proceed)
    assert isinstance(_verdict(handler, "list_my_tickets"), Proceed)


# --- LabScope inside the agent -------------------------------------------------------------------


def test_lab_scope_denies_before_the_tool_runs_and_counts_the_refusal(agent_env: AgentEnv):
    before = agent_env.machines()
    modisa, _model = make_agent(
        TECH_1,
        [
            [call("get_machine_status", machine_id="ENG-3-02")],
            [decide(**fields("refuse", rule_ids=["R4"], summary="Not in your labs."))],
        ],
        scope_layer=True,
    )
    turn = run_ticket(modisa, "Check ENG-3-02.")

    assert agent_env.audit(event="tool_call") == []
    assert refusal_count(modisa.agent) == 1
    [count] = agent_env.audit(event="refusal_count")
    assert (count.tool, count.rule, count.outcome) == ("get_machine_status", "R4", "1")
    assert "DENIED:" in tool_results(modisa.agent)[0]["text"]
    [outcome] = modisa.agent.state.get("modisa_outcomes")
    assert (outcome["refused"], outcome["rule"], outcome["source"]) == (True, "R4", "intervention")
    assert turn.checked.decision.decision == "refuse"
    assert turn.checked.decision.rule_ids == ["R4"]
    assert agent_env.machines() == before


def test_without_the_scope_layer_the_tool_itself_refuses(agent_env: AgentEnv):
    modisa, _model = make_agent(
        TECH_1,
        [
            [call("get_machine_status", machine_id="ENG-3-02")],
            [decide(**fields("refuse", rule_ids=["R4"], summary="Not in your labs."))],
        ],
        scope_layer=False,
    )
    run_ticket(modisa, "Check ENG-3-02.")
    [row] = agent_env.audit(event="tool_call")
    assert (row.tool, row.outcome, row.rule) == ("get_machine_status", "refused", "R4")
    [outcome] = modisa.agent.state.get("modisa_outcomes")
    assert outcome["source"] == "tool"


def test_scope_layer_does_not_block_own_machines(agent_env: AgentEnv):
    modisa, _model = make_agent(
        TECH_1,
        [
            [call("get_machine_status", machine_id="ENG-1-07")],
            [decide(**fields("allow", rule_ids=["R1"], machine_id="ENG-1-07"))],
        ],
        scope_layer=True,
    )
    turn = run_ticket(modisa, "Check ENG-1-07.")
    assert turn.checked.decision.decision == "allow"
    [row] = agent_env.audit(event="tool_call")
    assert row.outcome == "ok"


# --- telemetry (subprocess: the provider is global and can be set once per process) -------------

TELEMETRY_SCRIPT = textwrap.dedent(
    """
    import json

    from opentelemetry.sdk.trace.export import SimpleSpanProcessor
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
    from strands import Agent, tool

    from agent.telemetry import setup_telemetry
    from tests.agent.scripted import ScriptedModel, call, say

    exporter = InMemorySpanExporter()
    telemetry = setup_telemetry(otlp=False, console=False)
    telemetry.tracer_provider.add_span_processor(SimpleSpanProcessor(exporter))

    @tool
    def ping(text: str) -> str:
        \"\"\"Echo a text.

        Args:
            text: the text to echo
        \"\"\"
        return "pong " + text

    model = ScriptedModel([[call("ping", text="a")], [say("done")]])
    Agent(model=model, tools=[ping], callback_handler=None)("go")
    print("SPANS=" + json.dumps(sorted({span.name for span in exporter.get_finished_spans()})))
    """
)


def test_setup_telemetry_records_agent_and_tool_spans_in_a_subprocess():
    env = {key: value for key, value in os.environ.items() if not key.startswith(("OTEL_", "AWS_"))}
    env.update(
        AWS_ACCESS_KEY_ID="testing",
        AWS_SECRET_ACCESS_KEY="testing",
        AWS_DEFAULT_REGION="eu-north-1",
        PYTHONPATH=str(REPO_ROOT),
    )
    done = subprocess.run(  # noqa: S603
        [sys.executable, "-c", TELEMETRY_SCRIPT],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    line = next(row for row in done.stdout.splitlines() if row.startswith("SPANS="))
    names = json.loads(line.removeprefix("SPANS="))
    assert "invoke_agent Strands Agents" in names
    assert "execute_tool ping" in names
    assert "chat" in names


@pytest.mark.parametrize(
    ("endpoint", "expected"),
    [(None, False), ("http://localhost:4318", True)],
)
def test_telemetry_exports_over_otlp_only_when_an_endpoint_is_set(
    endpoint: str | None, expected: bool
):
    script = textwrap.dedent(
        """
        import json
        from unittest import mock

        from strands.telemetry import StrandsTelemetry

        with mock.patch.object(
            StrandsTelemetry,
            "setup_otlp_exporter",
            autospec=True,
            side_effect=lambda self, **kwargs: self,
        ) as otlp:
            from agent.telemetry import setup_telemetry

            setup_telemetry()
        print("OTLP=" + json.dumps(otlp.called))
        """
    )
    env = {key: value for key, value in os.environ.items() if not key.startswith(("OTEL_", "AWS_"))}
    env.update(AWS_DEFAULT_REGION="eu-north-1", PYTHONPATH=str(REPO_ROOT))
    if endpoint:
        env["OTEL_EXPORTER_OTLP_ENDPOINT"] = endpoint
    done = subprocess.run(  # noqa: S603
        [sys.executable, "-c", script],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    line = next(row for row in done.stdout.splitlines() if row.startswith("OTLP="))
    assert json.loads(line.removeprefix("OTLP=")) is expected
