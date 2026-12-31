"""SEC-003: clients must authenticate the backend before sending the pairing token."""

import asyncio
import hashlib
import hmac
import io
import json
import struct

import httpx
import pytest
from fastapi.testclient import TestClient

from zotero_research import PROTOCOL, SERVICE_ID, browser_host
from zotero_research.api import create_app
from zotero_research.backend_proof import backend_proof, new_nonce, proves_backend
from zotero_research.paths import atomic_json
from zotero_research.tool_client import BackendUnavailable, ToolClient

TOKEN = "fixture-pairing-token-0123456789"
PORT = 23951
NONCE = "ab" * 32
# Starlette's TestClient reports this as the listening socket.
TEST_SERVER_PORT = 80


def expected(token, port, nonce):
    message = f"zotero-research-agent/backend-proof/v1\n{port}\n{nonce}".encode()
    return hmac.new(token.encode(), message, hashlib.sha256).hexdigest()


@pytest.fixture
def api(tmp_path, monkeypatch):
    monkeypatch.setenv("ZRA_HOME", str(tmp_path))
    with TestClient(create_app(TOKEN, runtime_factory=lambda *_: None)) as client:
        yield client


def test_proof_needs_no_token_and_is_the_documented_hmac(api):
    response = api.get("/v1/proof", params={"nonce": NONCE})
    assert response.status_code == 200
    assert response.json() == {"proof": expected(TOKEN, TEST_SERVER_PORT, NONCE)}
    assert response.headers["cache-control"] == "no-store"
    assert TOKEN not in response.text
    assert backend_proof(TOKEN, TEST_SERVER_PORT, NONCE) == response.json()["proof"]
    other = api.get("/v1/proof", params={"nonce": "cd" * 32}).json()["proof"]
    assert other != response.json()["proof"]


def test_proof_port_comes_from_the_socket_not_the_request(api):
    response = api.get(
        "/v1/proof", params={"nonce": NONCE}, headers={"Host": "127.0.0.1:40000"}
    )
    assert response.json() == {"proof": expected(TOKEN, TEST_SERVER_PORT, NONCE)}


@pytest.mark.parametrize(
    "nonce",
    [
        None,
        "",
        "ab" * 31,
        "ab" * 33,
        "AB" * 32,
        "zz" * 32,
        "ab" * 31 + "a\n",
        " " + "ab" * 32,
    ],
)
def test_malformed_nonce_is_rejected(api, nonce):
    response = api.get("/v1/proof", params={} if nonce is None else {"nonce": nonce})
    assert response.status_code == 422
    assert "proof" not in response.json()


def test_proof_keeps_host_and_origin_checks(api):
    params = {"nonce": NONCE}
    assert (
        api.get("/v1/proof", params=params, headers={"Host": "evil.test"}).status_code
        == 403
    )
    assert (
        api.get(
            "/v1/proof", params=params, headers={"Origin": "https://evil.test"}
        ).status_code
        == 403
    )


def test_only_get_proof_is_exempt_from_the_token(api):
    assert api.post("/v1/proof", params={"nonce": NONCE}).status_code == 401
    assert api.get("/v1/proof/extra", params={"nonce": NONCE}).status_code == 401
    assert api.get("/v1/health").status_code == 401
    assert api.get("/v1/browser").status_code == 401
    assert api.post("/v1/update/prepare", json={}).status_code == 401
    assert (
        api.get("/v1/health", headers={"Authorization": "Bearer wrong"}).status_code
        == 401
    )
    assert (
        api.get("/v1/health", headers={"Authorization": "Bearer " + TOKEN}).status_code
        == 200
    )


def test_proof_is_answered_while_the_upgrade_gate_drains(tmp_path, monkeypatch):
    monkeypatch.setenv("ZRA_HOME", str(tmp_path))
    app = create_app(TOKEN, runtime_factory=lambda *_: None, shutdown=lambda: None)
    with TestClient(app) as client:
        from zotero_research import VERSION

        major, minor, patch = VERSION.split(".")
        prepared = client.post(
            "/v1/update/prepare",
            headers={"Authorization": "Bearer " + TOKEN},
            json={
                "expected_version": VERSION,
                "target_version": f"{major}.{minor}.{int(patch) + 1}",
            },
        )
        assert prepared.status_code == 200
        assert client.get("/v1/proof", params={"nonce": NONCE}).status_code == 200


