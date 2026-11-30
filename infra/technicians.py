"""Create the two synthetic technician sign-ins in the deployed user pool.

Run with `python -m infra.technicians`. Passwords are generated, used once and never shown.
"""

from __future__ import annotations

import secrets
from typing import Any

import boto3

from infra.config import STACK_NAMES, TECHNICIAN_USERNAMES, region


def stack_outputs(cloudformation: Any, stack_name: str) -> dict[str, str]:
    stacks = cloudformation.describe_stacks(StackName=stack_name)["Stacks"]
    return {o["OutputKey"]: o["OutputValue"] for o in stacks[0].get("Outputs", [])}


def ensure_users(cognito: Any, pool_id: str) -> None:
    for username in TECHNICIAN_USERNAMES:
        try:
            cognito.admin_create_user(
                UserPoolId=pool_id, Username=username, MessageAction="SUPPRESS"
            )
        except cognito.exceptions.UsernameExistsException:
            continue


def access_token(cognito: Any, pool_id: str, client_id: str, username: str) -> str:
    """Set a fresh one-time password for the user and return a new access token."""
    password = secrets.token_urlsafe(24) + "aA1!"
    cognito.admin_set_user_password(
        UserPoolId=pool_id, Username=username, Password=password, Permanent=True
    )
    response = cognito.admin_initiate_auth(
        UserPoolId=pool_id,
        ClientId=client_id,
        AuthFlow="ADMIN_USER_PASSWORD_AUTH",
        AuthParameters={"USERNAME": username, "PASSWORD": password},
    )
    return str(response["AuthenticationResult"]["AccessToken"])


def main() -> None:
    outputs = stack_outputs(
        boto3.client("cloudformation", region_name=region()), STACK_NAMES["identity"]
    )
    ensure_users(boto3.client("cognito-idp", region_name=region()), outputs["UserPoolId"])
    print("ensured users: " + ", ".join(TECHNICIAN_USERNAMES))


if __name__ == "__main__":
    main()
