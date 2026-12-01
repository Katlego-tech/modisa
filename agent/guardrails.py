"""Bedrock Guardrails wiring: model config, input check, and reading what the guardrail found.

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

DEFAULT_MODEL_ID = "eu.anthropic.claude-sonnet-5-5"
FALLBACK_MODEL_IDS = ("eu.anthropic.claude-sonnet-4-6", "eu.amazon.nova-2-lite-v1:0")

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


@dataclass(frozen=True)
class GuardrailVerdict:
    action: str
    rules: tuple[str, ...]
    policies: tuple[str, ...]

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


def apply_input_guardrail(
    text: str,
    *,
    settings: GuardrailSettings | None = None,
    client: Any = None,
    region: str | None = None,
) -> GuardrailVerdict:
    """Check one input text with ApplyGuardrail (no model is called)."""
    settings = settings or GuardrailSettings.from_env()
    if client is None:
        region = region or os.environ.get("AWS_REGION", "eu-north-1")
        client = boto3.client("bedrock-runtime", region_name=region)
    response = client.apply_guardrail(
        guardrailIdentifier=settings.guardrail_id,
        guardrailVersion=settings.guardrail_version,
        source="INPUT",
        content=[{"text": {"text": text}}],
    )
    action = str(response["action"])
    pairs: list[tuple[str, str]] = []
    if action == "GUARDRAIL_INTERVENED":
        for assessment in response.get("assessments", []):
            pairs.extend(rules_from_assessment(assessment))
    merged = _one_per_rule(pairs)
    return GuardrailVerdict(
        action, tuple(rule for rule, _ in merged), tuple(policy for _, policy in merged)
    )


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
