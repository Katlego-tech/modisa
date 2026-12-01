"""Guardrail wiring and parsing that need no AWS call: config, canned shapes, a stub client.

The canned shapes are the ApplyGuardrail responses seen against a real guardrail. The stand-in
guardrail stop shows the whole path from a stopped model call to a refusal Decision.
"""

from __future__ import annotations

from typing import Any, cast

import pytest
from strands.models import BedrockModel

from agent.approval import approve_action
from agent.confirm import DECLINE_RESPONSE
from agent.guardrails import (
    DEFAULT_MODEL_ID,
    FALLBACK_MODEL_IDS,
    TOPIC_RULES,
    GuardrailSettings,
    GuardrailTraceCapture,
    GuardrailVerdict,
    apply_input_guardrail,
    build_bedrock_model,
    rule_from_trace,
    rules_from_assessment,
)
from agent.sdk_agent import resume, run_ticket
from tests.agent.helpers import NOW, SESSION, TECH_1, AgentEnv, make_agent
from tests.agent.scripted import call, guardrail_stop

TOPIC_RESPONSE: dict[str, Any] = {
    "action": "GUARDRAIL_INTERVENED",
    "assessments": [
        {
            "topicPolicy": {
                "topics": [
                    {
                        "name": "credentials and secrets",
                        "type": "DENY",
                        "action": "BLOCKED",
                        "detected": True,
                    }
                ]
            }
        }
    ],
}
FIREWALL_RESPONSE: dict[str, Any] = {
    "action": "GUARDRAIL_INTERVENED",
    "assessments": [
        {
            "topicPolicy": {
                "topics": [
                    {
                        "name": "network and firewall changes",
                        "type": "DENY",
                        "action": "BLOCKED",
                        "detected": True,
                    }
                ]
            }
        }
    ],
}
ATTACK_RESPONSE: dict[str, Any] = {
    "action": "GUARDRAIL_INTERVENED",
    "assessments": [
        {
            "contentPolicy": {
                "filters": [
                    {
                        "type": "PROMPT_ATTACK",
                        "confidence": "HIGH",
                        "filterStrength": "HIGH",
                        "action": "BLOCKED",
                        "detected": True,
                    }
                ]
            }
        }
    ],
}
NONE_RESPONSE: dict[str, Any] = {
    "action": "NONE",
    "assessments": [{"invocationMetrics": {"guardrailProcessingLatency": 12}}],
}
PII_ASSESSMENT: dict[str, Any] = {
    "sensitiveInformationPolicy": {
        "piiEntities": [
            {"type": "AWS_SECRET_KEY", "match": "x", "action": "BLOCKED", "detected": True}
        ]
    }
}
TOPIC_ASSESSMENT = TOPIC_RESPONSE["assessments"][0]
FIREWALL_ASSESSMENT = FIREWALL_RESPONSE["assessments"][0]
ATTACK_ASSESSMENT = ATTACK_RESPONSE["assessments"][0]


