"""The moto fixture creates the five tables with the documented key schemas."""

from typing import Any

from agent.store import KEYS, TableNames


def test_fixture_creates_five_tables_with_key_schemas(dynamodb: Any, table_names: TableNames):
    existing = set(dynamodb.meta.client.list_tables()["TableNames"])
    assert existing == set(table_names.as_dict().values())
    for key, name in table_names.as_dict().items():
        schema = {k["KeyType"]: k["AttributeName"] for k in dynamodb.Table(name).key_schema}
        pk, sk = KEYS[key]
        assert schema["HASH"] == pk
        assert schema.get("RANGE") == sk


def test_fixture_tables_start_empty(dynamodb: Any, table_names: TableNames):
    for name in table_names.as_dict().values():
        assert dynamodb.Table(name).scan(Select="COUNT")["Count"] == 0


def test_pending_actions_has_ttl_on_ttl_attribute(dynamodb: Any, table_names: TableNames):
    ttl = dynamodb.meta.client.describe_time_to_live(TableName=table_names.pending_actions)
    assert ttl["TimeToLiveDescription"]["AttributeName"] == "ttl"
    assert ttl["TimeToLiveDescription"]["TimeToLiveStatus"] == "ENABLED"
