"""The hosted workspace must be private even when credentials are misconfigured."""

import base64

from fastapi.testclient import TestClient
import pytest

from econbench import api


@pytest.fixture(autouse=True)
def clean_auth(monkeypatch):
    for name in ("ECONBENCH_PASSWORD", "ECONBENCH_USERNAME", "ECONBENCH_REQUIRE_AUTH"):
        monkeypatch.delenv(name, raising=False)


def basic(username="econbench", password="workspace-secret"):
    value = base64.b64encode(f"{username}:{password}".encode("utf-8")).decode("ascii")
    return {"Authorization": f"Basic {value}"}


@pytest.mark.parametrize("path", ["/", "/static/app.js", "/api/status"])
def test_local_mode_remains_open(path):
    assert (
        TestClient(api.app, base_url="https://testserver").get(path).status_code == 200
    )


@pytest.mark.parametrize(
    "path", ["/", "/static/app.js", "/api/status", "/api/experiments"]
)
def test_password_protects_entire_workspace(monkeypatch, path):
    monkeypatch.setenv("ECONBENCH_PASSWORD", "workspace-secret")
    client = TestClient(api.app, base_url="https://testserver")
    response = client.get(path)
    assert response.status_code == 401
    assert response.headers["www-authenticate"].startswith('Basic realm="EconBench"')
    assert client.get(path, headers=basic()).status_code == 200


@pytest.mark.parametrize(
    "authorization",
    ["", "Bearer unrelated", "Basic !!!", "Basic /w==", "Basic dXNlcg=="],
)
def test_malformed_credentials_challenge_instead_of_crashing(
    monkeypatch, authorization
):
    monkeypatch.setenv("ECONBENCH_PASSWORD", "workspace-secret")
    response = TestClient(api.app, base_url="https://testserver").get(
        "/api/status", headers={"Authorization": authorization}
    )
    assert response.status_code == 401
    assert "www-authenticate" in response.headers
    assert "workspace-secret" not in response.text


def test_username_and_password_are_both_required(monkeypatch):
    monkeypatch.setenv("ECONBENCH_PASSWORD", "workspace-secret")
    client = TestClient(api.app, base_url="https://testserver")
    assert client.get("/", headers=basic(username="other")).status_code == 401
    assert client.get("/", headers=basic(password="wrong")).status_code == 401
    monkeypatch.setenv("ECONBENCH_USERNAME", "researcher")
    assert client.get("/", headers=basic()).status_code == 401
    assert client.get("/", headers=basic(username="researcher")).status_code == 200


def test_utf8_credentials_and_colon_in_password(monkeypatch):
    monkeypatch.setenv("ECONBENCH_USERNAME", "forscherö")
    monkeypatch.setenv("ECONBENCH_PASSWORD", "sëcret:pass")
    response = TestClient(api.app, base_url="https://testserver").get(
        "/", headers=basic("forscherö", "sëcret:pass")
    )
    assert response.status_code == 200


@pytest.mark.parametrize("required", ["true", "1", "YES"])
def test_required_auth_fails_closed_without_password(monkeypatch, required):
    monkeypatch.setenv("ECONBENCH_REQUIRE_AUTH", required)
    client = TestClient(api.app, base_url="https://testserver")
    for path in ("/", "/api/status", "/static/app.js"):
        assert client.get(path).status_code == 503
    health = client.get("/healthz")
    assert health.status_code == 503
    assert health.json() == {"status": "configuration_error"}


def test_healthcheck_is_public_when_password_configured(monkeypatch):
    monkeypatch.setenv("ECONBENCH_REQUIRE_AUTH", "true")
    monkeypatch.setenv("ECONBENCH_PASSWORD", "workspace-secret")
    client = TestClient(api.app, base_url="https://testserver")
    assert client.get("/healthz").json() == {"status": "ok"}
    status = client.get("/api/status", headers=basic())
    assert status.status_code == 200
    assert "workspace-secret" not in status.text
    assert "ECONBENCH_PASSWORD" not in status.text


def test_protected_experiment_submission_and_export(monkeypatch, tmp_path):
    import time
    from econbench.schema import ExperimentConfig
    from econbench.storage import Store

    monkeypatch.setenv("ECONBENCH_PASSWORD", "workspace-secret")
    monkeypatch.setenv("ECONBENCH_REQUIRE_AUTH", "true")
    monkeypatch.setattr(api, "store", Store(tmp_path))
    client = TestClient(api.app, base_url="https://testserver")
    config = ExperimentConfig(periods=10, seeds=[1]).model_dump()
    assert client.post("/api/experiments", json=config).status_code == 401
    assert api.store.list() == []
    response = client.post("/api/experiments", json=config, headers=basic())
    assert response.status_code == 202
    job_id = response.json()["id"]
    for _ in range(200):
        job = client.get(f"/api/experiments/{job_id}", headers=basic()).json()
        if job["status"] not in ("queued", "running"):
            break
        time.sleep(0.01)
    assert job["status"] == "completed"
    export = f"/api/experiments/{job_id}/export"
    assert client.get(export).status_code == 401
    result = client.get(export, headers=basic()).json()
    assert result["config"] == config
    assert "workspace-secret" not in str(result)
