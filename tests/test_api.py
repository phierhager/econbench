import csv
import io
import json
import time
from unittest.mock import patch

from fastapi.testclient import TestClient
from pydantic import ValidationError
import pytest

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


def test_baseline_study_can_exceed_both_llm_size_limits():
    config = ExperimentConfig(periods=10_001, seeds=list(range(16)))
    assert config.periods == 10_001
    assert config.periods * len(config.seeds) * len(config.agents) > 300_000


@pytest.mark.parametrize(
    "periods,seeds,interval,error",
    [
        (10_001, 1, 500, "10,000 rounds per seed"),
        (6_000, 26, 500, "300,000 firm-periods"),
        (5_001, 2, 1, "10,000 model calls"),
    ],
)
def test_mixed_studies_still_enforce_model_limits(periods, seeds, interval, error):
    config = ExperimentConfig().model_dump()
    config["periods"] = periods
    config["seeds"] = list(range(seeds))
    config["agents"][0].update(kind="llm", interval=interval)
    with pytest.raises(ValidationError, match=error):
        ExperimentConfig.model_validate(config)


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
