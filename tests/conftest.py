"""Shared fixtures: the five DynamoDB tables, faked with moto. No AWS account is touched."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from moto import mock_aws

from agent.store import ENV_VARS, TableNames, create_tables, dynamodb_resource


@pytest.fixture(autouse=True)
def _offline_aws_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Fake credentials and a fixed region, so no test can reach a real account."""
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "testing")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "testing")
    monkeypatch.setenv("AWS_SESSION_TOKEN", "testing")
    monkeypatch.setenv("AWS_DEFAULT_REGION", "eu-north-1")
    monkeypatch.setenv("AWS_REGION", "eu-north-1")


@pytest.fixture
def table_names(monkeypatch: pytest.MonkeyPatch) -> TableNames:
    names = TableNames.with_prefix("test-")
    for key, var in ENV_VARS.items():
        monkeypatch.setenv(var, getattr(names, key))
    return names


@pytest.fixture
def dynamodb(table_names: TableNames) -> Iterator[Any]:
    """A moto DynamoDB resource with the five tables created and empty."""
    with mock_aws():
        resource = dynamodb_resource()
        create_tables(resource, table_names)
        yield resource
