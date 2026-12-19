"""An API that checks tokens itself and still refuses them right after a logout."""

import os
from typing import Annotated

import jwt
from fastapi import Depends, FastAPI, HTTPException
from fastapi.security import HTTPBearer

from backchannel_logout import LogoutReceiver

REALM = os.environ.get("REALM_URL", "http://localhost:8080/realms/demo")

receiver = LogoutReceiver.keycloak(REALM, client_ids=["orders"])
keys = jwt.PyJWKClient(f"{REALM}/protocol/openid-connect/certs")

app = FastAPI()
app.add_route("/backchannel-logout", receiver.endpoint, methods=["POST"])


def verified_claims(token: Annotated[object, Depends(HTTPBearer())]) -> dict:
    try:
        key = keys.get_signing_key_from_jwt(token.credentials).key
        return jwt.decode(token.credentials, key, algorithms=["RS256"], issuer=REALM, audience="api")
    except jwt.PyJWTError:
        raise HTTPException(401, "Invalid token") from None


async def current_user(claims: Annotated[dict, Depends(verified_claims)]) -> dict:
    if await receiver.is_ended(claims):
        raise HTTPException(401, "Session ended")
    return claims


@app.get("/orders")
async def orders(user: Annotated[dict, Depends(current_user)]) -> dict:
    return {"orders": [], "for": user["sub"]}
