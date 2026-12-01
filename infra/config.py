"""Settings read by every stack. The region lives only in cdk.json."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

CDK_JSON = Path(__file__).with_name("cdk.json")

STACK_NAMES = {
    "api": "modisa-api",
    "identity": "modisa-identity",
    "data": "modisa-data",
    "functions": "modisa-functions",
    "guardrail": "modisa-guardrail",
    "gateway": "modisa-gateway",
    "harness": "modisa-harness",
}

# Synthetic technician sign-ins created in the user pool.
TECHNICIAN_USERNAMES = ("tech-1", "tech-2")

# The six model-visible tools, in order.
TOOL_NAMES = (
    "list_my_tickets",
    "get_ticket",
    "list_lab_machines",
    "get_machine_status",
    "request_restart",
    "add_ticket_note",
)
# Called by the Approve and Decline buttons, never by the model.
ENDPOINT_NAMES = ("approve", "decline")
LOOKUP_TOOLS = ("list_my_tickets", "get_ticket", "list_lab_machines", "get_machine_status")


def load_context() -> dict[str, Any]:
    return json.loads(CDK_JSON.read_text())["context"]


def region() -> str:
    return os.environ.get("MODISA_REGION") or load_context()["modisa:region"]


def prefix() -> str:
    return load_context()["modisa:prefix"]


def model_id() -> str:
    return load_context()["modisa:modelId"]


# The harness model provider. Bedrock is the default; Token Factory is Nebius's OpenAI-compatible
# endpoint, reached through the harness's LiteLLM model config with its key in AgentCore Identity.
MODEL_PROVIDERS = ("bedrock", "token-factory")
NEBIUS_BASE_URL = "https://api.tokenfactory.nebius.com/v1"


def model_provider() -> str:
    return load_context().get("modisa:modelProvider", "bedrock")


def function_name(name: str) -> str:
    return "modisa-" + name.replace("_", "-")


def role_name(name: str) -> str:
    return "modisa-fn-" + name.replace("_", "-")
