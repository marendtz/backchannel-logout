"""An MCP server that refuses tokens right after a logout."""

import os

from fastmcp import FastMCP
from fastmcp.server.auth.providers.jwt import JWTVerifier
from fastmcp.server.auth.providers.keycloak import KeycloakAuthProvider

from backchannel_logout import Introspection, LogoutReceiver
from backchannel_logout.fastmcp import LogoutAwareVerifier

REALM = os.environ.get("REALM_URL", "http://localhost:8080/realms/demo")

receiver = LogoutReceiver.keycloak(
    REALM,
    client_ids=["orders"],
    recheck=Introspection.keycloak(
        REALM, "api", os.environ["API_SECRET"], every_seconds=float(os.environ.get("RECHECK_SECONDS", "60"))
    ),
)
verifier = JWTVerifier(jwks_uri=f"{REALM}/protocol/openid-connect/certs", issuer=REALM, audience="api")
auth = KeycloakAuthProvider(
    realm_url=REALM,
    base_url="http://localhost:8099",
    token_verifier=LogoutAwareVerifier(verifier, receiver),
)

mcp = FastMCP("Orders", auth=auth)
mcp.custom_route("/backchannel-logout", methods=["POST"])(receiver.endpoint)


@mcp.tool
def list_orders() -> list[str]:
    return []


app = mcp.http_app()
