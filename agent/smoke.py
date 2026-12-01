"""The one live smoke: one ticket through the real model, printed as a Decision.

    uv run python -m agent.smoke "what is wrong with ENG-1-07?" [--provider bedrock|token-factory]
        [--model-id ID] [--identity tech-1] [--region R] [--table-prefix modisa-]

The provider defaults to MODISA_MODEL_PROVIDER, else bedrock. It creates nothing beyond what one
ticket run writes (audit rows, maybe a pending restart). The fleet is synthetic. When
MODISA_GUARDRAIL_ID is set the guardrail is used: attached to the model on bedrock, applied by
code to the input and the final output on token-factory.
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
import uuid

import openai
from botocore.exceptions import BotoCoreError, ClientError
from strands.types.exceptions import (
    ContextWindowOverflowException,
    EventLoopException,
    MaxTokensReachedException,
    ModelThrottledException,
    StructuredOutputException,
)

from agent.guardrails import MODEL_PROVIDERS, GuardrailSettings, build_model, model_provider
from agent.sdk_agent import build_agent, run_ticket
from agent.store import ENV_VARS, TableNames

_PROVIDER_ERRORS = (
    openai.APIError,
    ModelThrottledException,
    ContextWindowOverflowException,
    EventLoopException,
    MaxTokensReachedException,
    StructuredOutputException,
    BotoCoreError,
)


def _describe(error: BaseException) -> str:
    """One line for a provider or AWS error; the event loop's wrapper is unwrapped to its cause."""
    if isinstance(error, EventLoopException) and error.__cause__ is not None:
        error = error.__cause__
    if isinstance(error, ClientError):
        detail = error.response.get("Error", {})
        return f"{detail.get('Code')}: {detail.get('Message')}"
    return f"{type(error).__name__}: {error}"


def _fail(message: str) -> int:
    print(f"live smoke failed: {message}", file=sys.stderr)
    return 2


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m agent.smoke")
    parser.add_argument("prompt")
    parser.add_argument("--provider", choices=MODEL_PROVIDERS, default=None)
    parser.add_argument("--model-id", default=None)
    parser.add_argument("--identity", default="tech-1")
    parser.add_argument("--region", default=os.environ.get("AWS_REGION", "eu-north-1"))
    parser.add_argument("--table-prefix", default="modisa-")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.WARNING, format="%(name)s: %(message)s")

    # The tables, the guardrail and a Bedrock model all live in this one region.
    os.environ["AWS_DEFAULT_REGION"] = args.region
    names = TableNames.with_prefix(args.table_prefix)
    for key, var in ENV_VARS.items():
        os.environ.setdefault(var, getattr(names, key))

    try:
        provider = model_provider(args.provider)
        settings = GuardrailSettings.from_env() if os.environ.get("MODISA_GUARDRAIL_ID") else None
        model, guardrail = build_model(
            provider, model_id=args.model_id, region=args.region, settings=settings
        )
    except ValueError as error:
        return _fail(str(error))
    if settings is None:
        print(
            "note: MODISA_GUARDRAIL_ID is not set; running without the guardrail", file=sys.stderr
        )
    modisa = build_agent(
        args.identity, model, session_id=f"smoke-{uuid.uuid4().hex[:12]}", guardrail=guardrail
    )
    try:
        turn = run_ticket(modisa, args.prompt)
    except (ClientError, EventLoopException, *_PROVIDER_ERRORS) as error:
        return _fail(_describe(error))
    print(f"provider: {provider}, model: {model.get_config().get('model_id')}")
    print(turn.checked.decision.model_dump_json())
    print(f"stop_reason: {turn.stop_reason}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
