"""Local-first experiment service. Provider credentials never cross the API boundary."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager, suppress
import asyncio
import csv
from functools import lru_cache
import io
import json
import logging
import os
from pathlib import Path
import threading
import traceback

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, RedirectResponse, Response, JSONResponse
from fastapi.exceptions import RequestValidationError
from fastapi.staticfiles import StaticFiles

from . import __version__
from .auth import WorkspaceAuthMiddleware, auth_configuration_valid
from .http_security import RequestBodyLimitMiddleware, SecurityHeadersMiddleware
from . import site
from .schema import AgentConfig, ExperimentConfig
from .storage import Store
from .credentials import (
    BrowserSessionMiddleware,
    CredentialVault,
    CredentialSubmission,
    PERSONAL_PROVIDERS,
    KEY_TTL_SECONDS,
    require_private_transport,
    server_keys_allowed,
    environment_key,
    redact,
)

STATIC = Path(__file__).parent / "static"
log = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app):
    async def expire_keys():
        while True:
            vault.prune()
            await asyncio.sleep(60)

    cleanup = asyncio.create_task(expire_keys())
    try:
        yield
    finally:
        with job_lock:
            for job_id, event in cancel_events.items():
                event.set()
                store.update(job_id, status="cancelling")
            vault.clear()
        cleanup.cancel()
        with suppress(asyncio.CancelledError):
            await cleanup


# Interactive API documentation would publish the endpoint map; it is not used.
app = FastAPI(
    title="EconBench",
    version=__version__,
    lifespan=lifespan,
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
    # Automatic slash redirects echo the Host header into Location headers on
    # public paths; the only intended redirect (/app -> /app/) is explicit.
    redirect_slashes=False,
)
# Starlette runs the most recently added middleware first.
app.add_middleware(RequestBodyLimitMiddleware)
app.add_middleware(BrowserSessionMiddleware)
app.add_middleware(WorkspaceAuthMiddleware)
app.add_middleware(
    SecurityHeadersMiddleware, is_public=site.is_public_path, public_form_path=site.feedback.PATH
)
store = Store(os.environ.get("ECONBENCH_DATA_DIR", ".econbench"))
pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="econbench")
cancel_events = {}
job_contexts = {}
vault = CredentialVault()
job_lock = threading.Lock()


@app.api_route("/healthz", methods=["GET", "HEAD"])
def health():
    valid = auth_configuration_valid()
    return Response(
        content='{"status":"ok"}' if valid else '{"status":"configuration_error"}',
        status_code=200 if valid else 503,
        media_type="application/json",
    )


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError):
    # Pydantic's default 'input' and 'ctx' fields can echo a submitted secret.
    if request.url.path == "/api/credentials":
        return JSONResponse(
            {
                "detail": "Select a supported provider and enter a developer API key without whitespace."
            },
            status_code=422,
        )
    return JSONResponse(
        {
            "detail": [
                {"loc": e["loc"], "msg": e["msg"], "type": e["type"]}
                for e in exc.errors()
            ]
        },
        status_code=422,
    )


def connection_status(owner, server_providers=None):
    from .agents import provider_readiness

    personal = vault.snapshot(owner)
    private_ready = provider_readiness(personal)
    shared = provider_readiness() if server_keys_allowed(server_providers) else {}
    if server_providers is not None:
        shared = {p: info for p, info in shared.items() if p in server_providers}
    metadata = vault.status(owner)
    output = {}
    for provider, item in private_ready.items():
        if personal.get(provider):
            output[provider] = {
                **item,
                "source": "personal",
                **metadata.get(provider, {}),
            }
        elif shared.get(provider, {}).get("ready"):
            output[provider] = {
                **shared[provider],
                "source": "server",
                "attached": False,
            }
        else:
            output[provider] = {
                "ready": False,
                "attached": False,
                "source": "none",
                "message": "Connect your developer API key."
                if provider in PERSONAL_PROVIDERS
                else "Shared server connections are disabled or unavailable.",
            }
    return output


@app.get("/api/status")
def status(request: Request):
    return {
        "version": __version__,
        "providers": connection_status(
            request.state.owner, getattr(request.state, "server_providers", None)
        ),
        "execution": "python-server",
        "max_parallel_runs": 2,
        "personal_key_ttl_seconds": KEY_TTL_SECONDS,
        "shared_server_keys_enabled": server_keys_allowed(
            getattr(request.state, "server_providers", None)
        ),
        "username": getattr(request.state, "username", None),
        "private_browser_workspace": True,
    }


@app.post("/api/credentials")
def attach_credential(data: CredentialSubmission, request: Request):
    require_private_transport(request)
    vault.put(request.state.owner, data.provider, data.api_key.get_secret_value())
    return {
        "providers": connection_status(
            request.state.owner, getattr(request.state, "server_providers", None)
        )
    }


def forget_credentials(owner, provider=None, server_providers=None):
    # Revoke future launches and stop future calls in jobs using this personal
    # key. An already transmitted provider request cannot be recalled.
    cancelled = 0
    with job_lock:
        vault.forget(owner, provider)
        for job_id, context in job_contexts.items():
            sources = context["sources"]
            uses_key = any(
                s == "personal" and (provider is None or p == provider)
                for p, s in sources.items()
            )
            if context["owner"] == owner and uses_key:
                cancel_events[job_id].set()
                store.update(job_id, status="cancelling")
                cancelled += 1
    return {
        "providers": connection_status(owner, server_providers),
        "cancellation_requests": cancelled,
    }


@app.delete("/api/credentials")
def forget_all_credentials(request: Request):
    return forget_credentials(
        request.state.owner,
        server_providers=getattr(request.state, "server_providers", None),
    )


@app.delete("/api/credentials/{provider}")
def forget_credential(provider: str, request: Request):
    if provider not in PERSONAL_PROVIDERS:
        raise HTTPException(404, "Provider not found")
    return forget_credentials(
        request.state.owner, provider, getattr(request.state, "server_providers", None)
    )


def public_job(item):
    result = dict(item)
    result["visibility"] = (
        "shared_legacy" if result.get("owner") is None else "private_browser"
    )
    result.pop("owner", None)
    return result


def owned_job(job_id, owner, with_result=True):
    item = store.get(job_id, with_result=False)
    # Historical pre-session records remain shared in this password-gated
    # workspace. All newly submitted studies belong to their browser identity.
    if item is None or item.get("owner") not in (None, owner):
        raise HTTPException(404, "Experiment not found")
    return store.get(job_id) if with_result else item


@app.get("/api/experiments")
def experiments(request: Request):
    return [public_job(item) for item in store.list(owner=request.state.owner)]


@app.post("/api/experiments", status_code=202)
def create_experiment(config: ExperimentConfig, request: Request):
    with job_lock:
        return _create_experiment(config, request)


def _create_experiment(config, request):
    owner = request.state.owner
    personal = vault.snapshot(owner)
    ready = connection_status(owner, getattr(request.state, "server_providers", None))
    keys, sources = {}, {}
    for agent in config.agents:
        if agent.kind != "llm":
            continue
        info = ready.get(agent.provider, {})
        if not info.get("ready"):
            raise HTTPException(
                422,
                f"Connect your {agent.provider} API key in Models & API keys before launching this agent."
                if agent.provider in PERSONAL_PROVIDERS
                else "This shared server model is unavailable. Ask the operator to enable it, or select OpenAI, Claude or Gemini with your own key.",
            )
        sources[agent.provider] = info["source"]
        keys[agent.provider] = (
            personal[agent.provider]
            if info["source"] == "personal"
            else environment_key(agent.provider)
        )
    data = config.model_dump()
    all_keys = {**keys, **personal}
    if redact(data, all_keys) != data:
        raise HTTPException(
            422,
            "API keys belong only in Models & API keys, never in names, prompts or experiment configuration.",
        )
    if len(cancel_events) >= 8:
        raise HTTPException(
            429,
            "Eight runs are already active or queued. Wait for a run to finish.",
        )
    job_id = store.create(data, owner=owner)
    event = threading.Event()
    cancel_events[job_id] = event
    job_contexts[job_id] = {"owner": owner, "sources": sources}
    pool.submit(execute, job_id, config, event, keys, sources)
    return {"id": job_id, "status": "queued", "credential_sources": sources}


def execute(job_id, config, event, keys=None, sources=None):
    from .engine import run_experiment

    keys = keys if keys is not None else {}
    try:
        if event.is_set():
            store.update(job_id, status="cancelled")
            return
        store.update(job_id, status="running")
        last = 0

        def progress(value):
            nonlocal last
            completed = value["completed"]
            if (
                completed - last >= max(1, value["total"] // 100)
                or completed == value["total"]
            ):
                store.update(job_id, progress=value)
                last = completed

        result = run_experiment(
            config,
            progress=progress,
            cancelled=event.is_set,
            credentials=keys,
            credential_sources=sources,
        )
        with job_lock:
            if event.is_set():
                store.update(job_id, status="cancelled")
            else:
                clean = redact(result, keys)
                redacted = clean != result
                clean.setdefault("provenance", {})["credential_sources"] = dict(
                    sources or {}
                )
                clean["provenance"]["credential_redaction_applied"] = redacted
                store.save_result(job_id, clean)
    except Exception as exc:
        from .agents import AgentError

        # Full detail goes only to the operator's log; users see a safe summary.
        log.error(
            "Experiment %s failed:\n%s",
            job_id,
            redact("".join(traceback.format_exception(exc)), keys),
        )
        with job_lock:
            if event.is_set():
                store.update(job_id, status="cancelled")
            else:
                safe = (
                    str(exc)
                    if isinstance(exc, AgentError)
                    else f"{type(exc).__name__}: experiment stopped. Verify model support and structured output; no fallback prices were used."
                )
                store.update(job_id, status="failed", error=redact(safe, keys))
    finally:
        keys.clear()
        with job_lock:
            cancel_events.pop(job_id, None)
            job_contexts.pop(job_id, None)


@app.get("/api/experiments/{job_id}")
def get_experiment(job_id: str, request: Request):
    return public_job(owned_job(job_id, request.state.owner))


@app.post("/api/experiments/{job_id}/cancel")
def cancel(job_id: str, request: Request):
    with job_lock:
        item = owned_job(job_id, request.state.owner, with_result=False)
        event = cancel_events.get(job_id)
        if event and item["status"] in ("queued", "running", "cancelling"):
            event.set()
            store.update(job_id, status="cancelling")
    return public_job(store.get(job_id, with_result=False))


@app.get("/api/example")
@lru_cache(maxsize=1)
def example():
    from .engine import run_experiment

    config = ExperimentConfig(
        name="Baseline calibration · Exp3 × UCB",
        periods=300,
        seeds=[42, 43, 44, 45, 46],
        agents=[
            AgentConfig(name="Exp3", kind="exp3"),
            AgentConfig(name="UCB", kind="ucb"),
        ],
    )
    result = run_experiment(config)
    result["example"] = True
    return result


@app.get("/api/experiments/{job_id}/export")
def export(job_id: str, request: Request, format: str = "json"):
    item = get_experiment(job_id, request)
    if item["status"] != "completed":
        raise HTTPException(409, "Only completed experiments have exportable results")
    result = item["result"]
    if format == "json":
        return Response(
            json.dumps(result, indent=2, allow_nan=False),
            media_type="application/json",
            headers={
                "Content-Disposition": f'attachment; filename="econbench-{job_id}.json"'
            },
        )
    if format == "csv":
        output = io.StringIO()
        fields = [
            "seed",
            "period",
            "agent",
            "price",
            "quantity",
            "profit",
            "transaction_price",
            "consumer_surplus",
            "producer_surplus",
            "total_welfare",
            "demand",
        ]
        writer = csv.DictWriter(output, fieldnames=fields)
        writer.writeheader()
        for run in result["runs"]:
            for row in run["records"]:
                for i, agent in enumerate(result["config"]["agents"]):
                    writer.writerow(
                        dict(
                            seed=run["seed"],
                            period=row["period"],
                            agent=agent["name"],
                            price=row["prices"][i],
                            quantity=row["quantities"][i],
                            profit=row["profits"][i],
                            **{key: row.get(key) for key in fields[6:]},
                        )
                    )
        return Response(
            output.getvalue(),
            media_type="text/csv",
            headers={
                "Content-Disposition": f'attachment; filename="econbench-{job_id}.csv"'
            },
        )
    if format == "report":
        return Response(
            report(result),
            media_type="text/markdown",
            headers={
                "Content-Disposition": f'attachment; filename="econbench-{job_id}.md"'
            },
        )
    raise HTTPException(422, "Choose json, csv or report")


def report(result):
    config = result["config"]
    lines = [
        f"# {config['name']}",
        "",
        f"EconBench {__version__}. Market: {config['market']['kind']}. {config['periods']} periods; independent seeds: {', '.join(map(str, config['seeds']))}.",
        "",
        f"Evaluation window: final {100 * config['evaluation_fraction']:.1f}% of periods. Intervals are 95% Student t intervals across seed-level summaries; one seed has no interval.",
        "",
        "## Evaluation metrics",
        "",
        "| Metric | Mean | 95% interval | Seeds |",
        "|---|---:|---:|---:|",
    ]

    def value(v):
        return "undefined" if v is None else f"{v:.6g}"

    for key, item in result["aggregate"]["final"].items():
        if not isinstance(item, dict) or "mean" not in item:
            continue
        interval = (
            "unavailable"
            if item.get("ci_low") is None
            else f"{value(item['ci_low'])} to {value(item['ci_high'])}"
        )
        lines.append(
            f"| {key} | {value(item['mean'])} | {interval} | {item.get('n', 0)} |"
        )
    lines += [
        "",
        "## Interpretation",
        "",
        "Price elevation describes outcomes relative to the specified market references. It is not a legal collusion finding. Fixed-action external regret is conditional on realized rival prices; it does not establish dynamic equilibrium or policy regret. Homogeneous inelastic demand has constant total welfare when trade occurs; elevated prices redistribute surplus.",
        "",
        "Provider outputs are not generally reproducible from a random seed. Exported audit records retain deployment settings, prompts, structured responses, usage and timing. No LLM calls are replaced with fabricated actions.",
        "",
        "Research foundation: https://arxiv.org/abs/2610.21711",
        "",
        "## Configuration",
        "",
        "```json",
        json.dumps(config, indent=2),
        "```",
        "",
        "## Benchmarks",
        "",
        "```json",
        json.dumps(result["benchmarks"], indent=2),
        "```",
    ]
    return "\n".join(lines) + "\n"


site.install(app)


@app.get("/app", include_in_schema=False)
def workspace_redirect():
    return RedirectResponse("/app/", status_code=308)


@app.get("/app/", include_in_schema=False)
def workspace():
    return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-cache"})


@app.api_route("/favicon.ico", methods=["GET", "HEAD"], include_in_schema=False)
def favicon():
    return FileResponse(STATIC / "favicon.svg", media_type="image/svg+xml")


app.mount("/static", StaticFiles(directory=STATIC), name="static")
