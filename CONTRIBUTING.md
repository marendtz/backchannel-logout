# Contributing

Small, clear changes are welcome. Open an issue first for anything bigger than a fix.

- Keep it small: no new runtime dependencies.
- Every behaviour change needs a test in `tests/`. Every line and branch is covered by a test, and CI keeps it at 100%.
- Keep every check of the logout token (OpenID Connect Back-Channel Logout 1.0, section 2.6). A refused token needs a test.
- Names plain, functions short, comments only for why.
- Commit messages: short, imperative ("Add X", "Fix Y").

## Set up

Open the repository in the dev container (`.devcontainer/`, for VS Code, JetBrains or Codespaces): it has everything, with a throwaway Keycloak 26.8 in `KEYCLOAK_HOME`. Or by hand, with [uv](https://docs.astral.sh/uv/):

```sh
uv sync --locked                     # the same tool versions as CI, from uv.lock
uv run ruff check . && uv run mypy --strict src && uv run pytest
KEYCLOAK_HOME=/path/to/keycloak uv run pytest   # also runs the examples against a real Keycloak
```

Without `KEYCLOAK_HOME` the tests against Keycloak are skipped. Use a Keycloak you can throw away: the tests delete its H2 database.

## Pull requests

Work on a branch and open a pull request. `test (3.11)`, `test (3.13)`, `secrets` and `workflows` must be green before merging. Once per clone, run `git config core.hooksPath .githooks`, which blocks accidental pushes to `main`.

GitHub enforces this only on a paid plan while the repository is private. Once it is public or upgraded, switch it on once:

```sh
gh api -X POST repos/marendtz/backchannel-logout/rulesets --input .github/rulesets/main.json
gh api -X POST repos/marendtz/backchannel-logout/rulesets --input .github/rulesets/tags.json
```
