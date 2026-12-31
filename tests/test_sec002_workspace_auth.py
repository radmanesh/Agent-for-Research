"""SEC-002: the legacy developer UI must not answer without Host, Origin and secret checks."""

import asyncio
import os
import stat

import pytest
from fastapi import FastAPI, WebSocket
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from thesis_research.workspace import (
    READY_PATH,
    LocalAuthMiddleware,
    install_local_auth,
    remove_launch_page,
    write_launch_page,
)

PORT = 7860
BASE = f"http://127.0.0.1:{PORT}"
COOKIE = f"thesis_research_ui_{PORT}"
# TestClient ignores base_url for websockets, so name the bound address explicitly.
WS = f"ws://127.0.0.1:{PORT}/queue/join"
BOOTSTRAP = "fixture-bootstrap-not-a-real-secret-0123456789"
PROBE = "fixture-probe-not-a-real-secret-012345678901"
API = "/workspace/conversations"
EVIL_HOST = {"Host": "evil.example:7860"}
EVIL_ORIGIN = {"Origin": "https://evil.example"}


def build(redeemed=None):
    app = FastAPI()
    on_redeem = (lambda: redeemed.append(1)) if redeemed is not None else None
    assert install_local_auth(app, BOOTSTRAP, PORT, PROBE, on_redeem) == BOOTSTRAP

    @app.get(API)
    def conversations():
        return {"conversations": []}

    @app.post(API)
    def create():
        return {"id": "c1"}

    @app.get(READY_PATH + "/deeper")
    def deeper():
        return {"reached": True}

    @app.websocket("/queue/join")
    async def queue(ws: WebSocket):
        await ws.accept()
        await ws.send_text("ok")
        await ws.close()

    mounted = FastAPI()

    @mounted.get("/page")
    def page():
        return {"mounted": True}

    app.mount("/ui", mounted)
    return app


def bearer(secret):
    return {"Authorization": "Bearer " + secret}


def redeem(client, path=API, **extra):
    return client.get(path, params={"token": BOOTSTRAP, **extra})


@pytest.fixture
def anon():
    """A client that holds no secret yet."""
    with TestClient(build(), base_url=BASE, follow_redirects=False) as client:
        yield client


@pytest.fixture
def user(anon):
    """A browser that has opened the launch link: it holds the session cookie."""
    assert redeem(anon).status_code == 200
    assert anon.cookies.get(COOKIE)
    return anon


def test_no_secret_is_rejected_everywhere(anon):
    for path in (API, "/ui/page", "/", "/missing", READY_PATH):
        response = anon.get(path)
        assert response.status_code == 401, path
        assert response.headers["x-thesis-research-ui"] == "1"
    assert anon.post(API).status_code == 401


def test_wrong_secret_is_rejected(anon):
    assert anon.get(API, headers=bearer("x")).status_code == 401
    assert anon.get(API, params={"token": "wrong"}).status_code == 401
    anon.cookies.set(COOKIE, "wrong")
    assert anon.get(API).status_code == 401
    # A non-ASCII guess must fail closed rather than raise.
    assert anon.get(READY_PATH, headers={"Authorization": b"Bearer \xff"}).status_code == 401
    anon.cookies.clear()
    assert anon.get(API, headers={"Cookie": f"{COOKIE}=".encode() + b"\xff"}).status_code == 401


def test_session_cookie_authorises_routes_and_mounts(user):
    assert user.get(API).json() == {"conversations": []}
    assert user.get("/ui/page").json() == {"mounted": True}
    assert user.post(API, headers={"Origin": BASE}).status_code == 200
    assert user.get(API, headers={"Host": f"localhost:{PORT}"}).status_code == 200


@pytest.mark.parametrize(
    "host",
    ["evil.example:7860", "127.0.0.1:9999", "127.0.0.1", "localhost", "testserver", "127.0.0.1:7860.evil.example", ""],
)
def test_wrong_host_is_rejected_even_with_secrets(user, host):
    assert user.get(API, headers={"Host": host}).status_code == 403
    assert user.get(READY_PATH, headers={**bearer(PROBE), "Host": host}).status_code == 403


@pytest.mark.parametrize(
    "origin",
    ["https://evil.example", "null", f"http://localhost:{PORT}", f"https://127.0.0.1:{PORT}", "http://127.0.0.1:9999"],
)
def test_foreign_origin_is_rejected_even_with_secrets(user, origin):
    for method in (user.get, user.post):
        assert method(API, headers={"Origin": origin}).status_code == 403
    assert user.get(READY_PATH, headers={**bearer(PROBE), "Origin": origin}).status_code == 403


