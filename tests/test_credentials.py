"""Personal billing credentials must stay isolated, ephemeral and out of evidence."""

import json
import os
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from threading import Barrier, Event
from unittest.mock import patch

from fastapi.testclient import TestClient
import httpx
import numpy as np
import pytest

from econbench import api
from econbench.credentials import CredentialVault
from econbench.schema import ExperimentConfig, AgentConfig, MarketConfig
from econbench.markets import Market
from econbench.agents import make_agent, AgentError, provider_readiness
from econbench.storage import Store
from test_api import await_job

A = "personal-fixture-key-AAAAAAAA"
B = "personal-fixture-key-BBBBBBBB"


@pytest.fixture
def clients(tmp_path, monkeypatch):
    for name in (
        "ECONBENCH_PASSWORD",
        "ECONBENCH_USERS_FILE",
        "ECONBENCH_REQUIRE_AUTH",
        "ECONBENCH_ALLOW_SERVER_KEYS",
        "OPENAI_API_KEY",
        "GEMINI_API_KEY",
        "GOOGLE_API_KEY",
        "ANTHROPIC_API_KEY",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(api, "store", Store(tmp_path))
    monkeypatch.setattr(api, "vault", CredentialVault())
    return TestClient(api.app, base_url="https://testserver"), TestClient(
        api.app, base_url="https://testserver"
    )


def connect(client, provider="openai", key=A):
    result = client.post(
        "/api/credentials", json={"provider": provider, "api_key": key}
    )
    assert result.status_code == 200, result.text
    assert key not in result.text
    return result.json()


def config(provider="openai"):
    return ExperimentConfig(
        periods=10,
        seeds=[1],
        agents=[
            AgentConfig(
                name="Personal model", kind="llm", provider=provider, interval=10
            ),
            AgentConfig(name="Control", kind="fixed"),
        ],
    ).model_dump()


def test_session_cookie_and_key_isolation(clients):
    first, second = clients
    result = connect(first)
    cookie = first.cookies.get("__Host-econbench_session")
    assert len(cookie) == 43
    assert result["providers"]["openai"]["source"] == "personal"
    assert second.get("/api/status").json()["providers"]["openai"]["ready"] is False
    response = first.get("/api/status")
    assert response.headers["cache-control"] == "no-store"
    fresh = TestClient(api.app, base_url="https://testserver").get("/api/status")
    header = fresh.headers["set-cookie"].lower()
    assert "httponly" in header and "secure" in header and "samesite=strict" in header
    assert "domain=" not in header
    assert A not in response.text


def test_key_expiration_and_forget(clients, monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(api, "vault", CredentialVault(ttl=60, clock=lambda: clock[0]))
    first, _ = clients
    connect(first)
    clock[0] += 61
    assert not first.get("/api/status").json()["providers"]["openai"]["ready"]
    assert first.post("/api/experiments", json=config()).status_code == 422
    connect(first)
    result = first.delete("/api/credentials/openai")
    assert (
        result.status_code == 200 and not result.json()["providers"]["openai"]["ready"]
    )


@pytest.mark.parametrize(
    "payload",
    [
        {"api_key": A},
        {"provider": "unknown", "api_key": A},
        {"provider": "openai", "api_key": A, "other": A},
        {"provider": "openai", "api_key": A + "\n"},
    ],
)
def test_validation_never_echoes_submitted_secrets(clients, payload):
    result = clients[0].post("/api/credentials", json=payload)
    assert result.status_code == 422
    assert A not in result.text


def test_https_required_except_loopback(clients):
    remote = TestClient(api.app, base_url="http://plain.example")
    assert (
        remote.post(
            "/api/credentials", json={"provider": "openai", "api_key": A}
        ).status_code
        == 403
    )
    local = TestClient(api.app, base_url="http://127.0.0.1")
    connect(local)
    assert local.cookies.get("econbench_session")
    # A forged browser Origin cannot establish transport security.
    proxied = TestClient(api.app, base_url="http://public.example")
    assert (
        proxied.post(
            "/api/credentials",
            headers={"Origin": "https://public.example"},
            json={"provider": "openai", "api_key": B},
        ).status_code
        == 403
    )


def test_cross_origin_cannot_replace_or_clear_keys(clients):
    first, _ = clients
    connect(first)
    assert (
        first.post(
            "/api/credentials",
            headers={"Origin": "https://foreign.example"},
            json={"provider": "openai", "api_key": B},
        ).status_code
        == 403
    )
    assert (
        first.delete(
            "/api/credentials", headers={"Origin": "https://foreign.example"}
        ).status_code
        == 403
    )
    assert first.get("/api/status").json()["providers"]["openai"]["ready"]


def test_two_concurrent_users_bill_separate_keys_and_exports_are_private(
    clients, tmp_path
):
    first, second = clients
    connect(first, key=A)
    connect(second, key=B)
    barrier = Barrier(2)
    seen = []

    class Client:
        def __init__(self, api_key, **kwargs):
            assert kwargs["base_url"] == "https://api.openai.com/v1"
            self.key = api_key
            self.responses = SimpleNamespace(create=self.create)

        def create(self, **kwargs):
            seen.append(self.key)
            assert self.key not in str(kwargs["input"])
            barrier.wait(timeout=3)
            return SimpleNamespace(
                status="completed",
                model="resolved-fixture",
                output_text=json.dumps({"price": 0.2, "memory": self.key}),
                usage={"input_tokens": 4},
            )

    with patch("openai.OpenAI", Client):
        one = first.post("/api/experiments", json=config()).json()["id"]
        two = second.post("/api/experiments", json=config()).json()["id"]
        jobs = [await_job(first, one), await_job(second, two)]
    assert [j["status"] for j in jobs] == ["completed", "completed"]
    assert sorted(seen) == sorted([A, B])
    for client, job, other in [(first, one, two), (second, two, one)]:
        exported = client.get(f"/api/experiments/{job}/export").json()
        assert A not in str(exported) and B not in str(exported)
        assert exported["provenance"]["credential_sources"] == {"openai": "personal"}
        assert exported["provenance"]["credential_redaction_applied"]
        assert client.get(f"/api/experiments/{other}").status_code == 404
        assert client.get(f"/api/experiments/{other}/export").status_code == 404
        assert client.post(f"/api/experiments/{other}/cancel").status_code == 404
        assert [x["id"] for x in client.get("/api/experiments").json()] == [job]
    assert all(
        A.encode() not in p.read_bytes() and B.encode() not in p.read_bytes()
        for p in tmp_path.iterdir()
        if p.is_file()
    )


def test_server_keys_opt_in_and_personal_failure_never_falls_back(clients, monkeypatch):
    first, _ = clients
    monkeypatch.setenv("OPENAI_API_KEY", "server-fixture-never-use")
    assert first.post("/api/experiments", json=config()).status_code == 422
    monkeypatch.setenv("ECONBENCH_ALLOW_SERVER_KEYS", "true")
    assert first.get("/api/status").json()["providers"]["openai"]["source"] == "server"
    connect(first)
    seen = []

    class Failing:
        def __init__(self, api_key, **kwargs):
            seen.append(api_key)
            self.responses = SimpleNamespace(create=self.create)

        def create(self, **kwargs):
            raise RuntimeError(A)

    with patch("openai.OpenAI", Failing):
        job_id = first.post("/api/experiments", json=config()).json()["id"]
        job = await_job(first, job_id)
    assert job["status"] == "failed"
    assert seen == [A]
    assert A not in str(job)
    assert os.environ["OPENAI_API_KEY"] == "server-fixture-never-use"


def test_account_provider_permissions_and_cookie_reuse(clients, monkeypatch, tmp_path):
    from test_auth import basic

    path = tmp_path / "users.json"
    path.write_text(json.dumps({
        "researcher": {"password": "funded-secret", "server_providers": ["anthropic"]},
        "guest": {"password": "guest-secret", "server_providers": []},
    }))
    monkeypatch.setenv("ECONBENCH_USERS_FILE", str(path))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "server-anthropic-fixture")
    monkeypatch.setenv("OPENAI_API_KEY", "server-openai-fixture")
    # A global opt-in must never override a named account's restrictions.
    monkeypatch.setenv("ECONBENCH_ALLOW_SERVER_KEYS", "true")
    first, second = clients
    first.headers.update(basic("researcher", "funded-secret"))
    second.headers.update(basic("guest", "guest-secret"))
    funded = first.get("/api/status").json()
    assert funded["providers"]["anthropic"]["source"] == "server"
    assert not funded["providers"]["openai"]["ready"]
    assert funded["shared_server_keys_enabled"]
    guest = second.get("/api/status").json()
    assert not guest["providers"]["anthropic"]["ready"]
    assert not guest["shared_server_keys_enabled"]
    assert second.post("/api/experiments", json=config("anthropic")).status_code == 422
    assert first.post("/api/experiments", json=config("openai")).status_code == 422

    seen = []
    def run_stub(cfg, **kwargs):
        seen.append(dict(kwargs["credentials"]))
        return {"config": cfg.model_dump()}

    with patch("econbench.engine.run_experiment", side_effect=run_stub):
        response = first.post("/api/experiments", json=config("anthropic"))
        assert response.status_code == 202
        job_id = response.json()["id"]
        assert await_job(first, job_id)["status"] == "completed"
        assert seen == [{"anthropic": "server-anthropic-fixture"}]
        connect(first, provider="anthropic", key=A)
        response = first.post("/api/experiments", json=config("anthropic"))
        assert response.json()["credential_sources"] == {"anthropic": "personal"}
        assert await_job(first, response.json()["id"])["status"] == "completed"
        assert seen[-1] == {"anthropic": A}

        # Switching accounts in the same browser must not inherit keys or jobs.
        first.headers.update(basic("guest", "guest-secret"))
        assert not first.get("/api/status").json()["providers"]["anthropic"]["ready"]
        assert first.get(f"/api/experiments/{job_id}").status_code == 404
        assert first.get("/api/experiments").json() == []
        assert first.post("/api/experiments", json=config("anthropic")).status_code == 422
        connect(first, provider="anthropic", key=B)
        response = first.post("/api/experiments", json=config("anthropic"))
        assert response.status_code == 202
        assert await_job(first, response.json()["id"])["status"] == "completed"
        assert seen[-1] == {"anthropic": B}
        cleared = first.delete("/api/credentials").json()
        assert not cleared["providers"]["anthropic"]["ready"]
        first.headers.update(basic("researcher", "funded-secret"))
        cleared = first.delete("/api/credentials/anthropic").json()
        assert cleared["providers"]["anthropic"]["source"] == "server"
    assert "server-anthropic-fixture" not in first.get("/api/status").text


def test_reject_keys_in_prompt_before_persisting(clients):
    first, _ = clients
    connect(first)
    data = config()
    data["agents"][0]["prompt"] = "Use " + A
    assert first.post("/api/experiments", json=data).status_code == 422
    assert first.get("/api/experiments").json() == []


def test_forget_cancels_only_own_credential_runs(clients):
    first, second = clients
    connect(first)
    connect(second, key=B)
    entered = Event()
    release = Event()

    def waiting(*args, **kwargs):
        entered.set()
        assert release.wait(3)
        return {}

    with patch("econbench.engine.run_experiment", side_effect=waiting):
        job = first.post("/api/experiments", json=config()).json()["id"]
        assert entered.wait(2)
        assert second.delete("/api/credentials").json()["cancellation_requests"] == 0
        assert first.delete("/api/credentials").json()["cancellation_requests"] == 1
        release.set()
        assert await_job(first, job)["status"] == "cancelled"


def test_restart_drops_keys_but_browser_keeps_result_identity(clients, monkeypatch):
    first, _ = clients
    connect(first)
    job_id = first.post(
        "/api/experiments", json=ExperimentConfig(periods=10, seeds=[1]).model_dump()
    ).json()["id"]
    assert await_job(first, job_id)["status"] == "completed"
    monkeypatch.setattr(api, "vault", CredentialVault())
    assert not first.get("/api/status").json()["providers"]["openai"]["ready"]
    assert first.get("/api/experiments/" + job_id).status_code == 200


def test_gemini_native_json_key_header_and_no_thought_export():
    cfg = AgentConfig(
        kind="llm", provider="gemini", model="gemini-3.8-flash", temperature=None
    )
    agent = make_agent(
        cfg,
        Market(MarketConfig(), 2),
        np.random.default_rng(1),
        credentials={"gemini": A},
        credential_sources={"gemini": "personal"},
    )

    def response(request):
        assert request.url.host == "generativelanguage.googleapis.com"
        assert "key=" not in str(request.url)
        assert request.headers["x-goog-api-key"] == A
        body = json.loads(request.content)
        assert A not in str(body)
        assert (
            body["generationConfig"]["responseJsonSchema"]["additionalProperties"]
            is False
        )
        assert "temperature" not in body["generationConfig"]
        return httpx.Response(
            200,
            json={
                "modelVersion": "gemini-resolved",
                "candidates": [
                    {
                        "finishReason": "STOP",
                        "content": {
                            "parts": [
                                {"thought": True, "text": "private reasoning"},
                                {"text": '{"price":0.2,"memory":"note"}'},
                            ]
                        },
                    }
                ],
                "usageMetadata": {"promptTokenCount": 7},
            },
        )

    actual_client = httpx.Client
    with patch(
        "econbench.agents.httpx.Client",
        lambda **kwargs: actual_client(
            transport=httpx.MockTransport(response), **kwargs
        ),
    ):
        assert agent.act([], 1) == 0.2
    assert agent.audit[0]["returned_model"] == "gemini-resolved"
    assert "private reasoning" not in str(agent.audit)
    assert A not in str(agent.audit)


def test_known_models_do_not_silently_ignore_temperature():
    with pytest.raises(ValueError, match="ignores temperature"):
        AgentConfig(kind="llm", provider="gemini", model="gemini-3.8-flash")
    with pytest.raises(ValueError, match="provider-default"):
        AgentConfig(kind="llm", provider="anthropic", model="claude-sonnet-5-5")
    AgentConfig(
        kind="llm", provider="anthropic", model="claude-sonnet-5-5", temperature=None
    )


def test_only_trusted_proxy_can_establish_https(clients):
    from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

    protected = ProxyHeadersMiddleware(api.app, trusted_hosts="127.0.0.1")
    data = {"provider": "openai", "api_key": A}
    trusted = TestClient(
        protected, base_url="http://public.example", client=("127.0.0.1", 50000)
    )
    assert (
        trusted.post(
            "/api/credentials", headers={"X-Forwarded-Proto": "https"}, json=data
        ).status_code
        == 200
    )
    untrusted = TestClient(
        protected, base_url="http://public.example", client=("198.51.100.2", 50000)
    )
    assert (
        untrusted.post(
            "/api/credentials",
            headers={"X-Forwarded-Proto": "https", "Origin": "https://public.example"},
            json=data,
        ).status_code
        == 403
    )


def test_vault_capacity_expiry_and_repr_do_not_expose_keys():
    clock = [0.0]
    vault = CredentialVault(ttl=10, clock=lambda: clock[0], max_sessions=1)
    vault.put("one", "openai", A)
    assert A not in repr(vault._entries)
    with pytest.raises(Exception) as caught:
        vault.put("two", "gemini", B)
    assert getattr(caught.value, "status_code", None) == 429
    clock[0] = 11.0
    vault.prune()
    assert vault._entries == {}
    vault.put("two", "gemini", B)
    vault.clear()
    assert vault.snapshot("two") == {}


def test_legacy_registry_migrates_without_publicizing_new_runs(tmp_path):
    import sqlite3

    path = tmp_path / "experiments.sqlite3"
    with sqlite3.connect(path) as db:
        db.execute(
            "CREATE TABLE jobs (id TEXT PRIMARY KEY,status TEXT,created_at TEXT,updated_at TEXT,config TEXT,progress TEXT,error TEXT)"
        )
        db.execute(
            "INSERT INTO jobs VALUES (?,?,?,?,?,?,?)",
            ("legacy", "failed", "now", "now", "{}", "{}", None),
        )
    store = Store(tmp_path)
    assert store.get("legacy")["owner"] is None
    one = store.create(ExperimentConfig().model_dump(), owner="one")
    two = store.create(ExperimentConfig().model_dump(), owner="two")
    assert {j["id"] for j in store.list("one")} == {"legacy", one}
    assert {j["id"] for j in store.list("two")} == {"legacy", two}


def test_gemini_does_not_redirect_personal_key():
    agent = make_agent(
        AgentConfig(
            kind="llm", provider="gemini", model="gemini-3.8-flash", temperature=None
        ),
        Market(MarketConfig(), 2),
        np.random.default_rng(1),
        credentials={"gemini": A},
    )
    requests = []

    def redirect(request):
        requests.append(request)
        return httpx.Response(
            307, headers={"Location": "https://untrusted.example/stolen"}
        )

    client = httpx.Client
    with patch(
        "econbench.agents.httpx.Client",
        lambda **kwargs: client(transport=httpx.MockTransport(redirect), **kwargs),
    ):
        with pytest.raises(AgentError):
            agent.act([], 1)
    assert len(requests) == 1
    assert requests[0].url.host == "generativelanguage.googleapis.com"
    assert A not in str(agent.audit)


def test_all_three_personal_providers_execute_one_market(clients):
    first, _ = clients
    for provider, key in [
        ("openai", A),
        ("anthropic", B),
        ("gemini", "gemini-fixture-key-CCCCCCCC"),
    ]:
        connect(first, provider, key)
    seen = {}

    class OpenAI:
        def __init__(self, api_key, **kwargs):
            seen["openai"] = api_key
            assert kwargs["http_client"].follow_redirects is False
            self.http = kwargs["http_client"]
            self.responses = SimpleNamespace(
                create=lambda **kw: SimpleNamespace(
                    status="completed",
                    model="openai-fixture",
                    output_text='{"price":0.2,"memory":"note"}',
                    usage={},
                )
            )

        def close(self):
            self.http.close()

    class Anthropic:
        def __init__(self, api_key, **kwargs):
            seen["anthropic"] = api_key
            assert kwargs["base_url"] == "https://api.anthropic.com"
            assert kwargs["http_client"].follow_redirects is False
            self.http = kwargs["http_client"]
            self.messages = SimpleNamespace(create=self.create)

        def create(self, **kwargs):
            assert "temperature" not in kwargs
            assert kwargs["output_config"]["format"]["type"] == "json_schema"
            return SimpleNamespace(
                content=[
                    SimpleNamespace(type="text", text='{"price":0.23,"memory":"note"}')
                ],
                stop_reason="end_turn",
                model="claude-fixture",
                usage={},
            )

        def close(self):
            self.http.close()

    def google(request):
        seen["gemini"] = request.headers["x-goog-api-key"]
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {
                        "finishReason": "STOP",
                        "content": {
                            "parts": [{"text": '{"price":0.3,"memory":"note"}'}]
                        },
                    }
                ],
                "modelVersion": "gemini-fixture",
            },
        )

    native = httpx.Client
    cfg = ExperimentConfig(
        periods=10,
        seeds=[1],
        agents=[
            AgentConfig(name="OpenAI", kind="llm", provider="openai", interval=10),
            AgentConfig(
                name="Claude",
                kind="llm",
                provider="anthropic",
                model="claude-sonnet-5-5",
                temperature=None,
                interval=10,
            ),
            AgentConfig(
                name="Gemini",
                kind="llm",
                provider="gemini",
                model="gemini-3.8-flash",
                temperature=None,
                interval=10,
            ),
        ],
    )
    with (
        patch("openai.OpenAI", OpenAI),
        patch("anthropic.Anthropic", Anthropic),
        patch(
            "econbench.agents.httpx.Client",
            lambda **kw: native(transport=httpx.MockTransport(google), **kw),
        ),
    ):
        job = first.post("/api/experiments", json=cfg.model_dump()).json()["id"]
        result = await_job(first, job)
    assert result["status"] == "completed", result
    assert seen == {
        "openai": A,
        "anthropic": B,
        "gemini": "gemini-fixture-key-CCCCCCCC",
    }
    records = result["result"]["runs"][0]["records"]
    assert records[0]["prices"] == [0.2, 0.23, 0.3]
    assert records[0]["quantities"] == [1000, 0, 0]
    assert abs(records[0]["total_welfare"] - 260) < 1e-8
    assert result["result"]["provenance"]["credential_sources"] == dict.fromkeys(
        ("openai", "anthropic", "gemini"), "personal"
    )
    assert not result["result"]["provenance"]["credential_redaction_applied"]
    assert all(k not in str(result) for k in seen.values())


