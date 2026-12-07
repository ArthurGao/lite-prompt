from collections.abc import Iterator

import pytest
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import PlainTextResponse
from starlette.routing import Route
from starlette.testclient import TestClient

from lite_prompt.server.guard import Guard, Served, is_loopback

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


# --- served mode (design §17.3) ---

PUBLIC = "https://prompts.example.org"
SECRET = "s" * 40
PROXIED = {"host": "prompts.example.org", "x-lite-prompt-proxy": SECRET}


def served_client(peer: str = "203.0.113.9") -> TestClient:
    routes = [Route("/x", echo, methods=["GET", "POST"]), Route("/api/health", echo)]
    guard = Guard(
        Starlette(routes=routes), origins=set(), token=TOKEN, served=Served(PUBLIC, SECRET)
    )
    return TestClient(guard, base_url=PUBLIC, client=(peer, 4000))


def test_served_proxied_read() -> None:
    r = served_client().get("/x", headers=PROXIED)
    assert r.status_code == 200 and r.text == "ok 0"


def test_served_with_explicit_default_port() -> None:
    r = served_client().get("/x", headers={**PROXIED, "host": "prompts.example.org:443"})
    assert r.status_code == 200


@pytest.mark.parametrize("secret", [None, "", "s" * 39, "S" * 40, SECRET + "x"])
def test_served_needs_the_proxy_secret(secret: str | None) -> None:
    headers = {"host": "prompts.example.org"}
    if secret is not None:
        headers["x-lite-prompt-proxy"] = secret
    r = served_client().get("/x", headers=headers)
    assert r.status_code == 403 and code(r) == "forbidden_proxy"


@pytest.mark.parametrize(
    "host", ["evil.example", "127.0.0.1:8780", "localhost", "prompts.example.org:8443", ""]
)
def test_served_foreign_host(host: str) -> None:
    r = served_client().get("/x", headers={**PROXIED, "host": host})
    assert r.status_code == 403 and code(r) == "forbidden_host"


@pytest.mark.parametrize(
    "origin",
    ["https://evil.example", "http://prompts.example.org", "http://127.0.0.1:8780", "null"],
)
def test_served_foreign_origin(origin: str) -> None:
    r = served_client().get("/x", headers={**PROXIED, "origin": origin})
    assert r.status_code == 403 and code(r) == "forbidden_origin"


def test_served_write_needs_public_origin_and_token() -> None:
    client = served_client()
    ok = {**PROXIED, "origin": PUBLIC, "x-lite-prompt-token": TOKEN}
    assert client.post("/x", headers=ok, content=b"{}").text == "ok 2"
    r = client.post("/x", headers={**PROXIED, "x-lite-prompt-token": TOKEN}, content=b"{}")
    assert r.status_code == 403 and code(r) == "forbidden_origin"
    r = client.post("/x", headers={**PROXIED, "origin": PUBLIC}, content=b"{}")
    assert r.status_code == 403 and code(r) == "missing_token"
    r = client.post("/x", headers=ok, content=b"a" * 5000)
    assert r.status_code == 413


def test_served_health_probe_from_loopback_needs_no_secret() -> None:
    """The container's own health check bypasses Caddy: loopback peer, loopback Host, no Origin."""
    r = served_client("127.0.0.1").get("/api/health", headers={"host": "127.0.0.1:8780"})
    assert r.status_code == 200


@pytest.mark.parametrize(
    ("peer", "path", "headers"),
    [
        ("203.0.113.9", "/api/health", {"host": "127.0.0.1:8780"}),  # not a loopback peer
        ("127.0.0.1", "/x", {"host": "127.0.0.1:8780"}),  # not the health path
        ("127.0.0.1", "/api/health", {"host": "evil.example"}),  # not a loopback Host
        ("127.0.0.1", "/api/health", {"host": "127.0.0.1", "origin": "http://127.0.0.1"}),
    ],
)
def test_served_health_bypass_is_narrow(peer: str, path: str, headers: dict[str, str]) -> None:
    r = served_client(peer).get(path, headers=headers)
    assert r.status_code == 403 and code(r) == "forbidden_proxy"


def test_served_health_probe_cannot_write() -> None:
    r = served_client("127.0.0.1").post("/api/health", headers={"host": "127.0.0.1"})
    assert r.status_code == 403 and code(r) == "forbidden_proxy"


def test_served_refuses_a_short_secret() -> None:
    with pytest.raises(ValueError, match="32"):
        Served(PUBLIC, "short")
