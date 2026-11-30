"""CDK app for the identity probe stack only (deployed for the probe, then destroyed)."""

from __future__ import annotations

import json
import os
from pathlib import Path

from aws_cdk import App, Environment, Tags

from infra.probe.stack import ProbeStack

PROBE_STACK_NAME = "modisa-probe"


def main() -> None:
    context = json.loads((Path(__file__).resolve().parents[1] / "cdk.json").read_text())["context"]
    app = App()
    Tags.of(app).add("project", "modisa")
    env = Environment(
        account=os.environ.get("CDK_DEFAULT_ACCOUNT"),
        region=os.environ.get("MODISA_REGION") or context["modisa:region"],
    )
    ProbeStack(
        app,
        PROBE_STACK_NAME,
        env=env,
        description="Modisa identity probe (temporary; synthetic, holds no data)",
    )
    app.synth()


if __name__ == "__main__":
    main()
