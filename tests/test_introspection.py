"""The regular check, against a small made-up provider."""

import asyncio
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs

import pytest

from backchannel_logout import CheckFailed, Introspection, LogoutReceiver


@pytest.fixture
def provider():
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            form = parse_qs(self.rfile.read(int(self.headers["Content-Length"])).decode())
            server.asked.append((self.headers["Authorization"], form["token"][0]))
            time.sleep(.05)
            self.send_response(server.status)
            self.send_header("Location", server.url + "/elsewhere")
            self.end_headers()
            self.wfile.write(server.answer)

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.url = f"http://127.0.0.1:{server.server_port}"
    server.asked, server.status, server.answer = [], 200, b'{"active": true}'
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server
    server.shutdown()
    server.server_close()


def check(provider, **options):
    return Introspection(provider.url, "api", "s:e/cret", **options)


def test_asks_once_per_period_and_notices_the_end(provider):
    async def run():
        recheck = check(provider, every_seconds=.5)
        assert all(await asyncio.gather(*(recheck.is_active("t") for _ in range(20))))
        assert len(provider.asked) == 1
        provider.answer = b'{"active": false}'
        assert await recheck.is_active("t")  # still the old answer
        await asyncio.sleep(.5)
        assert not await recheck.is_active("t")
        assert not await recheck.is_active("t")
        assert len(provider.asked) == 2
    asyncio.run(run())


def test_sends_the_client_login_encoded(provider):
    asyncio.run(check(provider).is_active("t"))
    assert provider.asked == [("Basic YXBpOnMlM0FlJTJGY3JldA==", "t")]


@pytest.mark.parametrize(("status", "answer"), [
    (401, b"{}"), (500, b"x"), (302, b""), (200, b"not json"), (200, b"[]"), (200, b"{}")])
def test_an_odd_answer_is_a_failure_and_is_not_remembered(provider, status, answer):
    async def run():
        recheck = check(provider)
        good = provider.answer
        provider.status, provider.answer = status, answer
        with pytest.raises(CheckFailed):
            await recheck.is_active("t")
        assert len(provider.asked) == 1  # a redirect is not followed
        provider.status, provider.answer = 200, good
        assert await recheck.is_active("t")
    asyncio.run(run())


def test_only_true_counts_as_active(provider):
    provider.answer = b'{"active": "true"}'
    assert not asyncio.run(check(provider).is_active("t"))


def test_provider_down():
    with pytest.raises(CheckFailed):
        asyncio.run(Introspection("http://127.0.0.1:9", "api", "x").is_active("t"))


def test_remembers_a_limited_number_of_tokens(provider):
    async def run():
        recheck = check(provider, max_tokens=2)
        for token in "abc":
            await recheck.is_active(token)
        assert len(recheck._answers) == 2
    asyncio.run(run())


def test_receiver_uses_it(provider):
    async def run():
        receiver = LogoutReceiver.keycloak("https://x", ["orders"], recheck=check(provider, every_seconds=0))
        claims = {"sid": "s1", "sub": "anna", "iat": 1}
        assert not await receiver.is_ended(claims, "t")
        provider.answer = b'{"active": false}'
        assert await receiver.is_ended(claims, "t")
        with pytest.raises(TypeError):
            await receiver.is_ended(claims)
    asyncio.run(run())


@pytest.mark.parametrize("url", ["file:///etc/passwd", "http://login.example.com/introspect", "http://10.0.0.5/x"])
def test_wrong_address(url):
    # The secret and the tokens travel in clear text over http (RFC 7662 asks for TLS). Only this computer is fine.
    with pytest.raises(ValueError):
        Introspection(url, "api", "x")


@pytest.mark.parametrize("url", ["https://login.example.com/x", "http://localhost:8080/x", "http://127.0.0.1/x",
                                 "http://[::1]:8080/x"])
def test_right_address(url):
    Introspection(url, "api", "x")


def test_keycloak_address():
    recheck = Introspection.keycloak("https://login.example.com/realms/acme/", "api", "x", every_seconds=5)
    assert recheck.url == "https://login.example.com/realms/acme/protocol/openid-connect/token/introspect"
    assert recheck.every_seconds == 5
