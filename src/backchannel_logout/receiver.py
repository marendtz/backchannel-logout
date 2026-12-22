"""Receives logout tokens and answers one question: has this session ended?"""

import asyncio
import time
from collections.abc import Awaitable, Callable, Iterable, Mapping
from dataclasses import dataclass
from typing import Any, Self
from urllib.parse import parse_qs

import jwt
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from .introspection import Introspection
from .stores import MemoryStore, Store

EVENT = "http://schemas.openid.net/event/backchannel-logout"
ALGORITHMS = ["RS256", "RS384", "RS512", "PS256", "PS384", "PS512", "ES256", "ES384", "ES512", "EdDSA"]
MAX_BODY = 64 * 1024


class InvalidLogoutToken(Exception):
    """The logout token is not one to act on."""


@dataclass(frozen=True)
class Logout:
    """What ended: one session (sid), or all sessions of a person (sub, when there is no sid)."""

    sub: str | None
    sid: str | None
    at: int
    jti: str = ""


class LogoutReceiver:
    """One identity provider and the clients whose logouts this app accepts.

    keep_seconds must be at least as long as your longest token or session lives.
    After that time an ended session is forgotten, so without recheck older tokens and sessions count as ended.
    recheck also asks the provider now and then, in case a logout message never arrived.
    """

    def __init__(
        self,
        issuer: str,
        client_ids: Iterable[str],
        jwks_url: str,
        *,
        store: Store | None = None,
        keep_seconds: int = 24 * 3600,
        recheck: Introspection | None = None,
        on_logout: Callable[[Logout], Awaitable[None]] | None = None,
    ) -> None:
        if isinstance(client_ids, str):
            raise TypeError("client_ids must be a list of client ids")
        self.issuer = issuer
        self.client_ids = list(client_ids)
        if not self.client_ids:
            raise ValueError("client_ids must not be empty")
        self.store = store or MemoryStore()
        self.keep_seconds = keep_seconds
        self.recheck = recheck
        self.on_logout = on_logout
        self._keys = jwt.PyJWKClient(jwks_url, timeout=5)

    @classmethod
    def keycloak(cls, realm_url: str, client_ids: Iterable[str], **options: Any) -> Self:
        """For example realm_url="https://login.example.com/realms/acme"."""
        realm_url = realm_url.rstrip("/")
        return cls(realm_url, client_ids, f"{realm_url}/protocol/openid-connect/certs", **options)

    async def is_ended(self, claims: Mapping[str, Any], token: str | None = None) -> bool:
        """Whether the session behind these claims has ended.

        Pass the claims of an access token you have already verified, or the ID token claims
        (sid, sub, iat) you kept in your own session. With recheck, pass the access token too.
        Errors of the store and CheckFailed are raised: refuse the request then.
        """
        if self.recheck and token is None:
            raise TypeError("recheck needs the access token: is_ended(claims, token)")
        for kind in ("sid", "sub"):
            if value := claims.get(kind):
                ended_at = await self.store.ended_at(self._key(kind, value))
                # Later tokens are fine: the person signed in again, sometimes within the same provider session.
                if ended_at is not None and claims.get("iat", 0) <= ended_at:
                    return True
        if self.recheck and token is not None:
            return not await self.recheck.is_active(token)
        # The store has forgotten ends older than keep_seconds: such a session may have ended.
        return bool(claims.get("iat", 0) < time.time() - self.keep_seconds)

    async def endpoint(self, request: Request) -> Response:
        """The address that the identity provider calls with POST."""
        response = await self._receive(request)
        response.headers["Cache-Control"] = "no-store"
        if request.scope.get("http_version", "").startswith("1"):
            # Keycloak would keep the connection. After a restart of this app the next message would get lost in it.
            response.headers["Connection"] = "close"
        return response

    async def _receive(self, request: Request) -> Response:
        token = await _logout_token(request)
        if token is None:
            return _refused("Send one logout_token as a form field.")
        try:
            logout = await self.verify(token)
        except InvalidLogoutToken as problem:
            return _refused(str(problem))
        except jwt.PyJWKClientConnectionError:
            return JSONResponse({"error": "temporarily_unavailable"}, 503)
        # A repeated token is acknowledged but not acted on again. The store remembers its jti like an end.
        seen = self._key("jti", logout.jti)
        if await self.store.ended_at(seen) is None:
            await self.end(logout)
            await self.store.end(seen, logout.at, self.keep_seconds)
        return Response(status_code=200)

    async def end(self, logout: Logout) -> None:
        kind, value = ("sid", logout.sid) if logout.sid else ("sub", logout.sub)
        await self.store.end(self._key(kind, value or ""), logout.at, self.keep_seconds)
        if self.on_logout:
            await self.on_logout(logout)

    async def verify(self, token: str) -> Logout:
        """Checks of OpenID Connect Back-Channel Logout 1.0, section 2.6."""
        try:
            key = await asyncio.to_thread(self._keys.get_signing_key_from_jwt, token)
            claims = jwt.decode(
                token,
                key.key,
                algorithms=ALGORITHMS,
                audience=self.client_ids,
                issuer=self.issuer,
                leeway=30,
                options={"require": ["iss", "aud", "iat", "exp", "jti", "events"]},
            )
        except jwt.PyJWKClientConnectionError:
            raise
        except jwt.PyJWTError as problem:
            raise InvalidLogoutToken("The logout token is not valid.") from problem
        events, sub, sid = claims["events"], claims.get("sub"), claims.get("sid")
        if not isinstance(events, dict) or not isinstance(events.get(EVENT), dict):
            raise InvalidLogoutToken("This is not a logout token.")
        if "nonce" in claims:
            raise InvalidLogoutToken("A logout token must not have a nonce.")
        if not (sub or sid) or not all(isinstance(v, str) for v in (sub, sid) if v is not None):
            raise InvalidLogoutToken("The logout token names neither a person nor a session.")
        return Logout(sub, sid, int(claims["iat"]), str(claims["jti"]))

    def _key(self, kind: str, value: str) -> str:
        return f"{self.issuer}|{kind}|{value}"


async def _logout_token(request: Request) -> str | None:
    body = b""
    async for chunk in request.stream():
        body += chunk
        if len(body) > MAX_BODY:
            return None
    try:
        tokens = parse_qs(body.decode("ascii")).get("logout_token", [])
    except ValueError:
        return None
    return tokens[0] if len(tokens) == 1 else None


def _refused(why: str) -> Response:
    return JSONResponse({"error": "invalid_request", "error_description": why}, 400)
