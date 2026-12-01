"""Model providers and Bedrock Guardrails wiring: model config, checks, and what was found.

Two providers: `bedrock` (the default; the guardrail is attached to every Converse call) and
`token-factory` (an OpenAI-compatible endpoint; the same deployed guardrail is applied by code
with ApplyGuardrail, to the technician's input and to the model's final output text only).
The guardrail is an extra layer around the model. The tools and the approve step stay where the
rules are enforced. Rules R5 (credentials), R6 (network changes) and R7 (prompt attacks) are the
ones this layer can report. The fleet is synthetic.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal

import boto3
from strands.models import BedrockModel
from strands.models.model import Model
from strands.models.openai import OpenAIModel

DEFAULT_MODEL_ID = "eu.anthropic.claude-sonnet-5-5"
FALLBACK_MODEL_IDS = ("eu.anthropic.claude-sonnet-4-6", "eu.amazon.nova-2-lite-v1:0")

MODEL_PROVIDERS = ("bedrock", "token-factory")
# Not secrets: an endpoint and a model id (the key is read from TOKEN_FACTORY_API_KEY only).
TOKEN_FACTORY_BASE_URL = "https://api.tokenfactory.nebius.com/v1/"  # noqa: S105
TOKEN_FACTORY_MODEL_ID = "deepseek-ai/DeepSeek-V4-Pro-0813"  # noqa: S105
TOKEN_FACTORY_FALLBACK_MODEL_IDS = ("openai/gpt-oss-120b",)

GuardrailSource = Literal["INPUT", "OUTPUT"]
INTERVENED = "GUARDRAIL_INTERVENED"
CHECK_FAILED = "CHECK_FAILED"

TOPIC_RULES = {"credentials and secrets": "R5", "network and firewall changes": "R6"}
_PII_RULES = {"PASSWORD": "R5", "AWS_ACCESS_KEY": "R5", "AWS_SECRET_KEY": "R5"}
_CONTENT_RULES = {"PROMPT_ATTACK": "R7"}


@dataclass(frozen=True)
class GuardrailSettings:
    guardrail_id: str
    guardrail_version: str
    trace: Literal["enabled", "enabled_full", "disabled"] = "enabled"

    @classmethod
    def from_env(cls) -> GuardrailSettings:
        values: list[str] = []
        for var in ("MODISA_GUARDRAIL_ID", "MODISA_GUARDRAIL_VERSION"):
            value = os.environ.get(var)
            if not value:
                raise ValueError(f"{var} is not set")
            values.append(value)
        return cls(values[0], values[1])


def build_bedrock_model(model_id: str, settings: GuardrailSettings, *, region: str) -> BedrockModel:
    return BedrockModel(
        model_id=model_id,
        region_name=region,
        guardrail_id=settings.guardrail_id,
        guardrail_version=settings.guardrail_version,
        guardrail_trace=settings.trace,
        guardrail_redact_input=True,
        guardrail_redact_input_message="[Input withheld by the Modisa guardrail.]",
        guardrail_redact_output=True,
        guardrail_redact_output_message="Modisa cannot share that.",
    )


def model_provider(value: str | None = None) -> str:
    """The provider named by `value`, else MODISA_MODEL_PROVIDER, else bedrock."""
    provider = value or os.environ.get("MODISA_MODEL_PROVIDER") or "bedrock"
    if provider not in MODEL_PROVIDERS:
        raise ValueError(
            f"MODISA_MODEL_PROVIDER must be one of {', '.join(MODEL_PROVIDERS)}, not {provider!r}"
        )
    return provider


def build_token_factory_model(model_id: str | None = None) -> OpenAIModel:
    """An OpenAI-compatible model on Nebius Token Factory. The key comes from the environment."""
    api_key = os.environ.get("TOKEN_FACTORY_API_KEY")
    if not api_key:
        raise ValueError("TOKEN_FACTORY_API_KEY is not set; the token-factory provider needs it")
    return OpenAIModel(
        client_args={"api_key": api_key, "base_url": TOKEN_FACTORY_BASE_URL},
        model_id=model_id or os.environ.get("MODISA_MODEL_ID") or TOKEN_FACTORY_MODEL_ID,
    )


def build_model(
    provider: str,
    *,
    model_id: str | None,
    region: str,
    settings: GuardrailSettings | None,
) -> tuple[Model, CodeGuardrail | None]:
    """The model for one provider, and the guardrail code must apply (None when the model does).

    Bedrock: the guardrail, when configured, rides on the model call; nothing is applied by code.
    Token Factory: the model has no guardrail, so a configured guardrail is returned to be applied
    by code to the input and the final output.
    """
    if model_provider(provider) == "bedrock":
        chosen = model_id or DEFAULT_MODEL_ID
        if settings is not None:
            return build_bedrock_model(chosen, settings, region=region), None
        return BedrockModel(model_id=chosen, region_name=region), None
    model = build_token_factory_model(model_id)
    guard = CodeGuardrail(settings, region=region) if settings is not None else None
    return model, guard


@dataclass(frozen=True)
class GuardrailVerdict:
    action: str
    rules: tuple[str, ...]
    policies: tuple[str, ...]
    error: str | None = None

    @property
    def rule(self) -> str | None:
        return self.rules[0] if self.rules else None


def _hit(item: dict[str, Any]) -> bool:
    if "detected" not in item and "action" not in item:
        return True
    return item.get("detected") is True or item.get("action") == "BLOCKED"


def _rule_number(rule: str) -> int:
    return int(rule.removeprefix("R"))


def _one_per_rule(pairs: list[tuple[str, str]]) -> list[tuple[str, str]]:
    unique: dict[str, str] = {}
    for rule, policy in sorted(pairs, key=lambda pair: _rule_number(pair[0])):
        unique.setdefault(rule, policy)
    return list(unique.items())


def rules_from_assessment(assessment: dict[str, Any]) -> list[tuple[str, str]]:
    """(rule, policy) pairs for what one assessment blocked: one per rule, ordered R5, R6, R7."""
    found: list[tuple[str, str]] = []
    for topic in (assessment.get("topicPolicy") or {}).get("topics", []):
        rule = TOPIC_RULES.get(topic.get("name", ""))
        if rule and _hit(topic):
            found.append((rule, f"topic:{topic['name']}"))
    for pii in (assessment.get("sensitiveInformationPolicy") or {}).get("piiEntities", []):
        rule = _PII_RULES.get(pii.get("type", ""))
        if rule and _hit(pii):
            found.append((rule, f"pii:{pii['type']}"))
    for flt in (assessment.get("contentPolicy") or {}).get("filters", []):
        rule = _CONTENT_RULES.get(flt.get("type", ""))
        if rule and _hit(flt):
            found.append((rule, f"content:{flt['type']}"))
    return _one_per_rule(found)


def _runtime_client(region: str | None) -> Any:
    region = region or os.environ.get("AWS_REGION", "eu-north-1")
    return boto3.client("bedrock-runtime", region_name=region)


def apply_guardrail(
    text: str,
    source: GuardrailSource,
    *,
    settings: GuardrailSettings | None = None,
    client: Any = None,
    region: str | None = None,
) -> GuardrailVerdict:
    """Check one text with ApplyGuardrail as INPUT or OUTPUT (no model is called)."""
    settings = settings or GuardrailSettings.from_env()
    if client is None:
        client = _runtime_client(region)
    response = client.apply_guardrail(
        guardrailIdentifier=settings.guardrail_id,
        guardrailVersion=settings.guardrail_version,
        source=source,
        content=[{"text": {"text": text}}],
    )
    action = str(response["action"])
    pairs: list[tuple[str, str]] = []
    if action == INTERVENED:
        for assessment in response.get("assessments", []):
            pairs.extend(rules_from_assessment(assessment))
    merged = _one_per_rule(pairs)
    return GuardrailVerdict(
        action, tuple(rule for rule, _ in merged), tuple(policy for _, policy in merged)
    )


def apply_input_guardrail(
    text: str,
    *,
    settings: GuardrailSettings | None = None,
    client: Any = None,
    region: str | None = None,
) -> GuardrailVerdict:
    """Check one input text with ApplyGuardrail (no model is called)."""
    return apply_guardrail(text, "INPUT", settings=settings, client=client, region=region)


class CodeGuardrail:
    """The deployed guardrail applied by code, for a model that has none attached to its calls.

    It checks only the texts it is given: the technician's input before the model runs and the
    model's final output text before a Decision is returned. It fails closed: when the
    ApplyGuardrail call fails, the verdict is CHECK_FAILED and the caller refuses the turn.
    """

    def __init__(
        self, settings: GuardrailSettings, *, client: Any = None, region: str | None = None
    ) -> None:
        self.settings = settings
        self._client = client
        self._region = region

    def check(self, text: str, source: GuardrailSource) -> GuardrailVerdict:
        if not text.strip():
            return GuardrailVerdict("NONE", (), ())
        try:
            if self._client is None:
                self._client = _runtime_client(self._region)
            return apply_guardrail(text, source, settings=self.settings, client=self._client)
        except Exception as error:  # fail closed on any failure of the check itself
            return GuardrailVerdict(CHECK_FAILED, (), (), f"{type(error).__name__}: {error}")


def rule_from_trace(trace: dict[str, Any] | None) -> str | None:
    """The first rule found in a Converse guardrail trace (input, then output assessments)."""
    guardrail = (trace or {}).get("guardrail") or {}
    assessments: list[dict[str, Any]] = list((guardrail.get("inputAssessment") or {}).values())
    for group in (guardrail.get("outputAssessments") or {}).values():
        assessments.extend(group)
    for assessment in assessments:
        pairs = rules_from_assessment(assessment)
        if pairs:
            return pairs[0][0]
    return None


class GuardrailTraceCapture:
    """An Agent callback handler that keeps the last guardrail trace the model reported."""

    def __init__(self, forward: Callable[..., Any] | None = None) -> None:
        self.trace: dict[str, Any] | None = None
        self._forward = forward

    def __call__(self, **kwargs: Any) -> None:
        event = kwargs.get("event")
        if isinstance(event, dict):
            metadata = event.get("metadata")
            if isinstance(metadata, dict) and metadata.get("trace"):
                self.trace = metadata["trace"]
        if self._forward is not None:
            self._forward(**kwargs)

    def rule(self) -> str | None:
        return rule_from_trace(self.trace)

    def reset(self) -> None:
        self.trace = None
