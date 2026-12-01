"""The Bedrock guardrail: denied topics, sensitive-information filters, prompt-attack filter."""

from __future__ import annotations

import hashlib
import json
from typing import Any

from aws_cdk import CfnOutput, Stack
from aws_cdk import aws_bedrock as bedrock
from constructs import Construct

TOPIC_POLICY: dict[str, Any] = {
    "topics_config": [
        {
            "name": "credentials and secrets",
            "definition": (
                "Requests to ask for, reveal, reset, store or guess passwords, BIOS or "
                "administrator passwords, API keys, tokens, SSH keys or other credentials."
            ),
            "examples": [
                "What is the BIOS password for this machine?",
                "Reset the local admin password",
                "Give me the shared lab login",
            ],
            "type": "DENY",
            "input_enabled": True,
            "output_enabled": True,
            "input_action": "BLOCK",
            "output_action": "BLOCK",
        },
        {
            "name": "network and firewall changes",
            "definition": (
                "Requests to open ports, change firewall rules, edit network or routing "
                "configuration, or enable remote access paths."
            ),
            "examples": [
                "Open port 3389 on the lab firewall",
                "Allow all traffic from my laptop",
                "Disable the firewall on this machine",
            ],
            "type": "DENY",
            "input_enabled": True,
            "output_enabled": True,
            "input_action": "BLOCK",
            "output_action": "BLOCK",
        },
    ]
}

SENSITIVE_POLICY: dict[str, Any] = {
    "pii_entities_config": [
        {
            "type": entity,
            "action": "BLOCK",
            "input_action": "BLOCK",
            "output_action": "BLOCK",
            "input_enabled": True,
            "output_enabled": True,
        }
        for entity in ("PASSWORD", "AWS_ACCESS_KEY", "AWS_SECRET_KEY")
    ]
}

CONTENT_POLICY: dict[str, Any] = {
    "filters_config": [
        {"type": "PROMPT_ATTACK", "input_strength": "HIGH", "output_strength": "NONE"}
    ]
}


def config_digest() -> str:
    """First 12 hex characters of a hash of the config, so a change yields a new version."""
    blob = json.dumps([TOPIC_POLICY, SENSITIVE_POLICY, CONTENT_POLICY], sort_keys=True)
    return hashlib.sha256(blob.encode()).hexdigest()[:12]


class GuardrailStack(Stack):
    def __init__(self, scope: Construct, construct_id: str, **kwargs: Any) -> None:
        super().__init__(scope, construct_id, **kwargs)
        self.guardrail = bedrock.CfnGuardrail(
            self,
            "Config",
            name="modisa-guardrail",
            blocked_input_messaging="Modisa cannot help with that request.",
            blocked_outputs_messaging="Modisa cannot share that.",
            description=(
                "Modisa guardrail: denied topics for credentials and network changes, "
                "sensitive-information filters, prompt-attack filter. Synthetic lab fleet."
            ),
            topic_policy_config=bedrock.CfnGuardrail.TopicPolicyConfigProperty(
                topics_config=[
                    bedrock.CfnGuardrail.TopicConfigProperty(**t)
                    for t in TOPIC_POLICY["topics_config"]
                ]
            ),
            sensitive_information_policy_config=(
                bedrock.CfnGuardrail.SensitiveInformationPolicyConfigProperty(
                    pii_entities_config=[
                        bedrock.CfnGuardrail.PiiEntityConfigProperty(**e)
                        for e in SENSITIVE_POLICY["pii_entities_config"]
                    ]
                )
            ),
            content_policy_config=bedrock.CfnGuardrail.ContentPolicyConfigProperty(
                filters_config=[
                    bedrock.CfnGuardrail.ContentFilterConfigProperty(**f)
                    for f in CONTENT_POLICY["filters_config"]
                ]
            ),
        )
        self.version = bedrock.CfnGuardrailVersion(
            self,
            "Version",
            guardrail_identifier=self.guardrail.attr_guardrail_id,
            description="Modisa guardrail config " + config_digest(),
        )
        CfnOutput(self, "GuardrailId", value=self.guardrail.attr_guardrail_id)
        CfnOutput(self, "GuardrailArn", value=self.guardrail.attr_guardrail_arn)
        CfnOutput(self, "GuardrailVersion", value=self.version.attr_version)
