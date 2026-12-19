"""An API that checks tokens itself and still refuses them right after a logout."""

import os
from typing import Annotated

import jwt
from fastapi import Depends, FastAPI, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from backchannel_logout import CheckFailed, Introspection, LogoutReceiver

REALM = os.environ.get("REALM_URL", "http://localhost:8080/realms/demo")

receiver = LogoutReceiver.keycloak(
    REALM,
    client_ids=["orders"],
    recheck=Introspection.keycloak(
        REALM, "api", os.environ["API_SECRET"], every_seconds=float(os.environ.get("RECHECK_SECONDS", "60"))
    ),
)
keys = jwt.PyJWKClient(f"{REALM}/protocol/openid-connect/certs")

Bearer = Annotated[HTTPAuthorizationCredentials, Depends(HTTPBearer())]

app = FastAPI()
app.add_route("/backchannel-logout", receiver.endpoint, methods=["POST"])


def verified_claims(token: Bearer) -> dict:
    try:
        key = keys.get_signing_key_from_jwt(token.credentials).key
        return jwt.decode(token.credentials, key, algorithms=["RS256"], issuer=REALM, audience="api")
    except jwt.PyJWTError:
        raise HTTPException(401, "Invalid token") from None


async def current_user(token: Bearer, claims: Annotated[dict, Depends(verified_claims)]) -> dict:
    try:
        ended = await receiver.is_ended(claims, token.credentials)
    except CheckFailed:
        raise HTTPException(503, "Cannot check the session right now") from None
    if ended:
        raise HTTPException(401, "Session ended")
    return claims


@app.get("/orders")
async def orders(user: Annotated[dict, Depends(current_user)]) -> dict:
    return {"orders": [], "for": user["sub"]}
