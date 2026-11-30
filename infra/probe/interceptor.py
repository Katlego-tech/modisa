"""Identity probe REQUEST interceptor: list which request headers reach the Gateway.

It passes every request through unchanged, and adds one header for the target, x-probe-headers,
holding the lower-cased NAMES of the headers the Gateway received (never their values, so no
signature or token is copied anywhere). Values are added only for the probe's own identity header
and for headers that AgentCore documents as runtime-custom, which carry no credentials.
"""

from __future__ import annotations

from typing import Any

_VALUE_ALLOWED = ("x-modisa-identity", "x-amzn-bedrock-agentcore-runtime-custom-")


def handler(event: dict[str, Any], _context: Any) -> dict[str, Any]:
    request = event.get("mcp", {}).get("gatewayRequest", {})
    headers = {str(k).lower(): str(v) for k, v in (request.get("headers") or {}).items()}
    parts = []
    for name in sorted(headers):
        if name.startswith(_VALUE_ALLOWED):
            parts.append(f"{name}={headers[name][:64]}")
        else:
            parts.append(name)
    summary = ";".join(parts)[:4000] or "none"
    return {
        "interceptorOutputVersion": "1.0",
        "mcp": {
            "transformedGatewayRequest": {
                "headers": {"x-probe-headers": summary},
                "body": request.get("body"),
            }
        },
    }
