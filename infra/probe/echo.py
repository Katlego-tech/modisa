"""Identity probe target: report what a Gateway Lambda target actually receives.

Deployed only by the probe stack, and only for the identity probe. It reads no table and holds no
permission beyond writing its own logs. It returns, as the tool result: the argument names and
values the model (or caller) sent, and the Gateway metadata from the Lambda client context,
including any propagated request headers. The probe uses dummy identity values, never real tokens.
"""

from __future__ import annotations

from typing import Any


def handler(event: dict[str, Any], context: Any) -> dict[str, Any]:
    client_context = getattr(context, "client_context", None)
    custom: dict[str, Any] = dict(getattr(client_context, "custom", None) or {})
    return {
        "arguments": event,
        "tool_name": custom.get("bedrockAgentCoreToolName"),
        "propagated_headers": custom.get("bedrockAgentCorePropagatedHeaders"),
        "client_context_keys": sorted(custom),
    }
