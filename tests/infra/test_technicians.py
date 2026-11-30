"""The technician sign-in helper, against moto's Cognito."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import boto3
import pytest
from moto import mock_aws

from infra.config import TECHNICIAN_USERNAMES
from infra.technicians import access_token, ensure_users


@pytest.fixture
def pool() -> Iterator[tuple[Any, str, str]]:
    with mock_aws():
        cognito = boto3.client("cognito-idp", region_name="eu-north-1")
        pool_id = cognito.create_user_pool(PoolName="modisa-technicians")["UserPool"]["Id"]
        client_id = cognito.create_user_pool_client(
            UserPoolId=pool_id,
            ClientName="modisa-web",
            ExplicitAuthFlows=["ALLOW_ADMIN_USER_PASSWORD_AUTH", "ALLOW_REFRESH_TOKEN_AUTH"],
        )["UserPoolClient"]["ClientId"]
        yield cognito, pool_id, client_id


def usernames(cognito: Any, pool_id: str) -> list[str]:
    return sorted(u["Username"] for u in cognito.list_users(UserPoolId=pool_id)["Users"])


def test_ensure_users_creates_both_once(pool: tuple[Any, str, str]) -> None:
    cognito, pool_id, _ = pool
    ensure_users(cognito, pool_id)
    ensure_users(cognito, pool_id)
    assert usernames(cognito, pool_id) == sorted(TECHNICIAN_USERNAMES)


def test_access_token_returns_token_without_exposing_password(
    pool: tuple[Any, str, str], capsys: pytest.CaptureFixture[str]
) -> None:
    cognito, pool_id, client_id = pool
    ensure_users(cognito, pool_id)
    token = access_token(cognito, pool_id, client_id, "tech-1")
    assert isinstance(token, str)
    assert token
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == ""
