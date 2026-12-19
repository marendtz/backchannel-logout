"""FastMCP: a token verifier that also refuses tokens of ended sessions."""

import logging

from fastmcp.server.auth import AccessToken, TokenVerifier

from .introspection import CheckFailed
from .receiver import LogoutReceiver

logger = logging.getLogger(__name__)


class LogoutAwareVerifier(TokenVerifier):
    def __init__(self, verifier: TokenVerifier, receiver: LogoutReceiver) -> None:
        super().__init__(required_scopes=verifier.required_scopes)
        self._verifier = verifier
        self._receiver = receiver

    async def verify_token(self, token: str) -> AccessToken | None:
        access = await self._verifier.verify_token(token)
        if access is None:
            return None
        try:
            ended = await self._receiver.is_ended(access.claims, token)
        except CheckFailed as problem:
            logger.warning("Refused a token: %s", problem)
            return None
        return None if ended else access
