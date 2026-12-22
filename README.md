# backchannel-logout

Your identity provider ends a session. Your Python app ends it too, at once, even for tokens that are already out there.

For FastAPI, Starlette and FastMCP, with Keycloak or any other provider that sends OpenID Connect back-channel logout messages. It is the app side of [Live Access for Keycloak](https://github.com/marendtz/live-access-for-keycloak), and works without it.

An API that only checks a token's signature accepts it until it expires. With this package the provider tells your app once, and your app remembers which sessions ended. No call to the provider per request. For lost messages there is an optional regular check.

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

### The safety net: ask now and then

A logout message can get lost, for example while your app restarts. Add a regular check, and access still ends within about a minute:

```python
receiver = LogoutReceiver.keycloak(
    REALM,
    client_ids=["orders"],
    recheck=Introspection.keycloak(REALM, "orders-api", secret, every_seconds=60),
)
...
try:
    ended = await receiver.is_ended(claims, token)  # now with the token itself
except CheckFailed:  # Keycloak cannot be asked: refuse
    raise HTTPException(503)
```

| What happened | Message only | With the check |
| --- | --- | --- |
| The message arrived | at once | at once |
| It got lost, or your app was down | when the token expires | within `every_seconds` |
| It reached only one of several workers | the others: when the token expires | the others: within `every_seconds`, without Redis |

It costs one call per token, worker and period. `orders-api` is a client in Keycloak with "Client authentication" on. Use the same public address of Keycloak that is in your tokens, with `https://` (`http://` only works for localhost: the secret would travel in clear text). If Keycloak is down, requests are refused once the last answer is older than `every_seconds`.

### Apps with their own cookie session

Keep `sid`, `sub` and `iat` of the ID token in your session and pass them to `is_ended` on each request. Sessions older than `keep_seconds` (default: one day) count as ended, so set it to your longest session. Or delete sessions yourself:

```python
async def forget(logout):  # logout.sid is one session; without it, all sessions of logout.sub
    ...

receiver = LogoutReceiver.keycloak(REALM, ["orders"], on_logout=forget)
```

### FastMCP

```sh
pip install "backchannel-logout[fastmcp]"
```

See [`examples/fastmcp_server.py`](examples/fastmcp_server.py). Use this when people sign in through clients you set up yourself. If MCP clients register themselves in Keycloak, those new clients have no logout address. The regular check still works for them, and so does FastMCP's own `IntrospectionTokenVerifier`.

### More than one worker or server

The logout message reaches only one of them. Use the regular check above, or a shared store if it must end everywhere at once:

```python
receiver = LogoutReceiver.keycloak(REALM, ["orders"], store=RedisStore(redis.asyncio.from_url("redis://...")))
```

`RedisStore` needs Redis 6.2 or newer. The memory store also forgets everything when the app restarts. The regular check covers that too.

## Know the limits

- Without the regular check, a lost message means access until the token expires.
- Some ways of ending access send no message, for example when a person's consent is removed in Keycloak. The regular check notices them.
- The regular check needs an access token. An app that keeps only a cookie can refresh its token now and then instead: that fails once the session has ended.
- `keep_seconds` (default: one day) must be at least as long as your longest token or session lives. Without the regular check, older ones count as ended: the store has forgotten what ended before.
- A logout token that arrives twice is acted on once, and one without `exp` is refused.
- This package does not check access tokens. Verify signature, issuer, audience and expiry first, as in [`examples/fastapi_app.py`](examples/fastapi_app.py).

## Development

The dev container in `.devcontainer/` (VS Code, JetBrains, Codespaces) sets up all of this, with a throwaway Keycloak in `KEYCLOAK_HOME`. Or by hand:

```sh
pip install -e . --group dev
ruff check . && mypy --strict src && pytest
KEYCLOAK_HOME=/path/to/keycloak pytest   # also runs the examples against a real Keycloak 26.8
```

Work on a branch and open a pull request. `test (3.11)`, `test (3.13)`, `secrets` and `workflows` must be green before merging. Once per clone, run `git config core.hooksPath .githooks`, which blocks accidental pushes to `main`.

GitHub enforces this only on a paid plan while the repository is private. Once it is public or upgraded, switch it on once:

```sh
gh api -X POST repos/marendtz/backchannel-logout/rulesets --input .github/rulesets/main.json
gh api -X POST repos/marendtz/backchannel-logout/rulesets --input .github/rulesets/tags.json
```

Use a Keycloak you can throw away: the tests delete its H2 database. Security problems: see `SECURITY.md`. Apache-2.0.
