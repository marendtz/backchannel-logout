# Notes for coding agents

`README.md` and `CONTRIBUTING.md` are the rules of this project. Read them first. This file only adds how to work here.

## Setup

Work in the dev container (`.devcontainer/`). It has Python 3.13, the package with its dev dependencies, Java 21 and a throwaway Keycloak 26.8.3 in `$KEYCLOAK_HOME`. A change under `.devcontainer/` needs a rebuild of the container: say so, do not claim it is active.

## Done means checked

```sh
ruff check .
mypy --strict src
python -m pytest   # with KEYCLOAK_HOME set, also runs the examples against a real Keycloak; coverage must stay 100%
```

Show the output. "Looks done" is not a check. CI also runs Python 3.11.

## Rules

- Keep it small: no new features and no new dependencies unless asked.
- Fix the cause, not the check. Never weaken, skip or delete a test to get green.
- Security checks of the logout token (OIDC Back-Channel Logout 1.0, section 2.6) stay. A refused token needs a test.
- The Keycloak version is in `.github/workflows/ci.yml` and `.devcontainer/setup.sh`. Change them together.
- Dev tools come from `uv.lock`. After changing `[dependency-groups]` in `pyproject.toml`, run `uv lock` and commit both.
- Do not push tags, create releases, publish to PyPI or change the repository's visibility unless asked. A `v*` tag publishes to PyPI.
- Reusing code from elsewhere: check first that its license fits Apache-2.0 (GPL does not), keep its copyright notice and name the source in the file and the commit. Ideas and patterns need no credit, copied code does.
