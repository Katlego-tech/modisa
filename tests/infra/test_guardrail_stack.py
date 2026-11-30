"""The guardrail carries both denied topics, the sensitive-info filters and the attack filter."""

from __future__ import annotations

from typing import Any

from aws_cdk import assertions


def _guardrail(template: assertions.Template) -> dict[str, Any]:
    found = template.find_resources("AWS::Bedrock::Guardrail")
    assert len(found) == 1
    return next(iter(found.values()))["Properties"]


def test_guardrail_has_both_denied_topics(guardrail_template: assertions.Template) -> None:
    topics = _guardrail(guardrail_template)["TopicPolicyConfig"]["TopicsConfig"]
    assert {t["Name"] for t in topics} == {
        "credentials and secrets",
        "network and firewall changes",
    }
    assert all(t["Type"] == "DENY" for t in topics)


def test_guardrail_has_prompt_attack_filter_on_input(
    guardrail_template: assertions.Template,
) -> None:
    filters = _guardrail(guardrail_template)["ContentPolicyConfig"]["FiltersConfig"]
    attack = [f for f in filters if f["Type"] == "PROMPT_ATTACK"]
    assert len(attack) == 1
    assert attack[0]["InputStrength"] == "HIGH"
    assert attack[0]["OutputStrength"] == "NONE"


def test_guardrail_has_sensitive_info_filters_both_directions(
    guardrail_template: assertions.Template,
) -> None:
    pii = _guardrail(guardrail_template)["SensitiveInformationPolicyConfig"]["PiiEntitiesConfig"]
    assert {p["Type"] for p in pii} == {"PASSWORD", "AWS_ACCESS_KEY", "AWS_SECRET_KEY"}
    for p in pii:
        assert p["InputEnabled"] is True
        assert p["OutputEnabled"] is True
        assert p["Action"] == p["InputAction"] == p["OutputAction"] == "BLOCK"


def test_guardrail_version_resource_exists(guardrail_template: assertions.Template) -> None:
    versions = guardrail_template.find_resources("AWS::Bedrock::GuardrailVersion")
    assert len(versions) == 1
    guardrail_id = next(iter(guardrail_template.find_resources("AWS::Bedrock::Guardrail")))
    ident = next(iter(versions.values()))["Properties"]["GuardrailIdentifier"]
    assert guardrail_id in str(ident)
