import json
import os
import runpy
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from fastapi.testclient import TestClient
import pytest

from econbench import api, auth
from econbench.login_security import LoginLimiter, PasswordVerifier, password_hash, parse_hash
from test_auth import basic


def test_password_hashes_are_salted_and_cache_revokes_on_change():
    one = password_hash("a long fixture passphrase")
    two = password_hash("a long fixture passphrase")
    assert one != two
    verifier = PasswordVerifier()
    assert verifier.verify("a long fixture passphrase", one)
    assert verifier.cached("a long fixture passphrase", one)
    assert not verifier.cached("wrong", one)
    assert not verifier.cached("a long fixture passphrase", two)
    assert not verifier.verify("wrong", one)
    assert "a long fixture passphrase" not in repr(verifier.cache)


def test_verification_cache_expires_and_is_bounded():
    clock = [100.0]
    verifier = PasswordVerifier(clock=lambda: clock[0], ttl=5, capacity=2)
    for value in ("one", "two", "three"):
        verifier.remember(value, "fixture-context")
    assert len(verifier.cache) == 2
    assert not verifier.cached("one", "fixture-context")
    assert verifier.cached("three", "fixture-context")
    clock[0] += 6
    assert not verifier.cached("three", "fixture-context")


def test_limiter_reserves_concurrent_attempts_and_expires():
    clock = [100.0]
    limiter = LoginLimiter(limit=10, window=60, clock=lambda: clock[0])
    with ThreadPoolExecutor(max_workers=16) as pool:
        results = list(pool.map(lambda _: limiter.consume("203.0.113.1"), range(30)))
    assert results.count(0) == 10
    assert results.count(60) == 20
    assert limiter.consume("203.0.113.2") == 0
    clock[0] += 61
    assert limiter.consume("203.0.113.1") == 0


def test_limiter_groups_ipv6_and_bounds_memory():
    limiter = LoginLimiter(limit=1, capacity=2)
    assert limiter.consume("2001:db8::1") == 0
    assert limiter.consume("2001:db8::2") > 0
    assert limiter.consume("2001:db8:1::1") == 0
    limiter.consume("192.0.2.1")
    assert len(limiter.buckets) == 2


@pytest.mark.parametrize("hashed", [False, True])
def test_authenticated_polling_survives_scanner_and_password_change(monkeypatch, tmp_path, hashed):
    path = tmp_path / "users.json"
    def update(password):
        account = {"password_hash": password_hash(password)} if hashed else {"password": password}
        path.write_text(json.dumps({"researcher": account}))
    update("original fixture password")
    monkeypatch.setenv("ECONBENCH_USERS_FILE", str(path))
    monkeypatch.setattr(auth, "login_limiter", LoginLimiter(limit=3))
    client = TestClient(api.app, base_url="https://testserver")
    credentials = basic("researcher", "original fixture password")
    assert client.get("/api/status", headers=credentials).status_code == 200
    for _ in range(3):
        client.get("/.env")
    blocked = client.get("/.env", headers={"X-Forwarded-For": "203.0.113.80"})
    assert blocked.status_code == 429
    assert int(blocked.headers["retry-after"]) > 0
    for _ in range(15):
        assert client.get("/api/status", headers=credentials).status_code == 200
    assert client.get("/healthz").status_code == 200
    update("replacement fixture password")
    assert client.get("/api/status", headers=credentials).status_code != 200
    monkeypatch.setattr(auth, "login_limiter", LoginLimiter())
    assert client.get("/api/status", headers=basic("researcher", "replacement fixture password")).status_code == 200


def test_legacy_single_login_can_poll_without_throttling(monkeypatch):
    monkeypatch.delenv("ECONBENCH_USERS_FILE", raising=False)
    monkeypatch.setenv("ECONBENCH_PASSWORD", "workspace-secret")
    client = TestClient(api.app)
    for _ in range(20):
        assert client.get("/api/status", headers=basic()).status_code == 200


def test_account_migration_preserves_passwords_and_private_permissions(monkeypatch, tmp_path):
    path = tmp_path / "users.json"
    path.write_text(json.dumps({"fixture-user": {"password": "fixture secret", "server_providers": ["anthropic"]}}))
    script = Path(__file__).resolve().parents[1] / "scripts/configure_accounts.py"
    monkeypatch.setattr(sys, "argv", [str(script), "--file", str(path), "--hash-existing"])
    runpy.run_path(str(script), run_name="__main__")
    users = json.loads(path.read_text())
    assert "password" not in users["fixture-user"]
    assert users["fixture-user"]["server_providers"] == ["anthropic"]
    assert PasswordVerifier().verify("fixture secret", users["fixture-user"]["password_hash"])
    if os.name == "posix":  # Windows has no POSIX permission bits.
        assert path.stat().st_mode & 0o777 == 0o600
    assert not list(tmp_path.glob(".users-*"))


def test_interactive_password_reset_keeps_existing_account_permissions(monkeypatch, tmp_path):
    path = tmp_path / "users.json"
    path.write_text(json.dumps({
        "funded": {"password": "old-one", "server_providers": ["anthropic"]},
        "visitor": {"password": "old-two", "server_providers": []},
    }))
    answers = iter(["new funded passphrase", "new funded passphrase", "new visitor passphrase", "new visitor passphrase"])
    monkeypatch.setattr("getpass.getpass", lambda _: next(answers))
    script = Path(__file__).resolve().parents[1] / "scripts/configure_accounts.py"
    monkeypatch.setattr(sys, "argv", [str(script), "--file", str(path), "--reset-passwords"])
    runpy.run_path(str(script), run_name="__main__")
    users = json.loads(path.read_text())
    verifier = PasswordVerifier()
    assert verifier.verify("new funded passphrase", users["funded"]["password_hash"])
    assert verifier.verify("new visitor passphrase", users["visitor"]["password_hash"])
    assert users["funded"]["server_providers"] == ["anthropic"]
    assert users["visitor"]["server_providers"] == []


def test_security_headers_are_set_on_login_challenges(monkeypatch):
    monkeypatch.delenv("ECONBENCH_USERS_FILE", raising=False)
    monkeypatch.setenv("ECONBENCH_PASSWORD", "workspace-secret")
    response = TestClient(api.app, base_url="https://testserver").get("/app/")
    assert response.status_code == 401
    assert response.headers["strict-transport-security"] == "max-age=31536000"
    assert response.headers["x-frame-options"] == "DENY"


@pytest.mark.parametrize("streamed", [False, True])
def test_oversized_bodies_are_rejected_before_json_parsing(monkeypatch, streamed):
    monkeypatch.delenv("ECONBENCH_USERS_FILE", raising=False)
    monkeypatch.delenv("ECONBENCH_PASSWORD", raising=False)
    monkeypatch.delenv("ECONBENCH_REQUIRE_AUTH", raising=False)
    client = TestClient(api.app, base_url="https://testserver")
    data = b"x" * (2 * 1024 * 1024 + 1)
    body = (piece for piece in (data[:1024], data[1024:])) if streamed else data
    response = client.post("/api/credentials", content=body, headers={"Content-Type": "application/json"})
    assert response.status_code == 413


@pytest.mark.parametrize("value", ["bad", "pbkdf2_sha256$1$" + "00" * 16 + "$" + "00" * 32, "pbkdf2_sha256$600000$" + "zz" * 16 + "$" + "00" * 32])
def test_invalid_password_hashes_are_rejected(value):
    with pytest.raises(ValueError):
        parse_hash(value)
