# Changelog

## 0.1.0 (2026-12-22)

First release: logout receiver, memory and Redis store, regular check with the provider (introspection), FastMCP verifier. Tested with Keycloak 26.8.3.

- Logout tokens without `exp` are refused. A token that arrives twice is acted on once.
- Without the regular check, tokens and sessions older than `keep_seconds` (default: one day) count as ended. Apps with longer cookie sessions set `keep_seconds` to their longest session.
- The regular check needs `https://`; `http://` works only for localhost.
- `RedisStore` needs Redis 6.2 or newer.
- Dev container for contributors, with the same versions as CI.