def test_redemption_answers_200_with_cookie_and_refresh(anon):
    response = redeem(anon, keep="1")
    # Not a redirect: a SameSite=Strict cookie would not follow one from file://.
    assert response.status_code == 200
    assert "location" not in response.headers
    assert response.headers["content-type"].startswith("text/html")
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["referrer-policy"] == "no-referrer"
    assert response.headers["x-content-type-options"] == "nosniff"
    cookie = response.headers["set-cookie"]
    assert cookie.startswith(f"{COOKIE}=")
    assert "HttpOnly" in cookie and "SameSite=Strict" in cookie and "Path=/" in cookie
    assert '<meta http-equiv="refresh" content="0;url=/workspace/conversations?keep=1">' in response.text
    assert 'href="/workspace/conversations?keep=1"' in response.text
    # The session secret is a third value, and no secret is echoed in the page.
    session = anon.cookies.get(COOKIE)
    assert len(session) >= 32 and session not in {BOOTSTRAP, PROBE}
    for secret in (BOOTSTRAP, PROBE, session):
        assert secret not in response.text
    for secret in (BOOTSTRAP, PROBE):
        assert secret not in str(response.headers)
    assert anon.get(API).status_code == 200
    # The session secret is cookie-only: not a Bearer, not a URL token.
    anon.cookies.clear()
    assert anon.get(API, headers=bearer(session)).status_code == 401
    assert anon.get(READY_PATH, headers=bearer(session)).status_code == 401
    assert anon.get(API, params={"token": session}).status_code == 401


def test_bootstrap_is_single_use_and_notifies_once():
    redeemed = []
    with TestClient(build(redeemed), base_url=BASE, follow_redirects=False) as client:
        assert redeem(client, path="/").status_code == 200
        assert redeemed == [1]
        client.cookies.clear()
        second = redeem(client)
        assert second.status_code == 401
        assert "set-cookie" not in second.headers
        assert redeem(client, path="/").status_code == 401
        assert redeemed == [1]


def test_failing_redeem_callback_does_not_break_redemption():
    app = FastAPI()
    install_local_auth(app, BOOTSTRAP, PORT, on_redeem=lambda: 1 / 0)
    with TestClient(app, base_url=BASE, follow_redirects=False) as client:
        assert redeem(client, path="/").status_code == 200
        assert redeem(client, path="/missing").status_code == 404  # cookie now held


def test_failed_attempts_do_not_burn_or_bypass_the_bootstrap(anon):
    assert anon.get("/", params={"token": "wrong"}).status_code == 401
    assert anon.get("/", params=[("token", BOOTSTRAP), ("token", BOOTSTRAP)]).status_code == 401
    assert anon.get("/", params={"token": BOOTSTRAP}, headers=EVIL_HOST).status_code == 403
    assert anon.get("/", params={"token": BOOTSTRAP}, headers=EVIL_ORIGIN).status_code == 403
    for method in (anon.post, anon.put, anon.delete, anon.head):
        response = method(API, params={"token": BOOTSTRAP})
        assert response.status_code == 401
        assert "set-cookie" not in response.headers
    assert redeem(anon, path="/").status_code == 200


def test_bootstrap_is_not_a_bearer_or_cookie(anon):
    assert anon.get(API, headers=bearer(BOOTSTRAP)).status_code == 401
    assert anon.get(READY_PATH, headers=bearer(BOOTSTRAP)).status_code == 401
    anon.cookies.set(COOKIE, BOOTSTRAP)
    assert anon.get(API).status_code == 401


def test_probe_bearer_only_answers_the_readiness_check(anon):
    ready = anon.get(READY_PATH, headers=bearer(PROBE))
    assert ready.status_code == 200 and ready.json() == {"ready": True}
    assert ready.headers["x-thesis-research-ui"] == "1"
    assert "set-cookie" not in ready.headers
    for path in (API, "/", "/ui/page", "/missing", READY_PATH + "/", READY_PATH + "/deeper", "/workspace/READY"):
        assert anon.get(path, headers=bearer(PROBE)).status_code == 401, path
    for method in (anon.post, anon.put, anon.delete, anon.head):
        assert method(READY_PATH, headers=bearer(PROBE)).status_code == 401
    assert anon.post(API, headers=bearer(PROBE)).status_code == 401
    # Not a URL token and not a cookie either.
    response = anon.get(API, params={"token": PROBE})
    assert response.status_code == 401 and "set-cookie" not in response.headers
    anon.cookies.set(COOKIE, PROBE)
    assert anon.get(API).status_code == 401


def test_bearer_is_disabled_unless_configured():
    app = FastAPI()
    bootstrap = install_local_auth(app, None, PORT)
    with TestClient(app, base_url=BASE, follow_redirects=False) as client:
        for guess in ("", "None", bootstrap):
            assert client.get(READY_PATH, headers=bearer(guess)).status_code == 401
        assert client.get(READY_PATH, headers={"Authorization": "Bearer"}).status_code == 401
    with pytest.raises(ValueError):
        install_local_auth(FastAPI(), BOOTSTRAP, PORT, BOOTSTRAP)


