"""Shared pieces for the handler tests: signing keys, tokens, fake Lambda contexts."""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

from agent.store import TableNames
from data.fleet import Fleet, build_fleet
from data.seed import seed
from functions import identity
from tests.tools.helpers import NOW

POOL_ID = "eu-north-1_TESTPOOL"
CLIENT_ID = "testclientid123"
REGION = "eu-north-1"
ISSUER = f"https://cognito-idp.{REGION}.amazonaws.com/{POOL_ID}"
SESSION = "sess-12345678"


@dataclass
class FakeKey:
    key: Any


class FakeJwks:
    def __init__(self, public_key: Any = None, error: Exception | None = None) -> None:
        self.public_key = public_key
        self.error = error

    def get_signing_key_from_jwt(self, token: str) -> FakeKey:
        if self.error is not None:
            raise self.error
        return FakeKey(self.public_key)


@dataclass
class FakeClientContext:
    custom: dict[str, Any]


@dataclass
class FakeContext:
    client_context: FakeClientContext | None


def make_context(
    tool: str,
    headers: Any = None,
    *,
    with_headers: bool = True,
    extra: dict[str, Any] | None = None,
) -> FakeContext:
    custom: dict[str, Any] = {"bedrockAgentCoreToolName": f"modisa-target___{tool}"}
    if with_headers:
        custom["bedrockAgentCorePropagatedHeaders"] = headers or {}
    custom.update(extra or {})
    return FakeContext(FakeClientContext(custom))


def headers_for(token: str | None, session: str = SESSION) -> dict[str, str]:
    out = {"x-modisa-session": session}
    if token is not None:
        out["x-modisa-identity"] = token
    return out


@pytest.fixture(scope="session")
def private_key() -> Any:
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


@pytest.fixture(scope="session")
def other_private_key() -> Any:
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


@pytest.fixture
def cognito_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("COGNITO_USER_POOL_ID", POOL_ID)
    monkeypatch.setenv("COGNITO_APP_CLIENT_ID", CLIENT_ID)
    monkeypatch.setenv("AWS_REGION", REGION)


@pytest.fixture
def jwks(monkeypatch: pytest.MonkeyPatch, private_key: Any, cognito_env: None) -> FakeJwks:
    fake = FakeJwks(private_key.public_key())
    monkeypatch.setattr(identity, "_jwks_client", lambda: fake)
    return fake


def sign(key: Any, **overrides: Any) -> str:
    now = int(time.time())
    claims: dict[str, Any] = {
        "sub": "11111111-2222-3333-4444-555555555555",
        "iss": ISSUER,
        "client_id": CLIENT_ID,
        "token_use": "access",
        "username": "tech-1",
        "jti": "jti-abc-123",
        "iat": now,
        "exp": now + 900,
    }
    claims.update(overrides)
    claims = {k: v for k, v in claims.items() if v is not None}
    return jwt.encode(claims, key, algorithm="RS256", headers={"kid": "test-kid"})


@pytest.fixture
def make_token(private_key: Any) -> Any:
    def build(**overrides: Any) -> str:
        return sign(private_key, **overrides)

    return build


@pytest.fixture
def fleet(dynamodb: Any, table_names: TableNames) -> Fleet:
    built = build_fleet(seed=1, now=NOW)
    seed(dynamodb, built, table_names)
    return built


@pytest.fixture
def sessions_table(dynamodb: Any, monkeypatch: pytest.MonkeyPatch) -> Any:
    table = dynamodb.create_table(
        TableName="test-Sessions",
        KeySchema=[
            {"AttributeName": "technician_id", "KeyType": "HASH"},
            {"AttributeName": "session_id", "KeyType": "RANGE"},
        ],
        AttributeDefinitions=[
            {"AttributeName": "technician_id", "AttributeType": "S"},
            {"AttributeName": "session_id", "AttributeType": "S"},
        ],
        BillingMode="PAY_PER_REQUEST",
    )
    monkeypatch.setenv("SESSIONS_TABLE", "test-Sessions")
    monkeypatch.setenv("HARNESS_ARN", "harness-arn-for-tests")
    monkeypatch.setenv("GATEWAY_URL", "https://gateway.invalid/mcp")
    monkeypatch.setenv("GUARDRAIL_ID", "gid")
    monkeypatch.setenv("GUARDRAIL_VERSION", "1")
    monkeypatch.setenv("APPROVE_FUNCTION", "approve-fn")
    monkeypatch.setenv("DECLINE_FUNCTION", "decline-fn")
    return table
