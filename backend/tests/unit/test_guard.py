from collections.abc import Iterator

import pytest
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import PlainTextResponse
from starlette.routing import Route
from starlette.testclient import TestClient

from lite_prompt.server.guard import MAX_BODY, Guard, Served, is_loopback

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


@pytest.fixture
def repo_client() -> TestClient:
    app = Starlette(
        routes=[
            Route("/api/repos/{rid}/draft/{op}", echo, methods=["POST"]),
            Route("/api/repos/{rid}/draft/{op}/extra", echo, methods=["POST"]),
            Route("/api/repos/{rid}/assist", echo, methods=["POST"]),
            Route("/api/repos/{rid}/refresh", echo, methods=["POST"]),
        ]
    )
    # the guard has no route knowledge: the app names each path's limit (its own, lookalikes
    # included, is tested in tests/integration/test_drafts_api.py and test_assist_api.py)
    limits = {
        "/api/repos/x/draft/diff": 512 * 1024,
        "/api/repos/x/draft/patch": 512 * 1024,
        "/api/repos/x/assist": 640 * 1024,
    }
    guard = Guard(
        app, origins={ORIGIN}, token=TOKEN, body_limit=lambda path: limits.get(path, MAX_BODY)
    )
    return TestClient(guard, base_url="http://127.0.0.1:8780")


def test_draft_body_allows_512k(repo_client: TestClient) -> None:
    r = repo_client.post("/api/repos/x/draft/diff", headers=WRITE, content=b"a" * (500 * 1024))
    assert r.status_code == 200 and r.text == f"ok {500 * 1024}"


def test_assist_body_allows_512k_and_more(repo_client: TestClient) -> None:
    r = repo_client.post("/api/repos/x/assist", headers=WRITE, content=b"a" * (512 * 1024))
    assert r.status_code == 200 and r.text == f"ok {512 * 1024}"


def test_a_path_may_take_its_own_limit(repo_client: TestClient) -> None:
    """The limit the app names for the path, to the byte, declared or streamed."""
    at_cap = repo_client.post("/api/repos/x/assist", headers=WRITE, content=b"a" * (640 * 1024))
    assert at_cap.status_code == 200 and at_cap.text == f"ok {640 * 1024}"
    over = repo_client.post("/api/repos/x/assist", headers=WRITE, content=b"a" * (640 * 1024 + 1))
    assert over.status_code == 413 and code(over) == "too_large"
    assert "655360" in over.json()["error"]["message"]

    def chunks() -> Iterator[bytes]:
        for _ in range(641):
            yield b"a" * 1024

    streamed = repo_client.post(
        "/api/repos/x/assist", headers={**WRITE, "content-length": "10"}, content=chunks()
    )
    assert streamed.status_code == 413 and code(streamed) == "too_large"


def test_draft_body_caps_at_512k(repo_client: TestClient) -> None:
    r = repo_client.post("/api/repos/x/draft/diff", headers=WRITE, content=b"a" * (513 * 1024))
    assert r.status_code == 413 and code(r) == "too_large"
    assert "524288" in r.json()["error"]["message"]


def test_draft_streamed_body_caps_at_512k(repo_client: TestClient) -> None:
    def chunks() -> Iterator[bytes]:
        for _ in range(513):
            yield b"a" * 1024

    r = repo_client.post(
        "/api/repos/x/draft/patch", headers={**WRITE, "content-length": "10"}, content=chunks()
    )
    assert r.status_code == 413 and code(r) == "too_large"


def test_other_post_keeps_4k(repo_client: TestClient) -> None:
    r = repo_client.post("/api/repos/x/refresh", headers=WRITE, content=b"a" * 5000)
    assert r.status_code == 413 and code(r) == "too_large"
    assert "4096" in r.json()["error"]["message"]


def test_lookalike_path_keeps_4k(repo_client: TestClient) -> None:
    r = repo_client.post("/api/repos/x/draft/diff/extra", headers=WRITE, content=b"a" * 5000)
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


# --- split deployment (design §17.6): the page on another origin calls the API with basic auth

PAGE = "https://lite-prompt.vercel.app"


def split_client() -> TestClient:
    routes = [Route("/x", echo, methods=["GET", "POST"])]
    served = Served(PUBLIC, SECRET, cors_origin=PAGE)
    return TestClient(
        Guard(Starlette(routes=routes), origins=set(), token=TOKEN, served=served), base_url=PUBLIC
    )


PREFLIGHT = {
    **PROXIED,
    "origin": PAGE,
    "access-control-request-method": "POST",
    "access-control-request-headers": "authorization",
}


def test_preflight_from_the_page_origin() -> None:
    r = split_client().options("/x", headers=PREFLIGHT)
    assert r.status_code == 204
    assert r.headers["access-control-allow-origin"] == PAGE
    assert r.headers["access-control-allow-methods"] == "GET, POST"
    assert r.headers["access-control-allow-headers"] == "Authorization, Content-Type"
    assert r.headers["access-control-max-age"] == "600"
    assert r.headers["vary"] == "Origin"
    assert "access-control-allow-credentials" not in r.headers


def test_reads_from_the_page_origin_carry_cors_headers() -> None:
    r = split_client().get("/x", headers={**PROXIED, "origin": PAGE})
    assert (r.status_code, r.text) == (200, "ok 0")
    assert r.headers["access-control-allow-origin"] == PAGE
    assert r.headers["vary"] == "Origin"


def test_writes_from_the_page_origin_need_no_page_token() -> None:
    r = split_client().post("/x", headers={**PROXIED, "origin": PAGE}, content=b"{}")
    assert (r.status_code, r.text) == (200, "ok 2")
    assert r.headers["access-control-allow-origin"] == PAGE


def test_the_public_origin_still_needs_the_token() -> None:
    r = split_client().post("/x", headers={**PROXIED, "origin": PUBLIC}, content=b"{}")
    assert r.status_code == 403 and code(r) == "missing_token"
    assert "access-control-allow-origin" not in r.headers


def test_other_origins_get_no_cors() -> None:
    client = split_client()
    evil = "https://evil.example"
    assert client.options("/x", headers={**PREFLIGHT, "origin": evil}).status_code == 403
    r = client.get("/x", headers={**PROXIED, "origin": evil})
    assert r.status_code == 403 and "access-control-allow-origin" not in r.headers


def test_page_origin_still_needs_the_proxy() -> None:
    unproxied = {k: v for k, v in PREFLIGHT.items() if k != "x-lite-prompt-proxy"}
    assert split_client().options("/x", headers=unproxied).status_code == 403


def test_without_cors_origin_no_preflight_is_granted() -> None:
    r = served_client().options("/x", headers={**PREFLIGHT, "origin": PUBLIC})
    assert "access-control-allow-origin" not in r.headers
