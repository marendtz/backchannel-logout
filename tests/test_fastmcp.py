"""The FastMCP verifier, without a server. test_keycloak.py runs it against a real Keycloak."""

import asyncio

from fastmcp.server.auth import AccessToken, TokenVerifier

from backchannel_logout import CheckFailed, Logout, LogoutReceiver
from backchannel_logout.fastmcp import LogoutAwareVerifier


class Inner(TokenVerifier):
    """Accepts the token "good" for anna's session s1, nothing else."""

    async def verify_token(self, token):
        if token != "good":
            return None
        return AccessToken(token=token, client_id="orders", scopes=["read"], claims={"sid": "s1", "iat": 2**31})


def verifier(recheck=None):
    receiver = LogoutReceiver.keycloak("https://login.example.com/realms/acme", ["orders"])
    receiver.recheck = recheck
    return LogoutAwareVerifier(Inner(required_scopes=["read"]), receiver), receiver


def test_passes_a_valid_token_on():
    check, _ = verifier()
    assert check.required_scopes == ["read"]
    assert asyncio.run(check.verify_token("good")).client_id == "orders"


def test_refuses_what_the_inner_verifier_refuses():
    check, _ = verifier()
    assert asyncio.run(check.verify_token("bad")) is None


def test_refuses_a_token_of_an_ended_session():
    check, receiver = verifier()
    asyncio.run(receiver.end(Logout(sub=None, sid="s1", at=2**31)))
    assert asyncio.run(check.verify_token("good")) is None


def test_refuses_when_the_provider_cannot_be_asked():
    class Down:
        async def is_active(self, token):
            raise CheckFailed("down")
    check, _ = verifier(recheck=Down())
    assert asyncio.run(check.verify_token("good")) is None
