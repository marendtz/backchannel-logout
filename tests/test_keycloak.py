"""Runs both examples against a real Keycloak. Needs KEYCLOAK_HOME (a copy you can throw away)."""

import os
import pathlib
import shutil
import signal
import subprocess
import sys
import time

import httpx
import jwt
import pytest

HOME = os.environ.get("KEYCLOAK_HOME")
pytestmark = pytest.mark.skipif(not HOME, reason="KEYCLOAK_HOME is not set")

ROOT = pathlib.Path(__file__).parent.parent
KEYCLOAK = "http://localhost:8080"
APP = "http://localhost:8099"
ADMIN = "test-admin-only"
MCP_HELLO = {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
    "protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "test", "version": "1"}}}


def wait_for(url, process):
    for _ in range(120):
        assert process.poll() is None, f"{url} stopped"
        try:
            if httpx.get(url).status_code < 500:
                return
        except httpx.TransportError:
            pass
        time.sleep(1)
    raise AssertionError(f"{url} did not start")


@pytest.fixture(scope="module")
def keycloak(tmp_path_factory):
    home = pathlib.Path(HOME)
    realm = home / "data/import/realm.json"
    shutil.rmtree(home / "data/h2", ignore_errors=True)
    realm.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(ROOT / "tests/realm.json", realm)
    env = os.environ | {"KC_BOOTSTRAP_ADMIN_USERNAME": "admin", "KC_BOOTSTRAP_ADMIN_PASSWORD": ADMIN}
    with open(tmp_path_factory.mktemp("kc") / "log", "w") as log:
        process = subprocess.Popen([home / "bin/kc.sh", "start-dev", "--import-realm"],
                                   env=env, stdout=log, stderr=log, start_new_session=True)
    try:
        wait_for(f"{KEYCLOAK}/realms/demo", process)
        yield
    finally:
        os.killpg(process.pid, signal.SIGTERM)
        process.wait(60)
        realm.unlink()
        shutil.rmtree(home / "data/h2", ignore_errors=True)


@pytest.fixture(params=["fastapi_app", "fastmcp_server"])
def call(request, keycloak):
    """Starts one example; call(token) gives the status code."""
    process = subprocess.Popen([sys.executable, "-m", "uvicorn", "--app-dir", "examples", "--port", "8099",
                                "--log-level", "warning", f"{request.param}:app"], cwd=ROOT)

    def call(token):
        headers = {"Authorization": f"Bearer {token}"}
        if request.param == "fastapi_app":
            return httpx.get(f"{APP}/orders", headers=headers).status_code
        headers["Accept"] = "application/json, text/event-stream"
        return httpx.post(f"{APP}/mcp", headers=headers, json=MCP_HELLO).status_code

    try:
        wait_for(f"{APP}/nothing-here", process)
        yield call
    finally:
        process.terminate()
        process.wait(10)


def password_grant(realm, client, username, password):
    answer = httpx.post(f"{KEYCLOAK}/realms/{realm}/protocol/openid-connect/token", data={
        "grant_type": "password", "client_id": client, "username": username, "password": password, "scope": "openid"})
    return answer.raise_for_status().json()["access_token"]


def sign_in():
    return password_grant("demo", "orders", "anna", "demo-password")


def admin(method, path):
    headers = {"Authorization": f"Bearer {password_grant('master', 'admin-cli', 'admin', ADMIN)}"}
    return httpx.request(method, f"{KEYCLOAK}/admin/realms/demo{path}", headers=headers).raise_for_status()


def claims_of(token):
    return jwt.decode(token, options={"verify_signature": False})


def test_ending_one_session_refuses_its_token_at_once(call):
    laptop, phone = sign_in(), sign_in()
    assert (call(laptop), call(phone), call("rubbish")) == (200, 200, 401)

    admin("DELETE", f"/sessions/{claims_of(laptop)['sid']}")
    time.sleep(.5)

    assert claims_of(laptop)["exp"] > time.time() + 3000  # the token itself is good for almost an hour
    assert (call(laptop), call(phone)) == (401, 200)


def test_signing_a_person_out_and_in_again(call):
    tokens = [sign_in(), sign_in()]

    admin("POST", f"/users/{claims_of(tokens[0])['sub']}/logout")
    time.sleep(.5)

    assert [call(t) for t in tokens] == [401, 401]
    assert call(sign_in()) == 200
