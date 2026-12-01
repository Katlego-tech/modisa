"""The model provider switch: Bedrock (default) or Nebius Token Factory through LiteLLM."""

from __future__ import annotations

import json
from typing import Any

import pytest
from aws_cdk import App, assertions

from infra.app import build_app
from infra.config import NEBIUS_BASE_URL, model_provider
from tests.infra.conftest import actions, find_stack, resource_list, role_statements

KEY_ARN = (
    "arn:aws:bedrock-agentcore:eu-north-1:000000000000:"
    "token-vault/default/apikeycredentialprovider/modisa-token-factory"
)
TF_MODEL = "deepseek-ai/DeepSeek-V4-Pro-0813"


def _app(**context: Any) -> App:
    return build_app(App(context={"aws:cdk:bundling-stacks": [], **context}))


@pytest.fixture(scope="module")
def tf_app() -> App:
    return _app(
        **{
            "modisa:modelProvider": "token-factory",
            "modisa:modelId": TF_MODEL,
            "modisa:modelApiKeyProvider": KEY_ARN,
        }
    )


@pytest.fixture(scope="module")
def tf_harness(tf_app: App) -> assertions.Template:
    return assertions.Template.from_stack(find_stack(tf_app, "harness"))


def _harness(template: assertions.Template) -> dict[str, Any]:
    (found,) = template.find_resources("AWS::BedrockAgentCore::Harness").values()
    return found["Properties"]


def _env(template: assertions.Template) -> dict[str, Any]:
    functions = template.find_resources(
        "AWS::Lambda::Function", {"Properties": {"FunctionName": "modisa-invoke"}}
    )
    (function,) = functions.values()
    return function["Properties"]["Environment"]["Variables"]


def test_default_provider_is_bedrock() -> None:
    assert model_provider() == "bedrock"


def test_bedrock_path_unchanged(harness_template: assertions.Template, infra_app: App) -> None:
    model = _harness(harness_template)["Model"]
    assert set(model) == {"BedrockModelConfig"}
    assert model["BedrockModelConfig"]["ApiFormat"] == "converse_stream"
    assert "guardrailConfig" in model["BedrockModelConfig"]["AdditionalParams"]
    statements = role_statements(harness_template)["modisa-harness-exec"]
    assert not [st for st in statements if "bedrock-agentcore:GetResourceApiKey" in actions(st)]
    assert not [st for st in statements if "secretsmanager:GetSecretValue" in actions(st)]
    api = assertions.Template.from_stack(find_stack(infra_app, "api"))
    assert _env(api)["MODEL_PROVIDER"] == "bedrock"


def test_token_factory_uses_litellm_with_key_reference(tf_harness: assertions.Template) -> None:
    model = _harness(tf_harness)["Model"]
    assert set(model) == {"LiteLlmModelConfig"}
    cfg = model["LiteLlmModelConfig"]
    assert cfg["ModelId"] == f"openai/{TF_MODEL}"
    assert cfg["ApiBase"] == NEBIUS_BASE_URL == "https://api.tokenfactory.nebius.com/v1"
    assert cfg["ApiKeyArn"] == KEY_ARN
    assert cfg["MaxTokens"] == 2048
    # No Bedrock guardrail config is handed to a non-Bedrock model, and no key value is inlined.
    text = json.dumps(tf_harness.to_json())
    assert "guardrailConfig" not in text
    assert "api_key" not in text


def test_token_factory_role_reads_only_its_key(tf_harness: assertions.Template) -> None:
    statements = role_statements(tf_harness)["modisa-harness-exec"]
    every_action = {a for st in statements for a in actions(st)}
    assert not any(a.startswith("bedrock:InvokeModel") for a in every_action)
    assert "bedrock:ApplyGuardrail" not in every_action
    keys = [st for st in statements if "bedrock-agentcore:GetResourceApiKey" in actions(st)]
    granted = {json.dumps(r) for st in keys for r in resource_list(st)}
    assert json.dumps(KEY_ARN) in granted
    assert not any("apikeycredentialprovider/*" in r for r in granted)
    assert any(r.endswith('token-vault/default"') for r in granted)
    assert any("workload-identity/harness_modisa-*" in r for r in granted)
    (secret,) = [st for st in statements if "secretsmanager:GetSecretValue" in actions(st)]
    assert actions(secret) == ["secretsmanager:GetSecretValue"]
    assert resource_list(secret) == [
        "arn:aws:secretsmanager:eu-north-1:000000000000:secret:"
        "bedrock-agentcore-identity!default/apikey/modisa-token-factory-*"
    ]
    for st in statements:
        if st.get("Sid") in ("ServiceOnlyWildcard", "Metrics"):
            continue
        assert "*" not in resource_list(st)


def test_token_factory_output_and_api_env(tf_app: App, tf_harness: assertions.Template) -> None:
    outputs = tf_harness.to_json()["Outputs"]
    assert outputs["ModelId"]["Value"] == f"openai/{TF_MODEL}"
    assert outputs["ModelProvider"]["Value"] == "token-factory"
    api = assertions.Template.from_stack(find_stack(tf_app, "api"))
    assert _env(api)["MODEL_PROVIDER"] == "token-factory"


def test_token_factory_default_key_is_a_provider_name_in_this_account(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("CDK_DEFAULT_ACCOUNT", raising=False)
    # cdk.json names the provider; the ARN is built from the stack's account and region, so no
    # account id is committed.
    app = _app(**{"modisa:modelProvider": "token-factory", "modisa:modelId": TF_MODEL})
    template = assertions.Template.from_stack(find_stack(app, "harness"))
    arn = json.dumps(_harness(template)["Model"]["LiteLlmModelConfig"]["ApiKeyArn"])
    assert '{"Ref": "AWS::AccountId"}' in arn
    assert "token-vault/default/apikeycredentialprovider/modisa-token-factory" in arn


def test_token_factory_rejects_a_bedrock_model_id() -> None:
    with pytest.raises(ValueError, match="Token Factory model id"):
        _app(**{"modisa:modelProvider": "token-factory"})


def test_token_factory_needs_a_key_reference() -> None:
    with pytest.raises(ValueError, match="modisa:modelApiKeyProvider"):
        _app(
            **{
                "modisa:modelProvider": "token-factory",
                "modisa:modelId": TF_MODEL,
                "modisa:modelApiKeyProvider": "",
            }
        )


def test_token_factory_rejects_a_key_value_or_other_arn() -> None:
    secret_arn = (
        "arn:aws:secretsmanager:eu-north-1:000000000000:secret:modisa/token-factory-api-key"
    )
    for bad in (
        "sk live not a name",
        "modisa/token-factory-api-key",
        secret_arn,
        KEY_ARN.replace("apikeycredentialprovider", "oauth2credentialprovider"),
    ):
        with pytest.raises(ValueError, match="API key credential"):
            _app(
                **{
                    "modisa:modelProvider": "token-factory",
                    "modisa:modelId": TF_MODEL,
                    "modisa:modelApiKeyProvider": bad,
                }
            )


def test_unknown_provider_rejected() -> None:
    with pytest.raises(ValueError, match="modisa:modelProvider"):
        _app(**{"modisa:modelProvider": "openai"})
