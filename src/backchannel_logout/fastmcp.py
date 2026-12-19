"""FastMCP: a token verifier that also refuses tokens of ended sessions."""

from fastmcp.server.auth import AccessToken, TokenVerifier

from .receiver import LogoutReceiver


class LogoutAwareVerifier(TokenVerifier):
    def __init__(self, verifier: TokenVerifier, receiver: LogoutReceiver) -> None:
        super().__init__(required_scopes=verifier.required_scopes)
        self._verifier = verifier
        self._receiver = receiver

    async def verify_token(self, token: str) -> AccessToken | None:
        access = await self._verifier.verify_token(token)
        if access is None or await self._receiver.is_ended(access.claims):
            return None
        return access
