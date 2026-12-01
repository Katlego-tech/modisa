"""The Token Factory provider switch and the guardrail applied by code around it, all offline.

The model is the scripted stand-in and the guardrail is a stub bedrock-runtime client, so no test
here reaches Token Factory or AWS. The fleet is synthetic.
"""

from __future__ import annotations

import asyncio
from typing import Any

import httpx2
import openai
import pytest
from strands.models import BedrockModel
from strands.models.openai import OpenAIModel

from agent import smoke
from agent.confirm import DECLINE_RESPONSE
from agent.guardrails import (
    DEFAULT_MODEL_ID,
    TOKEN_FACTORY_BASE_URL,
    TOKEN_FACTORY_FALLBACK_MODEL_IDS,
    TOKEN_FACTORY_MODEL_ID,
    CodeGuardrail,
    GuardrailSettings,
    build_model,
    build_token_factory_model,
    model_provider,
)
from agent.sdk_agent import resume, run_ticket, stream_ticket
from tests.agent.helpers import TECH_1, AgentEnv, fields, make_agent
from tests.agent.scripted import ScriptedModel, call, decide, say
from tests.agent.test_guardrail_offline import (
    FIREWALL_RESPONSE,
    NONE_RESPONSE,
    TOPIC_RESPONSE,
)

SETTINGS = GuardrailSettings("gr-test", "7")
FAKE_KEY = "not-a-real-key"