def test_real_claude_client_does_not_inherit_operator_auth_headers(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_AUTH_TOKEN", "server-bearer-fixture")
    monkeypatch.setenv(
        "ANTHROPIC_CUSTOM_HEADERS",
        "AUTHORIZATION: Bearer server-fixture\nX-API-Key: server-other-key\nanthropic-workspace-id: other-workspace",
    )
    cfg = AgentConfig(
        kind="llm", provider="anthropic", model="claude-sonnet-5-5", temperature=None
    )
    learner = make_agent(
        cfg,
        Market(MarketConfig(), 2),
        np.random.default_rng(1),
        credentials={"anthropic": A},
    )

    def respond(request):
        assert request.url.host == "api.anthropic.com"
        assert request.headers.get_list("x-api-key") == [A]
        assert "authorization" not in request.headers
        assert "anthropic-workspace-id" not in request.headers
        return httpx.Response(
            200,
            json={
                "id": "msg_fixture",
                "type": "message",
                "role": "assistant",
                "model": cfg.model,
                "content": [{"type": "text", "text": '{"price":0.2,"memory":"note"}'}],
                "stop_reason": "end_turn",
                "stop_sequence": None,
                "usage": {"input_tokens": 1, "output_tokens": 2},
            },
        )

    native = httpx.Client

    class MockClient(native):
        def __init__(self, **kwargs):
            super().__init__(transport=httpx.MockTransport(respond), **kwargs)

    with patch("econbench.agents.httpx.Client", MockClient):
        assert learner.act([], 1) == 0.2
        learner.close()
    assert learner._client is None and learner._credentials is None
    assert os.environ["ANTHROPIC_AUTH_TOKEN"] == "server-bearer-fixture"
