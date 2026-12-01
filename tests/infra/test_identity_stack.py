"""The user pool is closed to sign-up and its tokens are short-lived."""

from __future__ import annotations

from aws_cdk import Stack, assertions

from infra.config import STACK_NAMES
from tests.infra.conftest import find_stack


def test_user_pool_has_no_self_signup_mfa_or_domain(infra_app: object) -> None:
    template = assertions.Template.from_stack(find_stack(infra_app, "identity"))  # type: ignore[arg-type]
    assert not template.find_resources("AWS::Cognito::UserPoolDomain")
    pools = template.find_resources("AWS::Cognito::UserPool")
    assert len(pools) == 1
    props = next(iter(pools.values()))["Properties"]
    assert props["AdminCreateUserConfig"]["AllowAdminCreateUserOnly"] is True
    assert props["MfaConfiguration"] == "OFF"
    assert props["UserPoolName"] == "modisa-technicians"


def test_app_client_has_no_secret_and_short_tokens(infra_app: object) -> None:
    stack: Stack = find_stack(infra_app, "identity")  # type: ignore[arg-type]
    template = assertions.Template.from_stack(stack)
    clients = template.find_resources("AWS::Cognito::UserPoolClient")
    assert len(clients) == 1
    props = next(iter(clients.values()))["Properties"]
    assert props.get("GenerateSecret", False) is False
    assert props["AccessTokenValidity"] == 15
    assert props["TokenValidityUnits"]["AccessToken"] == "minutes"
    assert stack.stack_name == STACK_NAMES["identity"]
