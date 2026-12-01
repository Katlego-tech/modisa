"""Fixtures for the agent-layer tests: the synthetic fleet seeded into the moto tables."""

from __future__ import annotations

from typing import Any

import pytest

from agent.store import TableNames
from data.fleet import Fleet, build_fleet
from data.seed import seed
from tests.agent.helpers import SESSION, AgentEnv
from tests.tools.helpers import NOW

__all__ = ["SESSION", "agent_env", "fleet"]


@pytest.fixture
def fleet(dynamodb: Any, table_names: TableNames) -> Fleet:
    built = build_fleet(seed=1, now=NOW)
    seed(dynamodb, built, table_names)
    return built


@pytest.fixture
def agent_env(dynamodb: Any, table_names: TableNames, fleet: Fleet) -> AgentEnv:
    return AgentEnv(dynamodb=dynamodb, names=table_names)
