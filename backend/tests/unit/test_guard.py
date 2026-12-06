from collections.abc import Iterator

import pytest
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import PlainTextResponse
from starlette.routing import Route
from starlette.testclient import TestClient

from lite_prompt.server.guard import Guard, is_loopback

ORIGIN = "http://127.0.0.1:8780"
TOKEN = "t0ken"


async def echo(request: Request) -> PlainTextResponse:
    body = await request.body()
    return PlainTextResponse(f"ok {len(body)}")


@pytest.fixture
def client() -> TestClient:
    app = Starlette(routes=[Route("/x", echo, methods=["GET", "POST"])])
    return TestClient(Guard(app, origins={ORIGIN}, token=TOKEN), base_url="http://127.0.0.1:8780")


def code(response: object) -> str:
    return response.json()["error"]["code"]  # type: ignore[attr-defined, no-any-return]


def test_foreign_host(client: TestClient) -> None:
    r = client.get("/x", headers={"host": "evil.example"})
    assert r.status_code == 403 and code(r) == "forbidden_host"


def test_foreign_origin_on_read(client: TestClient) -> None:
    r = client.get("/x", headers={"origin": "https://evil.example"})
    assert r.status_code == 403 and code(r) == "forbidden_origin"


def test_null_origin(client: TestClient) -> None:
    assert client.get("/x", headers={"origin": "null"}).status_code == 403


def test_loopback_read(client: TestClient) -> None:
    assert client.get("/x").text == "ok 0"


def test_ipv6_loopback_host(client: TestClient) -> None:
    assert client.get("/x", headers={"host": "[::1]:8780"}).status_code == 200


def test_write_without_token(client: TestClient) -> None:
    r = client.post("/x", headers={"origin": ORIGIN}, content=b"{}")
    assert r.status_code == 403 and code(r) == "missing_token"


def test_write_wrong_token(client: TestClient) -> None:
    r = client.post("/x", headers={"origin": ORIGIN, "x-lite-prompt-token": "nope"}, content=b"{}")
    assert r.status_code == 403 and code(r) == "missing_token"


def test_write_from_other_loopback_page(client: TestClient) -> None:
    headers = {"origin": "http://127.0.0.1:9999", "x-lite-prompt-token": TOKEN}
    r = client.post("/x", headers=headers, content=b"{}")
    assert r.status_code == 403 and code(r) == "forbidden_origin"


WRITE = {"origin": ORIGIN, "x-lite-prompt-token": TOKEN}


def test_declared_body_too_large(client: TestClient) -> None:
    r = client.post("/x", headers=WRITE, content=b"a" * 5000)
    assert r.status_code == 413 and code(r) == "too_large"


def test_streamed_body_too_large(client: TestClient) -> None:
    def chunks() -> Iterator[bytes]:
        for _ in range(5):
            yield b"a" * 1000

    r = client.post("/x", headers=WRITE, content=chunks())
    assert r.status_code == 413 and code(r) == "too_large"


def test_understated_length_too_large(client: TestClient) -> None:
    def chunks() -> Iterator[bytes]:
        yield b"a" * 5000

    r = client.post("/x", headers={**WRITE, "content-length": "10"}, content=chunks())
    assert r.status_code == 413 and code(r) == "too_large"


def test_small_write_passes(client: TestClient) -> None:
    r = client.post("/x", headers=WRITE, content=b"a" * 100)
    assert r.status_code == 200 and r.text == "ok 100"


@pytest.mark.parametrize("host", ["127.0.0.1", "::1", "localhost", "127.0.0.2"])
def test_is_loopback(host: str) -> None:
    assert is_loopback(host)


@pytest.mark.parametrize("host", ["0.0.0.0", "::", "192.168.1.10", "example.com", ""])
def test_not_loopback(host: str) -> None:
    assert not is_loopback(host)