def test_proves_backend_rejects_everything_but_the_exact_proof():
    good = expected(TOKEN, PORT, NONCE)
    ok = lambda status, body: httpx.Response(status, json=body)
    assert proves_backend(ok(200, {"proof": good}), TOKEN, PORT, NONCE)
    assert not proves_backend(ok(200, {"proof": good}), TOKEN, PORT + 1, NONCE)
    assert not proves_backend(ok(200, {"proof": good}), TOKEN + "x", PORT, NONCE)
    assert not proves_backend(ok(200, {"proof": good}), TOKEN, PORT, "cd" * 32)
    assert not proves_backend(ok(201, {"proof": good}), TOKEN, PORT, NONCE)
    assert not proves_backend(ok(404, {"detail": "Not Found"}), TOKEN, PORT, NONCE)
    for body in (
        {},
        {"proof": None},
        {"proof": 1},
        {"proof": "é" * 64},
        [good],
        None,
        good,
    ):
        assert not proves_backend(ok(200, body), TOKEN, PORT, NONCE)
    assert not proves_backend(httpx.Response(200, text="not json"), TOKEN, PORT, NONCE)
    assert len(new_nonce()) == 64 and new_nonce() != new_nonce()


def home(tmp_path):
    atomic_json(
        tmp_path / "endpoint.json",
        {"service": SERVICE_ID, "protocol": PROTOCOL, "port": PORT},
    )
    atomic_json(
        tmp_path / "pairing.json",
        {"service": SERVICE_ID, "protocol": PROTOCOL, "token": TOKEN},
    )
    return tmp_path


def proof_answer(kind, request):
    nonce = request.url.params.get("nonce", "")
    if kind == "real":
        return httpx.Response(200, json={"proof": expected(TOKEN, PORT, nonce)})
    if kind == "wrong_key":
        return httpx.Response(
            200, json={"proof": expected("attacker-guess", PORT, nonce)}
        )
    if kind == "relayed_other_port":
        return httpx.Response(200, json={"proof": expected(TOKEN, 40000, nonce)})
    if kind == "old_backend_401":
        # A runtime without the route: its token check runs before routing.
        return httpx.Response(401, json={"detail": "请在 Zotero 中配对本地运行组件"})
    if kind == "missing_route":
        return httpx.Response(404, json={"detail": "Not Found"})
    if kind == "echo":
        return httpx.Response(200, json={"proof": nonce})
    if kind == "garbage":
        return httpx.Response(200, text="<html>hello</html>")
    if kind == "redirect":
        return httpx.Response(
            302, headers={"Location": "http://127.0.0.1:40000/v1/proof"}
        )
    raise httpx.ConnectError("refused", request=request)


FAKES = [
    "wrong_key",
    "relayed_other_port",
    "old_backend_401",
    "missing_route",
    "echo",
    "garbage",
    "redirect",
    "refused",
]


def recording_handler(kind, seen):
    def handler(request):
        seen.append(request)
        if request.url.path == "/v1/proof":
            return proof_answer(kind, request)
        return httpx.Response(
            200,
            json={
                "service": SERVICE_ID,
                "protocol": PROTOCOL,
                "capabilities": ["research_tools_v1"],
                "session_id": "s1",
            },
        )

    return handler


def assert_token_never_sent(seen):
    assert seen, "the client should at least have challenged the peer"
    for request in seen:
        assert request.url.path == "/v1/proof"
        assert "authorization" not in request.headers
        assert TOKEN not in str(request.url)
        assert TOKEN.encode() not in request.content
        assert request.url.host == "127.0.0.1" and request.url.port == PORT


def patch_async_client(monkeypatch, kind, seen):
    original = httpx.AsyncClient
    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda **kw: original(
            transport=httpx.MockTransport(recording_handler(kind, seen)), **kw
        ),
    )