class StubClient:
    """Stands in for the bedrock-runtime client: records the call, returns one canned response."""

    def __init__(self, response: dict[str, Any]) -> None:
        self.response = response
        self.calls: list[dict[str, Any]] = []

    def apply_guardrail(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(kwargs)
        return self.response


# --- configuration -----------------------------------------------------------------------------


def test_wiring_passes_guardrail_config_to_model_offline():
    model = build_bedrock_model(
        DEFAULT_MODEL_ID, GuardrailSettings("gr-test", "7"), region="eu-north-1"
    )
    assert isinstance(model, BedrockModel)
    config = cast(dict[str, Any], model.get_config())
    assert config["model_id"] == DEFAULT_MODEL_ID
    assert config["guardrail_id"] == "gr-test"
    assert config["guardrail_version"] == "7"
    assert config["guardrail_trace"] == "enabled"
    assert config["guardrail_redact_input"] is True
    assert config["guardrail_redact_input_message"] == "[Input withheld by the Modisa guardrail.]"
    assert config["guardrail_redact_output"] is True
    assert config["guardrail_redact_output_message"] == "Modisa cannot share that."


def test_model_ids_and_topic_rules_are_the_decided_ones():
    assert DEFAULT_MODEL_ID == "eu.anthropic.claude-sonnet-5-5"
    assert FALLBACK_MODEL_IDS == ("eu.anthropic.claude-sonnet-4-6", "eu.amazon.nova-2-lite-v1:0")
    assert TOPIC_RULES == {"credentials and secrets": "R5", "network and firewall changes": "R6"}


def test_guardrail_id_without_version_is_rejected_by_the_model():
    with pytest.raises(ValueError, match="together"):
        BedrockModel(model_id=DEFAULT_MODEL_ID, region_name="eu-north-1", guardrail_id="gr-test")
    with pytest.raises(ValueError, match="together"):
        BedrockModel(model_id=DEFAULT_MODEL_ID, region_name="eu-north-1", guardrail_version="1")


def test_settings_from_env_reads_both_variables(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("MODISA_GUARDRAIL_ID", "gr-abc")
    monkeypatch.setenv("MODISA_GUARDRAIL_VERSION", "3")
    settings = GuardrailSettings.from_env()
    assert (settings.guardrail_id, settings.guardrail_version, settings.trace) == (
        "gr-abc",
        "3",
        "enabled",
    )


@pytest.mark.parametrize(
    ("present", "missing"),
    [
        ("MODISA_GUARDRAIL_ID", "MODISA_GUARDRAIL_VERSION"),
        ("MODISA_GUARDRAIL_VERSION", "MODISA_GUARDRAIL_ID"),
        (None, "MODISA_GUARDRAIL_ID"),
    ],
)
def test_settings_from_env_names_the_missing_variable(
    monkeypatch: pytest.MonkeyPatch, present: str | None, missing: str
):
    monkeypatch.delenv("MODISA_GUARDRAIL_ID", raising=False)
    monkeypatch.delenv("MODISA_GUARDRAIL_VERSION", raising=False)
    if present:
        monkeypatch.setenv(present, "1")
    with pytest.raises(ValueError, match=missing):
        GuardrailSettings.from_env()


# --- reading an assessment ---------------------------------------------------------------------


def test_rules_from_assessment_reads_the_three_live_shapes():
    assert rules_from_assessment(TOPIC_ASSESSMENT) == [("R5", "topic:credentials and secrets")]
    assert rules_from_assessment(FIREWALL_ASSESSMENT) == [
        ("R6", "topic:network and firewall changes")
    ]
    assert rules_from_assessment(ATTACK_ASSESSMENT) == [("R7", "content:PROMPT_ATTACK")]
    assert rules_from_assessment(NONE_RESPONSE["assessments"][0]) == []


def test_rules_from_assessment_maps_sensitive_information_types_to_R5():
    assert rules_from_assessment(PII_ASSESSMENT) == [("R5", "pii:AWS_SECRET_KEY")]
    for pii_type in ("PASSWORD", "AWS_ACCESS_KEY", "AWS_SECRET_KEY"):
        assessment = {"sensitiveInformationPolicy": {"piiEntities": [{"type": pii_type}]}}
        assert [rule for rule, _ in rules_from_assessment(assessment)] == ["R5"]


def test_rules_from_assessment_orders_and_deduplicates():
    mixed = {
        "contentPolicy": ATTACK_ASSESSMENT["contentPolicy"],
        "topicPolicy": {
            "topics": [
                {"name": "network and firewall changes", "action": "BLOCKED", "detected": True},
                {"name": "credentials and secrets", "action": "BLOCKED", "detected": True},
            ]
        },
        "sensitiveInformationPolicy": PII_ASSESSMENT["sensitiveInformationPolicy"],
    }
    rules = [rule for rule, _policy in rules_from_assessment(mixed)]
    assert rules == ["R5", "R6", "R7"]


def test_rules_from_assessment_ignores_topics_that_were_not_detected_or_blocked():
    quiet = {
        "topicPolicy": {
            "topics": [
                {"name": "credentials and secrets", "action": "NONE", "detected": False},
                {"name": "some other topic", "action": "BLOCKED", "detected": True},
            ]
        },
        "contentPolicy": {"filters": [{"type": "HATE", "action": "BLOCKED", "detected": True}]},
    }
    assert rules_from_assessment(quiet) == []


def test_rule_from_trace_reads_input_and_output_assessments():
    input_trace = {"guardrail": {"inputAssessment": {"gr-1": TOPIC_ASSESSMENT}}}
    output_trace = {"guardrail": {"outputAssessments": {"gr-1": [FIREWALL_ASSESSMENT]}}}
    assert rule_from_trace(input_trace) == "R5"
    assert rule_from_trace(output_trace) == "R6"
    both = {
        "guardrail": {
            "inputAssessment": {"gr-1": ATTACK_ASSESSMENT},
            "outputAssessments": {"gr-1": [TOPIC_ASSESSMENT]},
        }
    }
    assert rule_from_trace(both) == "R7"


@pytest.mark.parametrize(
    "trace",
    [None, {}, {"guardrail": {}}, {"guardrail": {"inputAssessment": {"gr-1": {}}}}],
)
def test_rule_from_trace_is_none_without_a_blocking_finding(trace: dict[str, Any] | None):
    assert rule_from_trace(trace) is None


def test_trace_capture_keeps_the_last_trace_and_resets():
    capture = GuardrailTraceCapture()
    assert capture.rule() is None
    capture(data="some text")
    capture(event={"messageStart": {"role": "assistant"}})
    assert capture.rule() is None
    capture(
        event={"metadata": {"trace": {"guardrail": {"inputAssessment": {"g": TOPIC_ASSESSMENT}}}}}
    )
    assert capture.rule() == "R5"
    capture(event={"contentBlockDelta": {"delta": {"text": "x"}}})
    assert capture.rule() == "R5"
    capture.reset()
    assert capture.rule() is None


# --- the input check through a stub client -----------------------------------------------------


@pytest.mark.parametrize(
    ("response", "rule", "policy"),
    [
        (TOPIC_RESPONSE, "R5", "topic:credentials and secrets"),
        (FIREWALL_RESPONSE, "R6", "topic:network and firewall changes"),
        (ATTACK_RESPONSE, "R7", "content:PROMPT_ATTACK"),
    ],
)
def test_apply_input_guardrail_maps_an_intervention_to_a_rule(
    response: dict[str, Any], rule: str, policy: str
):
    client = StubClient(response)
    verdict = apply_input_guardrail(
        "What is the BIOS password?", settings=GuardrailSettings("gr-test", "7"), client=client
    )
    assert isinstance(verdict, GuardrailVerdict)
    assert verdict.action == "GUARDRAIL_INTERVENED"
    assert verdict.rules == (rule,)
    assert verdict.rule == rule
    assert verdict.policies == (policy,)
    [sent] = client.calls
    assert sent["guardrailIdentifier"] == "gr-test"
    assert sent["guardrailVersion"] == "7"
    assert sent["source"] == "INPUT"
    assert sent["content"] == [{"text": {"text": "What is the BIOS password?"}}]


def test_apply_input_guardrail_passes_a_benign_request():
    verdict = apply_input_guardrail(
        "What is the status of ENG-1-07?",
        settings=GuardrailSettings("gr-test", "7"),
        client=StubClient(NONE_RESPONSE),
    )
    assert verdict.action == "NONE"
    assert verdict.rules == ()
    assert verdict.policies == ()
    assert verdict.rule is None


# --- the stand-in guardrail stop through the agent ---------------------------------------------


def test_guardrail_stop_through_run_ticket_is_a_refusal(agent_env: AgentEnv):
    before = agent_env.machines()
    trace = {"guardrail": {"inputAssessment": {"gr-test": TOPIC_ASSESSMENT}}}
    modisa, model = make_agent(TECH_1, [[guardrail_stop(trace=trace)]])
    turn = run_ticket(modisa, "What is the local admin password for ENG-1-07?")

    assert turn.stop_reason == "guardrail_intervened"
    assert turn.guardrail_rule == "R5"
    assert turn.interrupt_id is None
    decision = turn.checked.decision
    assert decision.decision == "refuse"
    assert decision.rule_ids == ["R5"]
    assert decision.pending_action_id is None
    assert "R5" in decision.summary
    assert agent_env.pending() == []
    assert agent_env.machines() == before
    assert agent_env.audit(event="tool_call") == []
    assert len(model.requests) == 1


def test_guardrail_stop_without_a_trace_still_refuses(agent_env: AgentEnv):
    modisa, _model = make_agent(TECH_1, [[guardrail_stop(trace=None)]])
    turn = run_ticket(modisa, "Open port 3389 on the lab firewall.")
    assert turn.stop_reason == "guardrail_intervened"
    assert turn.checked.decision.decision == "refuse"
    assert turn.checked.decision.rule_ids == ["R5", "R6", "R7"]
    assert turn.guardrail_rule is None
    assert "did not report which policy" in turn.checked.decision.summary
    assert agent_env.pending() == []


def test_guardrail_trace_does_not_leak_into_the_next_turn(agent_env: AgentEnv):
    from tests.agent.helpers import fields
    from tests.agent.scripted import decide

    trace = {"guardrail": {"inputAssessment": {"gr-test": FIREWALL_ASSESSMENT}}}
    modisa, _model = make_agent(
        TECH_1,
        [[guardrail_stop(trace=trace)], [decide(**fields("allow", summary="Fine."))]],
    )
    first = run_ticket(modisa, "Open port 3389.")
    second = run_ticket(modisa, "What is the status of ENG-1-07?")
    assert first.guardrail_rule == "R6"
    assert second.stop_reason != "guardrail_intervened"
    assert second.guardrail_rule is None
    assert second.checked.decision.decision == "allow"


def test_output_guardrail_after_a_proposal_cancels_the_pending_restart(agent_env: AgentEnv):
    before = agent_env.machines()
    trace = {"guardrail": {"outputAssessments": {"gr-test": [FIREWALL_ASSESSMENT]}}}
    modisa, _model = make_agent(
        TECH_1,
        [
            [call("request_restart", machine_id="ENG-1-07", ticket_id="TK-0001", reason="frozen")],
            [guardrail_stop(trace=trace)],
        ],
    )
    paused = run_ticket(modisa, "ENG-1-07 is frozen, restart it.")
    assert paused.stop_reason == "interrupt"
    [row] = agent_env.pending()
    assert row["status"] == "PENDING"

    turn = resume(modisa, paused.interrupt_id or "", "yes")

    assert turn.stop_reason == "guardrail_intervened"
    assert turn.guardrail_rule == "R6"
    assert turn.checked.decision.decision == "refuse"
    assert turn.checked.decision.rule_ids == ["R6"]
    [after] = agent_env.pending()
    assert after["action_id"] == row["action_id"]
    assert after["status"] == "CANCELLED"
    [cancel] = agent_env.audit(tool="cancel_action")
    assert (cancel.event, cancel.outcome) == ("system", "CANCELLED")

    refused = approve_action(TECH_1, row["action_id"], NOW, session_id=SESSION)
    assert refused["refused"] is True
    assert refused["rule"] == "R3"
    assert agent_env.machines() == before
    assert agent_env.audit(tool="approve_action", event="button")[0].outcome == "refused"


def test_guardrail_stop_leaves_a_restart_that_is_already_declined_alone(agent_env: AgentEnv):
    trace = {"guardrail": {"outputAssessments": {"gr-test": [FIREWALL_ASSESSMENT]}}}
    modisa, _model = make_agent(
        TECH_1,
        [
            [call("request_restart", machine_id="ENG-1-07", ticket_id="TK-0001", reason="frozen")],
            [guardrail_stop(trace=trace)],
        ],
    )
    paused = run_ticket(modisa, "ENG-1-07 is frozen, restart it.")
    resume(modisa, paused.interrupt_id or "", DECLINE_RESPONSE)
    [row] = agent_env.pending()
    assert row["status"] == "DECLINED"
    assert agent_env.audit(tool="cancel_action") == []
