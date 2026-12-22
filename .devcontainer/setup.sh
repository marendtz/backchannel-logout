#!/bin/sh
# Runs once when the dev container is created. Same versions and checksum as .github/workflows/ci.yml.
set -eu

KEYCLOAK_VERSION=26.8.3
KEYCLOAK_SHA256=288125e5bcb833cd4fee47deeee4a01ede0d5100d2a024cd50f0955df077b726

# The same tool versions as CI, from uv.lock. The environment lives outside the project folder
# (UV_PROJECT_ENVIRONMENT), so a .venv made on your own computer does not get in the way.
pip install --user uv==0.13.14
python -m uv sync --locked

if [ ! -d "$KEYCLOAK_HOME" ]; then
  zip=$(mktemp)
  curl -fsSL -o "$zip" "https://github.com/keycloak/keycloak/releases/download/${KEYCLOAK_VERSION}/keycloak-${KEYCLOAK_VERSION}.zip"
  echo "${KEYCLOAK_SHA256}  $zip" | sha256sum --check
  unzip -q "$zip" -d "$(dirname "$KEYCLOAK_HOME")"
  mv "$(dirname "$KEYCLOAK_HOME")/keycloak-${KEYCLOAK_VERSION}" "$KEYCLOAK_HOME"
  rm "$zip"
fi
