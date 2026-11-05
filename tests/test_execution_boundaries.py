"""Cancellation must stop before another model call and preserve terminal states."""

import threading
from unittest.mock import patch

from fastapi.testclient import TestClient
import pytest

from econbench import api
from econbench.engine import run_experiment, ExperimentCancelled
from econbench.schema import ExperimentConfig
from econbench.storage import Store
from test_api import await_job


def test_cancellation_stops_before_next_agent_action():
    event = threading.Event()

    class First:
        def act(self, history, period):
            event.set()
            return 0.1

    class Second:
        def act(self, history, period):
            raise AssertionError(
                "A second model request must not start after cancellation"
            )

    with patch("econbench.agents.make_agent", side_effect=[First(), Second()]):
        with pytest.raises(ExperimentCancelled):
            run_experiment(
                ExperimentConfig(periods=10, seeds=[1]), cancelled=event.is_set
            )


def test_cancelled_run_is_terminal_and_does_not_publish_partial_result(tmp_path):
    api.store = Store(tmp_path)
    client = TestClient(api.app, base_url="https://testserver")
    started = threading.Event()
    release = threading.Event()

    def running(*args, **kwargs):
        started.set()
        assert release.wait(3)
        return {"partial": "must not be published"}

    with patch("econbench.engine.run_experiment", side_effect=running):
        created = client.post(
            "/api/experiments",
            json=ExperimentConfig(periods=10, seeds=[1]).model_dump(),
        ).json()
        assert started.wait(2)
        assert (
            client.post(f"/api/experiments/{created['id']}/cancel").json()["status"]
            == "cancelling"
        )
        release.set()
        completed = await_job(client, created["id"])
    assert completed["status"] == "cancelled"
    assert "result" not in completed
    assert (
        client.post(f"/api/experiments/{created['id']}/cancel").json()["status"]
        == "cancelled"
    )