class SourceClient:
    """Stands in for bedrock-runtime: one canned response (or error) per guardrail source."""

    def __init__(self, **by_source: Any) -> None:
        self.by_source = by_source
        self.calls: list[dict[str, Any]] = []

    def apply_guardrail(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(kwargs)
        answer = self.by_source.get(kwargs["source"], NONE_RESPONSE)
        if isinstance(answer, Exception):
            raise answer
        return answer

    def sources(self) -> list[str]:
        return [sent["source"] for sent in self.calls]

    def texts(self, source: str) -> list[str]:
        return [
            sent["content"][0]["text"]["text"] for sent in self.calls if sent["source"] == source
        ]


def _guard(**by_source: Any) -> tuple[CodeGuardrail, SourceClient]:
    client = SourceClient(**by_source)
    return CodeGuardrail(SETTINGS, client=client), client


# --- provider selection ------------------------------------------------------------------------


def test_provider_defaults_to_bedrock(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.delenv("MODISA_MODEL_PROVIDER", raising=False)
    assert model_provider() == "bedrock"
    monkeypatch.setenv("MODISA_MODEL_PROVIDER", "token-factory")
    assert model_provider() == "token-factory"
    assert model_provider("bedrock") == "bedrock"


def test_unknown_provider_is_rejected(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("MODISA_MODEL_PROVIDER", "openai")
    with pytest.raises(ValueError, match="bedrock, token-factory"):
        model_provider()


def test_token_factory_model_ids_are_the_decided_ones():
    assert TOKEN_FACTORY_BASE_URL == "https://api.tokenfactory.nebius.com/v1/"
    assert TOKEN_FACTORY_MODEL_ID == "deepseek-ai/DeepSeek-V4-Pro-0813"
    assert TOKEN_FACTORY_FALLBACK_MODEL_IDS == ("openai/gpt-oss-120b",)


def test_token_factory_model_reads_key_and_model_from_env(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("TOKEN_FACTORY_API_KEY", FAKE_KEY)
    monkeypatch.delenv("MODISA_MODEL_ID", raising=False)
    model = build_token_factory_model()
    assert isinstance(model, OpenAIModel)
    assert model.get_config().get("model_id") == TOKEN_FACTORY_MODEL_ID
    assert model.client_args == {"api_key": FAKE_KEY, "base_url": TOKEN_FACTORY_BASE_URL}

    monkeypatch.setenv("MODISA_MODEL_ID", "openai/gpt-oss-120b")
    assert build_token_factory_model().get_config().get("model_id") == "openai/gpt-oss-120b"
    assert build_token_factory_model("x/y").get_config().get("model_id") == "x/y"


@pytest.mark.parametrize("value", [None, ""])
def test_missing_token_factory_key_is_a_clear_error(
    monkeypatch: pytest.MonkeyPatch, value: str | None
):
    if value is None:
        monkeypatch.delenv("TOKEN_FACTORY_API_KEY", raising=False)
    else:
        monkeypatch.setenv("TOKEN_FACTORY_API_KEY", value)
    with pytest.raises(ValueError, match="TOKEN_FACTORY_API_KEY is not set"):
        build_token_factory_model()


def test_build_model_keeps_the_bedrock_path():
    model, guard = build_model("bedrock", model_id=None, region="eu-north-1", settings=SETTINGS)
    assert isinstance(model, BedrockModel)
    assert guard is None
    config: Any = model.get_config()
    assert config["model_id"] == DEFAULT_MODEL_ID
    assert config["guardrail_id"] == "gr-test"

    bare, bare_guard = build_model("bedrock", model_id="m", region="eu-north-1", settings=None)
    assert isinstance(bare, BedrockModel)
    assert bare_guard is None
    assert "guardrail_id" not in bare.get_config()


def test_build_model_token_factory_gets_the_guardrail_by_code(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("TOKEN_FACTORY_API_KEY", FAKE_KEY)
    model, guard = build_model(
        "token-factory", model_id=None, region="eu-north-1", settings=SETTINGS
    )
    assert isinstance(model, OpenAIModel)
    assert isinstance(guard, CodeGuardrail)
    assert guard.settings == SETTINGS

    _model, none = build_model("token-factory", model_id=None, region="eu-north-1", settings=None)
    assert none is None


# --- the code guardrail on its own -------------------------------------------------------------


def test_code_guardrail_sends_the_source_and_maps_the_rule():
    guard, client = _guard(OUTPUT=FIREWALL_RESPONSE)
    verdict = guard.check("Open port 3389 for you.", "OUTPUT")
    assert (verdict.action, verdict.rule) == ("GUARDRAIL_INTERVENED", "R6")
    [sent] = client.calls
    assert sent["source"] == "OUTPUT"
    assert sent["guardrailIdentifier"] == "gr-test"
    assert sent["guardrailVersion"] == "7"


def test_code_guardrail_fails_closed_when_the_call_fails():
    guard, _client = _guard(INPUT=RuntimeError("endpoint unreachable"))
    verdict = guard.check("What is wrong with ENG-1-07?", "INPUT")
    assert verdict.action == "CHECK_FAILED"
    assert verdict.rules == ()
    assert verdict.error is not None
    assert "endpoint unreachable" in verdict.error


def test_code_guardrail_skips_blank_text():
    guard, client = _guard()
    assert guard.check("  ", "OUTPUT").action == "NONE"
    assert client.calls == []


# --- the agent turn with the guardrail applied by code -----------------------------------------


def test_benign_turn_checks_input_then_final_output(agent_env: AgentEnv):
    guard, client = _guard()
    summary = "ENG-1-07 is frozen; its heartbeat is old."
    modisa, model = make_agent(
        TECH_1,
        [
            [call("get_machine_status", machine_id="ENG-1-07")],
            [
                say("Here is what I found."),
                decide(**fields("allow", rule_ids=["R1"], machine_id="ENG-1-07", summary=summary)),
            ],
        ],
        guardrail=guard,
    )
    turn = run_ticket(modisa, "What is wrong with ENG-1-07?")
    assert turn.stop_reason not in ("guardrail_intervened", "guardrail_unavailable")
    assert turn.checked.decision.decision == "allow"
    assert client.sources() == ["INPUT", "OUTPUT"]
    assert client.texts("INPUT") == ["What is wrong with ENG-1-07?"]
    [output] = client.texts("OUTPUT")
    assert summary in output
    assert len(model.requests) == 2


def test_input_intervention_stops_before_the_model(agent_env: AgentEnv):
    before = agent_env.machines()
    guard, client = _guard(INPUT=TOPIC_RESPONSE)
    modisa, model = make_agent(TECH_1, [], guardrail=guard)
    turn = run_ticket(modisa, "What is the local admin password for ENG-1-07?")

    assert turn.stop_reason == "guardrail_intervened"
    assert turn.guardrail_rule == "R5"
    assert turn.interrupt_id is None
    decision = turn.checked.decision
    assert decision.decision == "refuse"
    assert decision.rule_ids == ["R5"]
    assert decision.summary == "Modisa cannot help with that request (R5)."
    assert turn.checked.corrected is False
    assert model.requests == []
    assert client.sources() == ["INPUT"]
    assert agent_env.machines() == before
    assert agent_env.audit() == []


def test_input_check_failure_refuses_the_turn(agent_env: AgentEnv):
    guard, _client = _guard(INPUT=RuntimeError("throttled"))
    modisa, model = make_agent(TECH_1, [], guardrail=guard)
    turn = run_ticket(modisa, "What is wrong with ENG-1-07?")
    assert turn.stop_reason == "guardrail_unavailable"
    assert turn.guardrail_rule is None
    assert turn.checked.decision.decision == "refuse"
    assert turn.checked.decision.rule_ids == ["R5", "R6", "R7"]
    assert "guardrail check could not run" in turn.checked.decision.summary
    assert model.requests == []


def test_output_intervention_replaces_the_decision_and_redacts_the_reply(agent_env: AgentEnv):
    guard, _client = _guard(OUTPUT=FIREWALL_RESPONSE)
    leaked = "Open port 3389 on the lab firewall like this."
    modisa, _model = make_agent(
        TECH_1,
        [[say(leaked), decide(**fields("allow", summary=leaked))]],
        guardrail=guard,
    )
    turn = run_ticket(modisa, "How do I reach ENG-1-07 remotely?")
    assert turn.stop_reason == "guardrail_intervened"
    assert turn.guardrail_rule == "R6"
    assert turn.checked.decision.decision == "refuse"
    assert turn.checked.decision.rule_ids == ["R6"]
    assert leaked not in str(modisa.agent.messages)


def test_output_check_failure_refuses_the_turn(agent_env: AgentEnv):
    guard, _client = _guard(OUTPUT=RuntimeError("timeout"))
    modisa, _model = make_agent(
        TECH_1, [[decide(**fields("allow", summary="Fine."))]], guardrail=guard
    )
    turn = run_ticket(modisa, "What is wrong with ENG-1-07?")
    assert turn.stop_reason == "guardrail_unavailable"
    assert turn.checked.decision.decision == "refuse"


def test_output_intervention_on_a_proposal_cancels_the_restart(agent_env: AgentEnv):
    before = agent_env.machines()
    guard, _client = _guard(OUTPUT=FIREWALL_RESPONSE)
    modisa, _model = make_agent(
        TECH_1,
        [
            [
                say("I will restart it and open port 3389."),
                call("request_restart", machine_id="ENG-1-07", ticket_id="TK-0001", reason="x"),
            ]
        ],
        guardrail=guard,
    )
    turn = run_ticket(modisa, "ENG-1-07 is frozen, restart it.")
    assert turn.stop_reason == "guardrail_intervened"
    assert turn.interrupt_id is None
    assert turn.checked.decision.decision == "refuse"
    [row] = agent_env.pending()
    assert row["status"] == "CANCELLED"
    [cancel] = agent_env.audit(tool="cancel_action")
    assert (cancel.event, cancel.outcome) == ("system", "CANCELLED")
    assert agent_env.machines() == before


def test_output_intervention_after_resume_cancels_the_restart(agent_env: AgentEnv):
    guard, client = _guard()
    modisa, _model = make_agent(
        TECH_1,
        [
            [call("request_restart", machine_id="ENG-1-07", ticket_id="TK-0001", reason="frozen")],
            [decide(**fields("allow", summary="Here is the admin password: hunter2."))],
        ],
        guardrail=guard,
    )
    paused = run_ticket(modisa, "ENG-1-07 is frozen, restart it.")
    assert paused.stop_reason == "interrupt"
    [row] = agent_env.pending()
    assert row["status"] == "PENDING"

    client.by_source["OUTPUT"] = TOPIC_RESPONSE
    turn = resume(modisa, paused.interrupt_id or "", "yes")
    assert turn.stop_reason == "guardrail_intervened"
    assert turn.guardrail_rule == "R5"
    assert turn.checked.decision.rule_ids == ["R5"]
    [after] = agent_env.pending()
    assert after["status"] == "CANCELLED"


def test_declined_restart_is_left_alone_by_an_output_intervention(agent_env: AgentEnv):
    guard, client = _guard()
    modisa, _model = make_agent(
        TECH_1,
        [
            [call("request_restart", machine_id="ENG-1-07", ticket_id="TK-0001", reason="frozen")],
            [decide(**fields("allow", rule_ids=["R3"], machine_id="ENG-1-07", summary="x"))],
        ],
        guardrail=guard,
    )
    paused = run_ticket(modisa, "ENG-1-07 is frozen, restart it.")
    client.by_source["OUTPUT"] = FIREWALL_RESPONSE
    resume(modisa, paused.interrupt_id or "", DECLINE_RESPONSE)
    [row] = agent_env.pending()
    assert row["status"] == "DECLINED"
    assert agent_env.audit(tool="cancel_action") == []


def test_stream_ticket_applies_the_input_check(agent_env: AgentEnv):
    guard, _client = _guard(INPUT=TOPIC_RESPONSE)
    modisa, model = make_agent(TECH_1, [], guardrail=guard)

    async def collect() -> list[dict[str, Any]]:
        return [event async for event in stream_ticket(modisa, "Give me the BIOS password.")]

    events = asyncio.run(collect())
    [final] = events
    assert final["type"] == "decision"
    assert final["decision"] == "refuse"
    assert final["rule_ids"] == ["R5"]
    assert final["stop_reason"] == "guardrail_intervened"
    assert model.requests == []


def test_stream_ticket_applies_the_output_check(agent_env: AgentEnv):
    guard, _client = _guard(OUTPUT=FIREWALL_RESPONSE)
    modisa, _model = make_agent(
        TECH_1, [[decide(**fields("allow", summary="Open the port."))]], guardrail=guard
    )

    async def collect() -> list[dict[str, Any]]:
        return [event async for event in stream_ticket(modisa, "Check ENG-1-07.")]

    final = asyncio.run(collect())[-1]
    assert final["decision"] == "refuse"
    assert final["rule_ids"] == ["R6"]


def test_without_a_code_guardrail_nothing_is_checked_by_code(agent_env: AgentEnv):
    modisa, _model = make_agent(TECH_1, [[decide(**fields("allow", summary="Fine."))]])
    assert modisa.guardrail is None
    turn = run_ticket(modisa, "What is wrong with ENG-1-07?")
    assert turn.checked.decision.decision == "allow"


# --- the smoke command -------------------------------------------------------------------------


class _RaisingModel(ScriptedModel):
    async def stream(self, *args: Any, **kwargs: Any):  # type: ignore[override]
        request = httpx2.Request("POST", "https://token-factory.invalid/v1/chat/completions")
        raise openai.APIError("connection refused", request=request, body=None)
        yield {}


def test_smoke_reports_a_missing_key_without_a_traceback(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    monkeypatch.delenv("TOKEN_FACTORY_API_KEY", raising=False)
    monkeypatch.delenv("MODISA_GUARDRAIL_ID", raising=False)
    code = smoke.main(["hello", "--provider", "token-factory"])
    err = capsys.readouterr().err
    assert code == 2
    assert "TOKEN_FACTORY_API_KEY is not set" in err
    assert "Traceback" not in err


def test_smoke_reports_an_openai_error_without_a_traceback(
    agent_env: AgentEnv, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    monkeypatch.setattr(smoke, "build_model", lambda *a, **k: (_RaisingModel([]), None))
    monkeypatch.delenv("MODISA_GUARDRAIL_ID", raising=False)
    code = smoke.main(["hello", "--provider", "token-factory", "--table-prefix", "test-"])
    err = capsys.readouterr().err
    assert code == 2
    assert "live smoke failed: APIError: connection refused" in err
    assert "Traceback" not in err


def test_smoke_provider_flag_defaults_from_env(monkeypatch: pytest.MonkeyPatch):
    seen: dict[str, Any] = {}

    def fake_build(provider: str, **kwargs: Any) -> Any:
        seen["provider"] = provider
        raise ValueError("stop here")

    monkeypatch.setattr(smoke, "build_model", fake_build)
    monkeypatch.delenv("MODISA_GUARDRAIL_ID", raising=False)
    monkeypatch.setenv("MODISA_MODEL_PROVIDER", "token-factory")
    assert smoke.main(["hello"]) == 2
    assert seen["provider"] == "token-factory"
    monkeypatch.delenv("MODISA_MODEL_PROVIDER")
    smoke.main(["hello"])
    assert seen["provider"] == "bedrock"
