"""Who is calling a tool: the technician is read from a verified Cognito access token.

The Gateway propagates the token in the x-modisa-identity header. The model can never set
headers, and tool arguments never carry identity. Nothing here prints or logs a token or a
header value.
"""

from __future__ import annotations

import functools
import hashlib
import json
import os
import re
from dataclasses import dataclass
from typing import Any

import jwt

IDENTITY_HEADER = "x-modisa-identity"
SESSION_HEADER = "x-modisa-session"
_PROPAGATED = "bedrockAgentCorePropagatedHeaders"
_MESSAGE_ID = "bedrockAgentCoreMcpMessageId"
_TECHNICIAN = re.compile(r"^tech-[0-9]+$")
_SESSION = re.compile(r"^[A-Za-z0-9-]{8,100}$")
_REQUIRED = ["exp", "iat", "iss", "sub", "token_use", "client_id", "username"]


class IdentityError(Exception):
    """The caller could not be verified. `reason` is a short code, never token text."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True)
class VerifiedIdentity:
    technician_id: str
    token_ref: str


def _issuer() -> str:
    region = os.environ["AWS_REGION"]
    return f"https://cognito-idp.{region}.amazonaws.com/{os.environ['COGNITO_USER_POOL_ID']}"


@functools.cache
def _client_for(jwks_url: str) -> jwt.PyJWKClient:
    return jwt.PyJWKClient(jwks_url, cache_keys=True, lifespan=3600)


def _jwks_client() -> Any:
    return _client_for(_issuer() + "/.well-known/jwks.json")


def _ref(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()[:16]


def verify_access_token(token: str) -> VerifiedIdentity:
    issuer = _issuer()
    try:
        signing_key = _jwks_client().get_signing_key_from_jwt(token)
    except jwt.PyJWKClientError as error:
        raise IdentityError("jwks_unavailable") from error
    except jwt.InvalidTokenError as error:
        raise IdentityError("invalid") from error
    except OSError as error:
        raise IdentityError("jwks_unavailable") from error
    try:
        claims = jwt.decode(
            token,
            signing_key.key,
            algorithms=["RS256"],
            issuer=issuer,
            options={"require": _REQUIRED, "verify_aud": False},
            leeway=30,
        )
    except jwt.ExpiredSignatureError as error:
        raise IdentityError("expired") from error
    except jwt.InvalidIssuerError as error:
        raise IdentityError("wrong_issuer") from error
    except jwt.InvalidTokenError as error:
        raise IdentityError("invalid") from error
    if claims["token_use"] != "access":  # noqa: S105
        raise IdentityError("wrong_token_use")
    if claims["client_id"] != os.environ["COGNITO_APP_CLIENT_ID"]:
        raise IdentityError("wrong_client")
    username = claims["username"]
    if not isinstance(username, str) or not _TECHNICIAN.fullmatch(username):
        raise IdentityError("invalid")
    jti = claims.get("jti")
    return VerifiedIdentity(username, _ref(jti if isinstance(jti, str) and jti else token))


def _custom(context: Any) -> dict[str, Any]:
    client_context = getattr(context, "client_context", None)
    custom = getattr(client_context, "custom", None)
    return custom if isinstance(custom, dict) else {}


def custom_value(context: Any, key: str) -> Any:
    return _custom(context).get(key)


def _headers(context: Any) -> dict[str, str]:
    raw = _custom(context).get(_PROPAGATED)
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError:
            return {}
    if not isinstance(raw, dict):
        return {}
    return {str(k).lower(): v for k, v in raw.items() if isinstance(v, str)}


def identity_from_context(context: Any) -> VerifiedIdentity:
    value = _headers(context).get(IDENTITY_HEADER, "").strip()
    if value[:7].lower() == "bearer ":
        value = value[7:].strip()
    if not value:
        raise IdentityError("missing")
    return verify_access_token(value)


def session_from_context(context: Any) -> str:
    """The runtime session id, for audit correlation only; never used for authorization."""
    candidate = _headers(context).get(SESSION_HEADER, "")
    if _SESSION.fullmatch(candidate):
        return candidate
    fallback = _custom(context).get(_MESSAGE_ID)
    if isinstance(fallback, str) and fallback:
        return fallback
    return "unknown-session"