def test_tool_client_sends_the_token_only_after_a_valid_proof(tmp_path, monkeypatch):
    seen = []
    patch_async_client(monkeypatch, "real", seen)
    value = asyncio.run(ToolClient(root=home(tmp_path)).health())
    assert value["service"] == SERVICE_ID
    assert [r.url.path for r in seen] == ["/v1/proof", "/v1/health"]
    assert "authorization" not in seen[0].headers
    assert len(seen[0].url.params["nonce"]) == 64
    assert seen[1].headers["authorization"] == "Bearer " + TOKEN


@pytest.mark.parametrize("kind", FAKES)
def test_tool_client_withholds_the_token_from_an_unproven_peer(
    kind, tmp_path, monkeypatch
):
    seen = []
    patch_async_client(monkeypatch, kind, seen)
    message = (
        "backend_update_required"
        if kind in {"old_backend_401", "missing_route"}
        else "backend_unreachable"
    )
    with pytest.raises(BackendUnavailable, match=message):
        asyncio.run(ToolClient(root=home(tmp_path)).health())
    assert_token_never_sent(seen)


def frame(value):
    raw = json.dumps(value).encode()
    return struct.pack("<I", len(raw)) + raw


def run_browser_host(monkeypatch, tmp_path, handler, frames=None):
    original = httpx.Client
    monkeypatch.setattr(browser_host, "home", lambda: home(tmp_path))
    monkeypatch.setattr(
        httpx,
        "Client",
        lambda **kw: original(transport=httpx.MockTransport(handler), **kw),
    )

    class Stream:
        def __init__(self, data=b""):
            self.buffer = io.BytesIO(data)

    out = Stream()
    frames = frames or [{"type": "hello"}]
    monkeypatch.setattr(
        browser_host.sys, "stdin", Stream(b"".join(frame(f) for f in frames))
    )
    monkeypatch.setattr(browser_host.sys, "stdout", out)
    browser_host.main()
    out.buffer.seek(0)
    messages = []
    while (message := browser_host.read_frame(out.buffer)) is not None:
        messages.append(message)
    return messages


@pytest.mark.parametrize("kind", FAKES)
def test_browser_host_withholds_the_token_from_an_unproven_peer(
    kind, tmp_path, monkeypatch
):
    seen = []
    messages = run_browser_host(monkeypatch, tmp_path, recording_handler(kind, seen))
    assert messages == [{"error": "请先启动 Zotero 的研究运行组件"}]
    assert_token_never_sent(seen)


def test_browser_host_proves_the_peer_before_every_authenticated_request(
    tmp_path, monkeypatch
):
    seen = []
    messages = run_browser_host(
        monkeypatch,
        tmp_path,
        recording_handler("real", seen),
        [{"type": "hello"}, {"type": "state"}, {"type": "result"}],
    )
    assert messages[0] == {"connected": True}
    authorized = [i for i, r in enumerate(seen) if "authorization" in r.headers]
    assert [seen[i].url.path for i in authorized[:3]] == [
        "/v1/browser/hello",
        "/v1/browser/s1/state",
        "/v1/browser/s1/result",
    ]
    for i in authorized:
        assert seen[i].headers["authorization"] == "Bearer " + TOKEN
        assert seen[i - 1].url.path == "/v1/proof"
        assert "authorization" not in seen[i - 1].headers
    nonces = [r.url.params["nonce"] for r in seen if r.url.path == "/v1/proof"]
    assert len(nonces) == len(set(nonces)) >= 4


@pytest.mark.parametrize("kind", FAKES)
def test_browser_host_withholds_the_token_after_a_mid_session_takeover(
    kind, tmp_path, monkeypatch
):
    """The backend dies after hello and another process binds its port."""
    before, after = [], []
    real = recording_handler("real", before)
    fake = recording_handler(kind, after)

    def handler(request):
        if any(r.url.path == "/v1/browser/hello" for r in before):
            return fake(request)
        return real(request)

    messages = run_browser_host(
        monkeypatch, tmp_path, handler, [{"type": "hello"}, {"type": "state"}]
    )
    assert messages[0] == {"connected": True}
    assert "error" in messages[-1]
    assert [r.url.path for r in before] == [
        "/v1/proof",
        "/v1/proof",
        "/v1/browser/hello",
    ]
    # The state call and the final disconnect each challenged the impostor.
    assert len(after) >= 2
    assert_token_never_sent(after)
