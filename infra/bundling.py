"""Lambda code asset built without Docker: local bundling with uv."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import jsii
from aws_cdk import BundlingOptions, DockerImage, ILocalBundling
from aws_cdk import aws_lambda as lambda_

REPO_ROOT = Path(__file__).resolve().parents[1]

# The managed runtime's own boto3 predates parts of the InvokeHarness request (it rejected the
# per-invocation tools with ParamValidationError), so the project's pinned boto3 is bundled too.
RUNTIME_PACKAGES: tuple[str, ...] = (
    "PyJWT==2.15.1",
    "cryptography==50.0.2",
    "boto3==1.44.15",
    "botocore==1.44.15",
)
PACKAGE_DIRS = ("agent", "functions")


@jsii.implements(ILocalBundling)
class UvLocalBundling:
    def try_bundle(self, output_dir: str, *, image: DockerImage, **kwargs: object) -> bool:
        if RUNTIME_PACKAGES:
            subprocess.run(  # noqa: S603
                [  # noqa: S607
                    "uv",
                    "pip",
                    "install",
                    "--target",
                    output_dir,
                    "--python-platform",
                    "aarch64-manylinux2014",
                    "--python-version",
                    "3.13",
                    "--only-binary",
                    ":all:",
                    *RUNTIME_PACKAGES,
                ],
                check=True,
            )
        for name in PACKAGE_DIRS:
            source = REPO_ROOT / name
            if source.is_dir():
                shutil.copytree(
                    source,
                    Path(output_dir) / name,
                    ignore=shutil.ignore_patterns("__pycache__"),
                    dirs_exist_ok=True,
                )
        return True


def function_code() -> lambda_.Code:
    return lambda_.Code.from_asset(
        str(REPO_ROOT),
        bundling=BundlingOptions(
            image=DockerImage.from_registry("public.ecr.aws/sam/build-python3.13"),
            local=UvLocalBundling(),
            command=["echo", "local bundling only"],
        ),
        exclude=[".venv", ".git", "cdk.out", "infra/cdk.out", "node_modules", ".claude", "web"],
    )
