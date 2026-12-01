"""verify_access_token and the context readers, one case per reason code."""

from __future__ import annotations

import json
import time
from typing import Any

import jwt
import pytest

from functions import identity
from functions.identity import IdentityError, verify_access_token
from tests.functions.conftest import (
    FakeContext,
    FakeJwks,
    make_context,
    sign,
)


def reason_of(token: str) -> str:
    with pytest.raises(IdentityError) as caught:
        verify_access_token(token)
    return caught.value.reason


def test_valid_token_gives_identity_and_token_ref(jwks: FakeJwks, make_token: Any) -> None:
    token = make_token()
    who = verify_access_token(token)
    assert who.technician_id == "tech-1"
    assert len(who.token_ref) == 16
    assert token not in repr(who)


def test_token_ref_falls_back_to_token_without_jti(jwks: FakeJwks, make_token: Any) -> None:
    who = verify_access_token(make_token(jti=None))
    assert len(who.token_ref) == 16


def test_bad_signature_is_invalid(jwks: FakeJwks, other_private_key: Any) -> None:
    assert reason_of(sign(other_private_key)) == "invalid"


def test_malformed_token_is_invalid(jwks: FakeJwks) -> None:
    assert reason_of("not-a-token") == "invalid"


def test_expired(jwks: FakeJwks, make_token: Any) -> None:
    assert reason_of(make_token(exp=int(time.time()) - 3600)) == "expired"


def test_wrong_issuer(jwks: FakeJwks, make_token: Any) -> None:
    assert reason_of(make_token(iss="https://example.invalid/pool")) == "wrong_issuer"


def test_wrong_token_use(jwks: FakeJwks, make_token: Any) -> None:
    assert reason_of(make_token(token_use="id")) == "wrong_token_use"


def test_wrong_client(jwks: FakeJwks, make_token: Any) -> None:
    assert reason_of(make_token(client_id="someone-else")) == "wrong_client"


def test_missing_required_claim_is_invalid(jwks: FakeJwks, make_token: Any) -> None:
    assert reason_of(make_token(username=None)) == "invalid"


def test_username_must_look_like_a_technician(jwks: FakeJwks, make_token: Any) -> None:
    assert reason_of(make_token(username="admin")) == "invalid"


def test_jwks_unavailable(
    monkeypatch: pytest.MonkeyPatch, cognito_env: None, make_token: Any
) -> None:
    fake = FakeJwks(error=jwt.PyJWKClientError("down"))
    monkeypatch.setattr(identity, "_jwks_client", lambda: fake)
    assert reason_of(make_token()) == "jwks_unavailable"


def test_connection_error_is_jwks_unavailable(
    monkeypatch: pytest.MonkeyPatch, cognito_env: None, make_token: Any
) -> None:
    fake = FakeJwks(error=ConnectionError("down"))
    monkeypatch.setattr(identity, "_jwks_client", lambda: fake)
    assert reason_of(make_token()) == "jwks_unavailable"


def test_bearer_prefix_and_header_case(jwks: FakeJwks, make_token: Any) -> None:
    token = make_token()
    ctx = make_context("get_ticket", {"X-Modisa-Identity": f"Bearer {token}"})
    assert identity.identity_from_context(ctx).technician_id == "tech-1"


def test_json_string_headers(jwks: FakeJwks, make_token: Any) -> None:
    ctx = make_context("get_ticket", json.dumps({"x-modisa-identity": make_token()}))
    assert identity.identity_from_context(ctx).technician_id == "tech-1"


def test_missing_header_variants() -> None:
    for ctx in (
        make_context("get_ticket", with_headers=False),
        make_context("get_ticket", {}),
        make_context("get_ticket", {"x-modisa-identity": ""}),
        make_context("get_ticket", "not json"),
        FakeContext(None),
    ):
        with pytest.raises(IdentityError) as caught:
            identity.identity_from_context(ctx)
        assert caught.value.reason == "missing"


def test_session_from_context() -> None:
    good = make_context("get_ticket", {"x-modisa-session": "abcd-1234-efgh"})
    assert identity.session_from_context(good) == "abcd-1234-efgh"
    bad = make_context("get_ticket", {"x-modisa-session": "bad session!"})
    assert identity.session_from_context(bad) == "unknown-session"
    fallback = make_context(
        "get_ticket", {"x-modisa-session": "x"}, extra={"bedrockAgentCoreMcpMessageId": "msg-1"}
    )
    assert identity.session_from_context(fallback) == "msg-1"
