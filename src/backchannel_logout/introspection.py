"""The safety net: ask the provider now and then whether a token is still active (RFC 7662)."""

import asyncio
import hashlib
import json
import time
import urllib.error
import urllib.request
from base64 import b64encode
from http.client import HTTPException
from typing import Any, Self
from urllib.parse import quote, urlencode, urlparse


class CheckFailed(Exception):
    """The provider could not be asked. Refuse the request."""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None  # never carry the client secret to another address


class Introspection:
    """Asks when a token is seen for the first time, then again every every_seconds.

    Answers are kept per process, so workers need no shared store for this.
    """

    def __init__(
        self,
        url: str,
        client_id: str,
        client_secret: str,
        *,
        every_seconds: float = 60,
        timeout_seconds: float = 5,
        max_tokens: int = 10_000,
    ) -> None:
        address = urlparse(url)
        local = address.hostname in ("localhost", "127.0.0.1", "::1")
        if not (address.scheme == "https" or (address.scheme == "http" and local)):
            # The client secret and the tokens would travel in clear text. RFC 7662 asks for TLS.
            raise ValueError("url must start with https:// (http:// only for localhost)")
        login = b64encode(f"{quote(client_id, safe='')}:{quote(client_secret, safe='')}".encode()).decode()
        self.url = url
        self.every_seconds = every_seconds
        self.timeout_seconds = timeout_seconds
        self.max_tokens = max_tokens
        self._headers = {"Authorization": f"Basic {login}", "Accept": "application/json"}
        self._open = urllib.request.build_opener(_NoRedirect).open
        self._answers: dict[bytes, tuple[bool, float]] = {}  # oldest first
        self._asking: dict[bytes, asyncio.Task[bool]] = {}

    @classmethod
    def keycloak(cls, realm_url: str, client_id: str, client_secret: str, **options: Any) -> Self:
        """client_id is a Keycloak client with "Client authentication" on, usually the API itself."""
        url = f"{realm_url.rstrip('/')}/protocol/openid-connect/token/introspect"
        return cls(url, client_id, client_secret, **options)

    async def is_active(self, token: str) -> bool:
        key = hashlib.sha256(token.encode()).digest()
        active, until = self._answers.get(key, (False, 0.0))
        if until > time.monotonic():
            return active
        if key not in self._asking:  # many requests with one token ask only once
            self._asking[key] = asyncio.create_task(self._ask(key, token))
            self._asking[key].add_done_callback(lambda _: self._asking.pop(key, None))
        return await asyncio.shield(self._asking[key])

    async def _ask(self, key: bytes, token: str) -> bool:
        until = time.monotonic() + self.every_seconds
        active = await asyncio.to_thread(self._request, token)
        self._answers.pop(key, None)
        self._answers[key] = (active, until)
        if len(self._answers) > self.max_tokens:
            del self._answers[next(iter(self._answers))]
        return active

    def _request(self, token: str) -> bool:
        form = urlencode({"token": token, "token_type_hint": "access_token"}).encode()
        request = urllib.request.Request(self.url, form, self._headers)  # noqa: S310 - scheme checked above
        try:
            with self._open(request, timeout=self.timeout_seconds) as response:
                return json.load(response)["active"] is True
        except urllib.error.HTTPError as problem:
            problem.close()
            raise CheckFailed(f"The provider answered with status {problem.code}.") from problem
        except (OSError, HTTPException, ValueError, KeyError, TypeError) as problem:
            raise CheckFailed("The provider could not be asked.") from problem
