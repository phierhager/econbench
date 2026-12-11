import csv
import io
import json
import time
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

from econbench import api
from econbench.schema import ExperimentConfig
from econbench.storage import Store


def client_for(tmp_path):
    api.store = Store(tmp_path)
    return TestClient(api.app, base_url="https://testserver")


def await_job(client, job_id):
    for _ in range(200):
        result = client.get("/api/experiments/" + job_id).json()
        if result["status"] not in ("running", "queued", "cancelling"):
            return result
        time.sleep(0.01)
    raise AssertionError("Job did not finish")


def test_downloads_only_link_uploaded_release_assets(tmp_path, monkeypatch):
    client = client_for(tmp_path)
    monkeypatch.delenv("ECONBENCH_RELEASES_TOKEN", raising=False)
    catalog = client.get("/api/downloads").json()
    assert catalog["status"] == "unconfigured"
    assert [row["platform"] for row in catalog["packages"]] == [
        "Linux x86-64", "macOS Apple silicon", "macOS Intel", "Windows x86-64",
    ]
    assert all(row["url"] is None for row in catalog["packages"])

    monkeypatch.setenv("ECONBENCH_RELEASES_TOKEN", "test-token")
    upstream = "https://api.github.com/repos/phierhager/econbench/releases"
    release = {
        "tag_name": "v0.1.0",
        "draft": False,
        "prerelease": False,
        "assets": [
            {"id": 1, "name": "econbench-0.1.0-linux-x86_64.tar.gz", "state": "uploaded"},
            {"id": 2, "name": "econbench-0.1.0-macos-arm64.tar.gz", "state": "uploaded"},
            {"id": 3, "name": "econbench-0.1.0-macos-x86_64.tar.gz", "state": "uploaded"},
            {"id": 4, "name": "econbench-0.1.0-windows-x86_64.zip", "state": "starter"},
            {"id": 5, "name": "SHA256SUMS.txt", "state": "uploaded"},
        ],
    }
    request = httpx.Request("GET", upstream)
    with patch("econbench.downloads.httpx.get") as lookup:
        lookup.return_value = httpx.Response(200, json=[], request=request)
        assert client.get("/api/downloads").json()["status"] == "pending"
        lookup.return_value = httpx.Response(
            200,
            json=[{**release, "tag_name": "v0.2.0", "draft": True}, release],
            request=request,
        )
        response = client.get("/api/downloads")
        catalog = response.json()
        assert "test-token" not in response.text
        assert catalog["status"] == "published"
        assert catalog["release"] == "v0.1.0"
        urls = [row["url"] for row in catalog["packages"]]
        base = "/api/downloads/v0.1.0/"
        assert urls == [
            base + "econbench-0.1.0-linux-x86_64.tar.gz",
            base + "econbench-0.1.0-macos-arm64.tar.gz",
            base + "econbench-0.1.0-macos-x86_64.tar.gz",
            None,
        ]
        assert catalog["checksums_url"] == base + "SHA256SUMS.txt"
        lookup.return_value = httpx.Response(403, request=request)
        assert client.get("/api/downloads").json()["status"] == "unavailable"


