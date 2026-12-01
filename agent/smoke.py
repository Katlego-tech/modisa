"""The one live smoke: one ticket through the real Bedrock model, printed as a Decision.

    uv run python -m agent.smoke "what is wrong with ENG-1-07?" [--model-id ID]
        [--identity tech-1] [--region R] [--table-prefix modisa-]

It creates nothing beyond what one ticket run writes (audit rows, maybe a pending restart). The
fleet is synthetic. The guardrail is attached when MODISA_GUARDRAIL_ID is set.
"""

from __future__ import annotations

import argparse
import os
import sys
import uuid

from botocore.exceptions import ClientError
from strands.models import BedrockModel

from agent.guardrails import DEFAULT_MODEL_ID, GuardrailSettings, build_bedrock_model
from agent.sdk_agent import build_agent, run_ticket
from agent.store import ENV_VARS, TableNames


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m agent.smoke")
    parser.add_argument("prompt")
    parser.add_argument("--model-id", default=DEFAULT_MODEL_ID)
    parser.add_argument("--identity", default="tech-1")
    parser.add_argument("--region", default=os.environ.get("AWS_REGION", "eu-north-1"))
    parser.add_argument("--table-prefix", default="modisa-")
    args = parser.parse_args(argv)

    names = TableNames.with_prefix(args.table_prefix)
    for key, var in ENV_VARS.items():
        os.environ.setdefault(var, getattr(names, key))

    if os.environ.get("MODISA_GUARDRAIL_ID"):
        model = build_bedrock_model(args.model_id, GuardrailSettings.from_env(), region=args.region)
    else:
        model = BedrockModel(model_id=args.model_id, region_name=args.region)
    modisa = build_agent(args.identity, model, session_id=f"smoke-{uuid.uuid4().hex[:12]}")
    try:
        turn = run_ticket(modisa, args.prompt)
    except ClientError as error:
        detail = error.response.get("Error", {})
        print(f"live smoke failed: {detail.get('Code')}: {detail.get('Message')}", file=sys.stderr)
        return 2
    print(turn.checked.decision.model_dump_json())
    print(f"stop_reason: {turn.stop_reason}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
