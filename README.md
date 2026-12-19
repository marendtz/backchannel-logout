# backchannel-logout

Your identity provider ends a session. Your Python app ends it too, at once, even for tokens that are already out there.

For FastAPI, Starlette and FastMCP, with Keycloak or any other provider that sends OpenID Connect back-channel logout messages. It is the app side of [Live Access for Keycloak](https://github.com/OWNER/live-access-for-keycloak), and works without it.

An API that only checks a token's signature accepts it until it expires. With this package the provider tells your app once, and your app remembers which sessions ended. No call to the provider per request.

## Use it

```sh
pip install backchannel-logout
```

```python
from backchannel_logout import LogoutReceiver

receiver = LogoutReceiver.keycloak("https://login.example.com/realms/acme", client_ids=["orders"])
app.add_route("/backchannel-logout", receiver.endpoint, methods=["POST"])


async def current_user(claims=Depends(verified_claims)):  # your own token check, as before
    if await receiver.is_ended(claims):
        raise HTTPException(401, "Session ended")
    return claims
```

In Keycloak: Clients, choose the app, Settings, Logout settings. Set "Backchannel logout URL" to `https://orders.example.com/backchannel-logout`, switch on "Backchannel logout session required", Save. Keycloak must be able to reach that address.

`client_ids` are the clients people sign in with and where you set that URL. This is not always the API's own name: if a web page signs people in as `orders-web` and calls your API, set the URL on `orders-web` and use `client_ids=["orders-web"]`.

For another provider: `LogoutReceiver(issuer, client_ids, jwks_url)`.

### Apps with their own cookie session

Keep `sid`, `sub` and `iat` of the ID token in your session and pass them to `is_ended` on each request. Or delete sessions yourself:

```python
async def forget(logout):  # logout.sid is one session; without it, all sessions of logout.sub
    ...

receiver = LogoutReceiver.keycloak(REALM, ["orders"], on_logout=forget)
```

### FastMCP

```sh
pip install "backchannel-logout[fastmcp]"
```

See [`examples/fastmcp_server.py`](examples/fastmcp_server.py). Use this when people sign in through clients you set up yourself. If MCP clients register themselves in Keycloak, those new clients have no logout address. Use FastMCP's own `IntrospectionTokenVerifier` with a short `cache_ttl_seconds` instead.

### More than one worker or server

The logout message reaches only one of them, so they need a shared store:

```python
receiver = LogoutReceiver.keycloak(REALM, ["orders"], store=RedisStore(redis.asyncio.from_url("redis://...")))
```

Without it, the other workers keep accepting the session. The memory store also forgets everything when the app restarts.

## Know the limits

- It works only while the message arrives. If your app is down at that moment, it never hears of the logout. For the strictest cases, ask the provider on each request (introspection).
- Keycloak sends no message for a session that exists only as offline (permanent) access.
- `keep_seconds` (default: one day) must be at least as long as your longest token or session lives.
- This package does not check access tokens. Verify signature, issuer, audience and expiry first, as in [`examples/fastapi_app.py`](examples/fastapi_app.py).

## Development

```sh
pip install -e . --group dev
ruff check . && pytest
KEYCLOAK_HOME=/path/to/keycloak pytest   # also runs the examples against a real Keycloak 26.8
```

Use a Keycloak you can throw away: the tests delete its H2 database. Security problems: see `SECURITY.md`. Apache-2.0.