def refresh_target(path: str) -> str:
    """Drive the gate with a raw ASGI scope: HTTP clients normalise hostile paths."""
    sent = []

    async def app(scope, receive, send):
        raise AssertionError("request reached the app")

    async def send(message):
        sent.append(message)

    gate = LocalAuthMiddleware(app, bootstrap=BOOTSTRAP, port=PORT)
    scope = {
        "type": "http",
        "method": "GET",
        "path": path,
        "query_string": f"token={BOOTSTRAP}&q=%22%3E%3Cscript%3E".encode(),
        "headers": [(b"host", f"127.0.0.1:{PORT}".encode())],
    }
    asyncio.run(gate(scope, None, send))
    assert sent[0]["status"] == 200
    body = sent[1]["body"].decode()
    assert "<script" not in body and BOOTSTRAP not in body
    target = body.split('content="0;url=', 1)[1].split('"', 1)[0]
    assert f'href="{target}"' in body
    return target.removesuffix("?q=%22%3E%3Cscript%3E")


@pytest.mark.parametrize(
    "path",
    [
        "//evil.example",
        "//evil.example/%2f..",
        "/\\evil.example",
        "\\\\evil.example",
        "/ok\r\nSet-Cookie: x=1",
        "/ok\nLocation: https://evil.example",
        "https://evil.example/",
        "evil.example",
        "",
    ],
)
def test_hostile_refresh_paths_are_normalised_to_root(path):
    assert refresh_target(path) == "/"


def test_ordinary_refresh_paths_are_kept_and_encoded():
    assert refresh_target("/") == "/"
    assert refresh_target(API) == API
    assert refresh_target("/a b/\u4e2d") == "/a%20b/%E4%B8%AD"
    assert refresh_target('/a";url=https://evil.example') == "/a%22%3Burl%3Dhttps%3A//evil.example"


def test_websocket_requires_session_cookie_and_own_origin(anon):
    def refused(headers):
        with pytest.raises(WebSocketDisconnect):
            with anon.websocket_connect(WS, headers=headers):
                pass

    refused({})
    refused({**bearer(PROBE), "Origin": BASE})
    refused({"Cookie": f"{COOKIE}={BOOTSTRAP}", "Origin": BASE})
    assert redeem(anon).status_code == 200
    session = anon.cookies.get(COOKIE)
    anon.cookies.clear()
    cookie = {"Cookie": f"{COOKIE}={session}"}
    refused({**cookie, **EVIL_ORIGIN})
    refused({**cookie, **EVIL_HOST})
    with anon.websocket_connect(WS, headers={**cookie, "Origin": BASE}) as ws:
        assert ws.receive_text() == "ok"


def test_missing_token_generates_one_instead_of_disabling_auth():
    first = FastAPI()
    second = FastAPI()
    a = install_local_auth(first)
    b = install_local_auth(second, "")
    assert a != b and len(a) >= 32 and len(b) >= 32
    with TestClient(first, base_url=BASE, follow_redirects=False) as client:
        assert client.get("/").status_code == 401
        assert client.get("/", headers=bearer("")).status_code == 401
        assert client.get("/", params={"token": a}).status_code == 200


posix_only = pytest.mark.skipif(os.name != "posix", reason="POSIX mode bits")
URL = f"{BASE}/?token={BOOTSTRAP}&x=%22%3E"


@posix_only
def test_launch_page_is_owner_only_in_a_private_directory():
    old = os.umask(0)  # the mode must not depend on a friendly umask
    try:
        page = write_launch_page(URL)
    finally:
        os.umask(old)
    try:
        assert page.name == "open.html"
        assert stat.S_IMODE(os.lstat(page).st_mode) == 0o600
        assert stat.S_IMODE(os.lstat(page.parent).st_mode) == 0o700
        assert os.lstat(page).st_uid == os.getuid()
        text = page.read_text()
        target = f"{BASE}/?token={BOOTSTRAP}&amp;x=%22%3E"
        assert f'<meta http-equiv="refresh" content="0;url={target}">' in text
        assert f'href="{target}"' in text
        assert BOOTSTRAP not in str(page) and BOOTSTRAP not in page.as_uri()
    finally:
        remove_launch_page(page)
    assert not page.exists() and not page.parent.exists()
    remove_launch_page(page)  # best effort: a second call is harmless


@posix_only
def test_launch_page_refuses_shared_directories_and_existing_files(tmp_path):
    shared = tmp_path / "shared"
    shared.mkdir(mode=0o755)
    os.chmod(shared, 0o755)
    with pytest.raises(PermissionError):
        write_launch_page(URL, shared)
    assert not (shared / "open.html").exists()

    private = tmp_path / "private"
    private.mkdir(mode=0o700)
    os.chmod(private, 0o700)
    link = tmp_path / "link"
    link.symlink_to(private, target_is_directory=True)
    with pytest.raises(PermissionError):
        write_launch_page(URL, link)

    (private / "open.html").symlink_to(tmp_path / "elsewhere")
    with pytest.raises(OSError):
        write_launch_page(URL, private)
    assert not (tmp_path / "elsewhere").exists()
    (private / "open.html").unlink()

    page = write_launch_page(URL, private)
    assert stat.S_IMODE(os.lstat(page).st_mode) == 0o600
    with pytest.raises(FileExistsError):
        write_launch_page(URL, private)