def test_website_downloads_private_assets_without_a_visitor_token(tmp_path, monkeypatch):
    client = client_for(tmp_path)
    monkeypatch.setenv("ECONBENCH_RELEASES_TOKEN", "server-token")
    filename = "econbench-0.1.0-linux-x86_64.tar.gz"
    release = {
        "tag_name": "v0.1.0",
        "draft": False,
        "prerelease": False,
        "assets": [
            {"id": 1, "name": filename, "state": "uploaded"},
            {"id": 2, "name": "internal.txt", "state": "uploaded"},
        ],
    }
    request = httpx.Request("GET", "https://api.github.com/repos/phierhager/econbench/releases/tags/v0.1.0")
    signed_url = "https://release-assets.githubusercontent.com/package?signature=test"

    def upstream(binary_request):
        assert binary_request.headers["Authorization"] == "Bearer server-token"
        assert binary_request.headers["Accept"] == "application/octet-stream"
        assert binary_request.url.path.endswith("/releases/assets/1")
        return reply

    mock_client = httpx.Client(transport=httpx.MockTransport(upstream))
    path = "/api/downloads/v0.1.0/"
    reply = httpx.Response(302, headers={"Location": signed_url})
    with patch("econbench.downloads.httpx.get") as lookup:
        lookup.return_value = httpx.Response(200, json=release, request=request)
        with patch("econbench.downloads.httpx.Client", return_value=mock_client):
            redirect = client.get(path + filename, follow_redirects=False)
        assert redirect.status_code == 302
        assert redirect.headers["Location"] == signed_url
        assert redirect.headers["Cache-Control"] == "no-store"
        assert mock_client.is_closed

        mock_client = httpx.Client(transport=httpx.MockTransport(upstream))
        reply = httpx.Response(200, stream=httpx.ByteStream(b"archive bytes"))
        with patch("econbench.downloads.httpx.Client", return_value=mock_client):
            download = client.get(path + filename)
        assert download.content == b"archive bytes"
        assert download.headers["Content-Disposition"] == f'attachment; filename="{filename}"'
        assert mock_client.is_closed

        lookup.reset_mock()
        assert client.get(path + "internal.txt").status_code == 404
        lookup.assert_not_called()
        lookup.return_value = httpx.Response(200, json={**release, "draft": True}, request=request)
        assert client.get(path + filename).status_code == 404


def test_persistent_experiment_and_lossless_exports(tmp_path):
    client = client_for(tmp_path)
    config = ExperimentConfig(periods=10, seeds=[3, 4]).model_dump()
    created = client.post("/api/experiments", json=config)
    assert created.status_code == 202
    job_id = created.json()["id"]
    job = await_job(client, job_id)
    assert job["status"] == "completed", job
    assert job["progress"]["completed"] == 20
    saved = client.get(f"/api/experiments/{job_id}/export").json()
    assert saved["config"] == config
    assert len(saved["runs"]) == 2
    raw = client.get(f"/api/experiments/{job_id}/export?format=csv")
    rows = list(csv.DictReader(io.StringIO(raw.text)))
    assert len(rows) == 40
    first = saved["runs"][0]["records"][0]
    assert float(rows[0]["price"]) == first["prices"][0]
    report = client.get(f"/api/experiments/{job_id}/export?format=report")
    assert report.status_code == 200
    assert "95% Student t" in report.text
    # The completed experiment survives opening the registry again.
    assert Store(tmp_path).get(job_id)["result"] == saved


def test_invalid_settings_and_cross_origin_are_rejected(tmp_path):
    client = client_for(tmp_path)
    config = ExperimentConfig().model_dump()
    config["seeds"] = [1, 1]
    assert client.post("/api/experiments", json=config).status_code == 422
    assert (
        client.post(
            "/api/experiments", json={}, headers={"Origin": "https://foreign.example"}
        ).status_code
        == 403
    )
    assert client.get("/api/experiments/does-not-exist").status_code == 404


def test_provider_failure_never_becomes_completed_data_or_exposes_secret(tmp_path):
    client = client_for(tmp_path)
    with patch(
        "econbench.engine.run_experiment",
        side_effect=RuntimeError("secret-key-MUST-NOT-LEAK"),
    ):
        response = client.post(
            "/api/experiments",
            json=ExperimentConfig(periods=10, seeds=[1]).model_dump(),
        )
        job = await_job(client, response.json()["id"])
    assert job["status"] == "failed"
    assert "secret-key" not in json.dumps(job)
    assert client.get(f"/api/experiments/{job['id']}/export").status_code == 409


def test_missing_provider_rejected_before_enqueuing(tmp_path):
    client = client_for(tmp_path)
    config = ExperimentConfig(periods=10, seeds=[1]).model_dump()
    config["agents"][0]["kind"] = "llm"
    with patch(
        "econbench.agents.provider_readiness", return_value={"openai": {"ready": False}}
    ):
        result = client.post("/api/experiments", json=config)
    assert result.status_code == 422
    assert client.get("/api/experiments").json() == []


def test_interrupted_registry_is_explicit(tmp_path):
    store = Store(tmp_path)
    job = store.create(ExperimentConfig().model_dump())
    store.update(job, status="running")
    reopened = Store(tmp_path)
    assert reopened.get(job)["status"] == "interrupted"
