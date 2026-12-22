"""Every check of the logout token, without a network. Keys are made up per run."""

import asyncio
import time
import types

import fakeredis
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from starlette.applications import Starlette
from starlette.testclient import TestClient

from backchannel_logout import LogoutReceiver, MemoryStore, RedisStore
from backchannel_logout.receiver import EVENT

ISSUER = "https://login.example.com/realms/acme"
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
OTHER_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
NOW = int(time.time())


def claims(**changes):
    base = {"iss": ISSUER, "aud": "orders", "iat": NOW, "exp": NOW + 120, "jti": "1",
            "sub": "anna", "sid": "s1", "events": {EVENT: {}}}
    return {k: v for k, v in (base | changes).items() if v is not None}


def signed(key=KEY, algorithm="RS256", **changes):
    return jwt.encode(claims(**changes), key, algorithm=algorithm, headers={"kid": "k"})


@pytest.fixture(params=["memory", "redis"])
def receiver(request):
    store = MemoryStore() if request.param == "memory" else RedisStore(fakeredis.FakeAsyncRedis())
    receiver = LogoutReceiver.keycloak(ISSUER, ["orders"], store=store)
    receiver._keys = types.SimpleNamespace(
        get_signing_key_from_jwt=lambda token: types.SimpleNamespace(key=KEY.public_key()))
    return receiver


@pytest.fixture
def client(receiver):
    app = Starlette()
    app.add_route("/out", receiver.endpoint, methods=["POST"])

    async def ended(request):
        from starlette.responses import JSONResponse
        return JSONResponse(await receiver.is_ended(await request.json()))

    app.add_route("/ended", ended, methods=["POST"])
    with TestClient(app) as client:
        client.ended = lambda **c: client.post("/ended", json=c).json()
        client.out = lambda token: client.post("/out", data={"logout_token": token})
        yield client


def test_ends_only_the_named_session(client):
    assert not client.ended(sid="s1", sub="anna", iat=NOW)
    answer = client.out(signed())
    assert answer.status_code == 200
    assert (answer.headers["cache-control"], answer.headers["connection"]) == ("no-store", "close")
    assert client.ended(sid="s1", sub="anna", iat=NOW)
    assert not client.ended(sid="s2", sub="anna", iat=NOW)
    assert not client.ended(sid="s3", sub="ben", iat=NOW)


def test_signing_in_again_within_the_same_provider_session_works(client):
    client.out(signed())
    assert client.ended(sid="s1", sub="anna", iat=NOW)
    assert not client.ended(sid="s1", sub="anna", iat=NOW + 1)


def test_without_sid_ends_all_earlier_sessions_of_the_person(client):
    assert client.out(signed(sid=None)).status_code == 200
    assert client.ended(sid="s1", sub="anna", iat=NOW)
    assert client.ended(sub="anna")  # no iat: refuse
    assert not client.ended(sid="s9", sub="anna", iat=NOW + 1)  # signed in again
    assert not client.ended(sub="ben", iat=NOW)


def test_an_old_logout_token_does_not_undo_a_newer_one(client):
    client.out(signed(sid=None))
    client.out(signed(sid=None, iat=NOW - 60))
    assert client.ended(sub="anna", iat=NOW - 1)


@pytest.mark.parametrize("token", [
    lambda: signed(key=OTHER_KEY),
    lambda: jwt.encode(claims(), "x" * 32, algorithm="HS256"),
    lambda: jwt.encode(claims(), None, algorithm="none"),
    lambda: signed(iss="https://evil.example.com"),
    lambda: signed(aud="another-app"),
    lambda: signed(exp=NOW - 600),
    lambda: signed(iat=NOW + 600),
    lambda: signed(iat=None),
    lambda: signed(jti=None),
    lambda: signed(exp=None),
    lambda: signed(events=None),
    lambda: signed(events={"other": {}}),
    lambda: signed(events=[EVENT]),
    lambda: signed(nonce="n"),
    lambda: signed(sub=None, sid=None),
    lambda: signed(sid=5),
    lambda: "rubbish",
], ids=["other key", "HS256", "unsigned", "issuer", "audience", "expired", "future", "no iat", "no jti", "no exp",
        "no events", "other event", "events list", "nonce", "nobody", "sid type", "rubbish"])
