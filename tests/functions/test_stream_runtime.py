"""The streaming runtime loop, against a fake Runtime API."""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any, ClassVar

import pytest

from functions import stream_runtime
from functions.invoke import Response


class FakeRuntime(BaseHTTPRequestHandler):
    posts: ClassVar[list[dict[str, Any]]] = []

    def log_message(self, format: str, *args: Any) -> None:
        return

    def do_GET(self) -> None:
        body = json.dumps({"rawPath": "/api/x"}).encode()
        self.send_response(200)
        self.send_header("Lambda-Runtime-Aws-Request-Id", "req-1")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _chunked_body(self) -> bytes:
        data = b""
        while True:
            size = int(self.rfile.readline().strip() or b"0", 16)
            if size == 0:
                self.rfile.readline()
                return data
            data += self.rfile.read(size)
            self.rfile.readline()

    def do_POST(self) -> None:
        if self.headers.get("Transfer-Encoding") == "chunked":
            body = self._chunked_body()
        else:
            body = self.rfile.read(int(self.headers.get("Content-Length", "0")))
        type(self).posts.append({"path": self.path, "headers": dict(self.headers), "body": body})
        self.send_response(202)
        self.send_header("Content-Length", "0")
        self.end_headers()


@pytest.fixture
def runtime(monkeypatch: pytest.MonkeyPatch) -> Any:
    FakeRuntime.posts = []
    server = HTTPServer(("127.0.0.1", 0), FakeRuntime)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    monkeypatch.setenv("AWS_LAMBDA_RUNTIME_API", f"127.0.0.1:{server.server_port}")
    yield FakeRuntime
    server.shutdown()


def test_response_is_posted_chunked_with_prelude_and_nul_bytes(runtime: Any) -> None:
    def handle(event: dict[str, Any]) -> Response:
        assert event["rawPath"] == "/api/x"
        return Response(200, {"content-type": "text/event-stream"}, stream=iter([b"one", b"two"]))

    stream_runtime.serve_one(handle)
    post = runtime.posts[0]
    assert post["path"] == "/2018-06-01/runtime/invocation/req-1/response"
    headers = {k.lower(): v for k, v in post["headers"].items()}
    assert headers["lambda-runtime-function-response-mode"] == "streaming"
    assert headers["transfer-encoding"] == "chunked"
    assert headers["content-type"] == "application/vnd.awslambda.http-integration-response"
    prelude, _, rest = post["body"].partition(b"\x00" * 8)
    assert json.loads(prelude) == {
        "statusCode": 200,
        "headers": {"content-type": "text/event-stream"},
    }
    assert rest == b"onetwo"


def test_exception_before_the_response_posts_an_error(runtime: Any) -> None:
    def handle(event: dict[str, Any]) -> Response:
        raise ValueError("secret detail")

    stream_runtime.serve_one(handle)
    post = runtime.posts[0]
    assert post["path"] == "/2018-06-01/runtime/invocation/req-1/error"
    assert json.loads(post["body"]) == {"errorType": "ValueError", "errorMessage": "internal"}
    assert b"secret" not in post["body"]
