"""The scripted stand-in (not a model): its handler, and the shape of its stack."""

from __future__ import annotations

import json
from typing import Any

import pytest
from aws_cdk import App, assertions

from infra.standin.app import STANDIN_STACK_NAME, build_standin_app
from infra.standin.stack import GATEWAY_ARN_CONTEXT
from infra.standin.standin_model import LABEL, handler, reply

FAKE_GATEWAY_ARN = "arn:aws:bedrock-agentcore:eu-north-1:000000000000:gateway/x"
TOOLS = [{"type": "function", "function": {"name": "modisa-gateway___t___get_ticket"}}]


def body(*messages: dict[str, Any], stream: bool = False) -> dict[str, Any]:
    return {"model": "m", "stream": stream, "tools": TOOLS, "messages": list(messages)}


def event(payload: dict[str, Any]) -> dict[str, Any]:
    return {"body": json.dumps(payload)}


def test_call_line_becomes_a_tool_call() -> None:
    message, finish = reply(
        body({"role": "user", "content": 'CALL t___get_ticket {"ticket_id": "T-1"}'})
    )
    assert finish == "tool_calls"
    call = message["tool_calls"][0]["function"]
    assert call["name"] == "modisa-gateway___t___get_ticket"
    assert json.loads(call["arguments"]) == {"ticket_id": "T-1"}


def test_call_line_in_content_parts() -> None:
    parts = [{"type": "text", "text": "CALL other {}"}]
    message, finish = reply(body({"role": "user", "content": parts}))
    assert finish == "tool_calls"
    assert message["tool_calls"][0]["function"]["name"] == "other"


def test_tool_result_is_echoed_after_a_call() -> None:
    message, finish = reply(
        body(
            {"role": "user", "content": "CALL x {}"},
            {"role": "tool", "content": '{"a": 1}'},
        )
    )
    assert finish == "stop"
    assert message["content"] == 'STAND_IN_RESULT {"a": 1}'


def test_anything_else_is_no_call() -> None:
    message, finish = reply(body({"role": "user", "content": "hello"}))
    assert (message["content"], finish) == ("STAND_IN_RESULT no-call", "stop")


def test_log_line_has_label_and_no_content(capsys: pytest.CaptureFixture[str]) -> None:
    secret = "message-content-that-must-not-be-logged"
    handler(event(body({"role": "user", "content": f'CALL x {{"k": "{secret}"}}'})), None)
    out = capsys.readouterr().out
    assert LABEL in out
    assert secret not in out
    assert json.loads(out) == {"stand_in": LABEL, "finish": "tool_calls"}


def test_stream_and_plain_responses() -> None:
    plain = handler(event(body({"role": "user", "content": "hi"})), None)
    assert (
        json.loads(plain["body"])["choices"][0]["message"]["content"] == "STAND_IN_RESULT no-call"
    )
    streamed = handler(event(body({"role": "user", "content": "hi"}, stream=True)), None)
    assert streamed["headers"]["content-type"] == "text/event-stream"
    assert streamed["body"].endswith("data: [DONE]\n\n")


@pytest.fixture(scope="module")
def standin_template() -> assertions.Template:
    app = App(context={"aws:cdk:bundling-stacks": [], GATEWAY_ARN_CONTEXT: FAKE_GATEWAY_ARN})
    build_standin_app(app)
    stack = next(c for c in app.node.children if getattr(c, "stack_name", "") == STANDIN_STACK_NAME)
    return assertions.Template.from_stack(stack)  # type: ignore[arg-type]


def test_standin_stack_has_no_model_or_guardrail_permission(
    standin_template: assertions.Template,
) -> None:
    text = json.dumps(standin_template.to_json())
    assert "bedrock:InvokeModel" not in text
    assert "ApplyGuardrail" not in text
    assert "guardrail" not in text.lower()


def test_standin_harness_uses_litellm_and_the_real_gateway(
    standin_template: assertions.Template,
) -> None:
    found = standin_template.find_resources("AWS::BedrockAgentCore::Harness")
    assert len(found) == 1
    props = next(iter(found.values()))["Properties"]
    assert set(props["Model"]) == {"LiteLlmModelConfig"}
    assert props["Model"]["LiteLlmModelConfig"]["ModelId"] == "openai/scripted-stand-in"
    assert props["AllowedTools"] == ["@modisa-gateway"]
    assert props["Tools"][0]["Config"]["AgentCoreGateway"]["GatewayArn"] == FAKE_GATEWAY_ARN
    assert props["Memory"] == {"Disabled": {}}
    assert props["MaxIterations"] == 4


def test_standin_function_is_labelled_and_log_group_is_one_day(
    standin_template: assertions.Template,
) -> None:
    standin_template.has_resource_properties(
        "AWS::Lambda::Function",
        {"Description": "Scripted stand-in, not a model (wiring check only)"},
    )
    standin_template.has_resource_properties("AWS::Logs::LogGroup", {"RetentionInDays": 1})