def test_refuses(client, token):
    assert client.out(token()).status_code == 400
    assert not client.ended(sid="s1", sub="anna", iat=NOW)


def test_refuses_odd_requests(client):
    assert client.post("/out").status_code == 400
    assert client.post("/out", content=b"logout_token=a&logout_token=b").status_code == 400
    assert client.post("/out", content=b"\xff\xfe").status_code == 400
    assert client.post("/out", content=b"logout_token=" + b"a" * 70_000).status_code == 400
    assert client.get("/out").status_code == 405


def test_says_try_later_when_the_keys_cannot_be_read(client, receiver):
    def fail(token):
        raise jwt.PyJWKClientConnectionError("down")
    receiver._keys.get_signing_key_from_jwt = fail
    assert client.out(signed()).status_code == 503


def test_calls_the_app(client, receiver):
    seen = []

    async def note(logout):
        seen.append((logout.sub, logout.sid))
    receiver.on_logout = note
    client.out(signed())
    assert seen == [("anna", "s1")]


def test_store_errors_are_not_hidden():
    class Broken(MemoryStore):
        async def ended_at(self, key):
            raise ConnectionError
    receiver = LogoutReceiver.keycloak(ISSUER, ["orders"], store=Broken())
    with pytest.raises(ConnectionError):
        asyncio.run(receiver.is_ended({"sid": "s1"}))


def test_memory_forgets():
    async def run():
        store = MemoryStore()
        await store.end("a", 1, 0)
        assert await store.ended_at("a") is None
        await store.end("b", 1, 60)
        assert list(store._ended) == ["b"]
    asyncio.run(run())


def test_client_ids_must_be_a_list():
    for wrong in ("orders", []):
        with pytest.raises((TypeError, ValueError)):
            LogoutReceiver.keycloak(ISSUER, wrong)


class NetworkRedis(fakeredis.FakeAsyncRedis):
    """Lets other tasks run while a command travels, as a real connection does."""

    async def execute_command(self, *args, **options):
        await asyncio.sleep(0)
        answer = await super().execute_command(*args, **options)
        await asyncio.sleep(0)
        return answer


def test_two_logouts_at_once_keep_the_later_time():
    # Two workers can receive logouts for the same session at the same moment.
    store = RedisStore(NetworkRedis())

    async def both():
        await asyncio.gather(store.end("k", NOW, 60), store.end("k", NOW - 60, 60))
        return await store.ended_at("k")
    assert asyncio.run(both()) == NOW


def test_a_repeated_logout_token_is_acted_on_once(client, receiver):
    seen = []

    async def note(logout):
        seen.append(logout.sid)
    receiver.on_logout = note
    token = signed()
    assert client.out(token).status_code == 200
    assert client.out(token).status_code == 200
    assert seen == ["s1"]
    client.out(signed(jti="2"))
    assert seen == ["s1", "s1"]


def test_older_than_keep_seconds_counts_as_ended(receiver):
    # The store forgets after keep_seconds, so it can no longer tell whether such a session ended.
    receiver.keep_seconds = 3600
    assert asyncio.run(receiver.is_ended({"sid": "s1", "sub": "anna", "iat": NOW - 7200}))
    assert asyncio.run(receiver.is_ended({"sid": "s1", "sub": "anna"}))
    assert not asyncio.run(receiver.is_ended({"sid": "s1", "sub": "anna", "iat": NOW - 60}))


def test_does_not_send_connection_over_http2(receiver):
    # HTTP/2 forbids the Connection header.
    from starlette.requests import Request

    async def body():
        return {"type": "http.request", "body": b"", "more_body": False}
    request = Request({"type": "http", "method": "POST", "http_version": "2", "headers": [], "path": "/out"}, body)
    response = asyncio.run(receiver.endpoint(request))
    assert response.status_code == 400
    assert "connection" not in response.headers
