"""A small custom Lambda runtime loop that streams every response.

The managed Python runtime cannot stream a Function URL response, so a wrapper script starts
this loop instead of the managed bootstrap. It reads each invocation from the Runtime API, calls
`functions.invoke.handle`, and posts the answer in streaming mode: a JSON prelude, eight NUL
bytes, then the body chunk by chunk as it is produced. Nothing here logs a header or a body.
"""

from __future__ import annotations

import http.client
import json
import os
import sys
from collections.abc import Iterator
from typing import Any

PRELUDE_SEPARATOR = b"\x00" * 8
BASE = "/2018-06-01/runtime"


def _connection() -> http.client.HTTPConnection:
    host, _, port = os.environ["AWS_LAMBDA_RUNTIME_API"].partition(":")
    return http.client.HTTPConnection(host, int(port or 80), timeout=None)


def _post_json(path: str, payload: dict[str, str]) -> None:
    connection = _connection()
    try:
        connection.request(
            "POST", path, body=json.dumps(payload), headers={"Content-Type": "application/json"}
        )
        connection.getresponse().read()
    finally:
        connection.close()


def _body(prelude: dict[str, Any], chunks: Iterator[bytes]) -> Iterator[bytes]:
    yield json.dumps(prelude).encode() + PRELUDE_SEPARATOR
    for chunk in chunks:
        if chunk:
            yield chunk


def post_response(request_id: str, prelude: dict[str, Any], chunks: Iterator[bytes]) -> None:
    connection = _connection()
    try:
        connection.request(
            "POST",
            f"{BASE}/invocation/{request_id}/response",
            body=_body(prelude, chunks),
            headers={
                "Lambda-Runtime-Function-Response-Mode": "streaming",
                "Transfer-Encoding": "chunked",
                "Content-Type": "application/vnd.awslambda.http-integration-response",
            },
            encode_chunked=True,
        )
        connection.getresponse().read()
    finally:
        connection.close()


def _next_invocation() -> tuple[str, dict[str, Any]]:
    connection = _connection()
    try:
        connection.request("GET", f"{BASE}/invocation/next")
        response = connection.getresponse()
        request_id = response.getheader("Lambda-Runtime-Aws-Request-Id", "")
        return request_id, json.loads(response.read())
    finally:
        connection.close()


def serve_one(handle: Any) -> None:
    request_id, event = _next_invocation()
    try:
        response = handle(event)
        prelude = {"statusCode": response.status, "headers": response.headers}
        chunks = response.chunks()
    except Exception as error:
        _post_json(
            f"{BASE}/invocation/{request_id}/error",
            {"errorType": type(error).__name__, "errorMessage": "internal"},
        )
        return
    try:
        post_response(request_id, prelude, chunks)
    except Exception as error:
        print(json.dumps({"response_failed": type(error).__name__}))


def main() -> None:
    try:
        from functions.invoke import handle
    except Exception as error:
        _post_json(
            f"{BASE}/init/error",
            {"errorType": type(error).__name__, "errorMessage": "internal"},
        )
        sys.exit(1)
    while True:
        serve_one(handle)


if __name__ == "__main__":
    main()
