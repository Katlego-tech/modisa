"""The five DynamoDB tables."""

from __future__ import annotations

from typing import Any

from aws_cdk import CfnOutput, RemovalPolicy, Stack
from aws_cdk import aws_dynamodb as dynamodb
from constructs import Construct

from agent.store import BASE_NAMES, KEYS, PENDING_ACTIONS_TTL_ATTRIBUTE

OUTPUT_IDS = {
    "technicians": "TechniciansTableName",
    "machines": "MachinesTableName",
    "tickets": "TicketsTableName",
    "pending_actions": "PendingActionsTableName",
    "audit_log": "AuditLogTableName",
}


def _attribute(name: str) -> dynamodb.Attribute:
    return dynamodb.Attribute(name=name, type=dynamodb.AttributeType.STRING)


class DataStack(Stack):
    def __init__(self, scope: Construct, construct_id: str, *, prefix: str, **kwargs: Any) -> None:
        super().__init__(scope, construct_id, **kwargs)
        self.tables: dict[str, dynamodb.Table] = {}
        for key, base in BASE_NAMES.items():
            pk, sk = KEYS[key]
            table = dynamodb.Table(
                self,
                base,
                table_name=prefix + base,
                partition_key=_attribute(pk),
                sort_key=_attribute(sk) if sk else None,
                billing_mode=dynamodb.BillingMode.PAY_PER_REQUEST,
                removal_policy=RemovalPolicy.DESTROY,
                time_to_live_attribute=(
                    PENDING_ACTIONS_TTL_ATTRIBUTE if key == "pending_actions" else None
                ),
            )
            self.tables[key] = table
            CfnOutput(self, OUTPUT_IDS[key], value=table.table_name)
