"""Local-first experiment service. Provider credentials never cross the API boundary."""

from concurrent.futures import ThreadPoolExecutor
import csv
from functools import lru_cache
import io
import json
import os
from pathlib import Path
import threading
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles

from . import __version__
from .auth import WorkspaceAuthMiddleware, auth_configuration_valid
from .schema import AgentConfig, ExperimentConfig
from .storage import Store

STATIC = Path(__file__).parent / "static"
app = FastAPI(title="EconBench", version=__version__)
app.add_middleware(WorkspaceAuthMiddleware)
store = Store(os.environ.get("ECONBENCH_DATA_DIR", ".econbench"))
pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="econbench")
cancel_events = {}
job_lock = threading.Lock()


@app.middleware("http")
async def same_origin_writes(request: Request, call_next):
    if request.method in ("POST", "DELETE", "PUT", "PATCH"):
        origin = request.headers.get("origin")
        if origin and urlsplit(origin).netloc != request.headers.get("host"):
            return Response(
                "Cross-origin experiment mutations are disabled", status_code=403
            )
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "same-origin"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; style-src 'self' 'unsafe-inline'; script-src 'self'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'"
    )
    return response


@app.get("/healthz")
def health():
    valid = auth_configuration_valid()
    return Response(
        content='{"status":"ok"}' if valid else '{"status":"configuration_error"}',
        status_code=200 if valid else 503,
        media_type="application/json",
    )


@app.get("/api/status")
def status():
    from .agents import provider_readiness

    return {
        "version": __version__,
        "providers": provider_readiness(),
        "execution": "local-server",
        "max_parallel_runs": 2,
    }


@app.get("/api/experiments")
def experiments():
    return store.list()


@app.post("/api/experiments", status_code=202)
def create_experiment(config: ExperimentConfig):
    from .agents import provider_readiness

    ready = provider_readiness()
    # Readiness format is normalized by the adapter; never expose env values.
    for agent in config.agents:
        if agent.kind == "llm":
            item = ready.get(agent.provider, {})
            available = (
                item.get("ready", item.get("available", False))
                if isinstance(item, dict)
                else bool(item)
            )
            if not available:
                raise HTTPException(
                    422,
                    f"Provider {agent.provider} is unavailable. Configure its server environment and install the provider SDK.",
                )
    with job_lock:
        if len(cancel_events) >= 8:
            raise HTTPException(
                429,
                "Eight runs are already active or queued. Wait for a run to finish.",
            )
        job_id = store.create(config.model_dump())
        event = threading.Event()
        cancel_events[job_id] = event
        pool.submit(execute, job_id, config, event)
    return {"id": job_id, "status": "queued"}


def execute(job_id, config, event):
    from .engine import run_experiment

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

        result = run_experiment(config, progress=progress, cancelled=event.is_set)
        with job_lock:
            if event.is_set():
                store.update(job_id, status="cancelled")
            else:
                store.save_result(job_id, result)
    except Exception as exc:
        from .agents import AgentError

        with job_lock:
            if event.is_set():
                store.update(job_id, status="cancelled")
            else:
                # AgentError contains adapter-controlled diagnostics. Raw SDK
                # exceptions may contain credentials, headers or request URLs.
                safe = (
                    str(exc)
                    if isinstance(exc, AgentError)
                    else f"{type(exc).__name__}: experiment stopped. Verify provider/model support and structured output; no fallback prices were used."
                )
                store.update(job_id, status="failed", error=safe)
    finally:
        with job_lock:
            cancel_events.pop(job_id, None)


@app.get("/api/experiments/{job_id}")
def get_experiment(job_id: str):
    item = store.get(job_id)
    if item is None:
        raise HTTPException(404, "Experiment not found")
    return item


@app.post("/api/experiments/{job_id}/cancel")
def cancel(job_id: str):
    with job_lock:
        event = cancel_events.get(job_id)
        item = store.get(job_id, with_result=False)
        if item is None:
            raise HTTPException(404, "Experiment not found")
        if event and item["status"] in ("queued", "running", "cancelling"):
            event.set()
            store.update(job_id, status="cancelling")
    return store.get(job_id, with_result=False)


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
def export(job_id: str, format: str = "json"):
    item = get_experiment(job_id)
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


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")


app.mount("/static", StaticFiles(directory=STATIC), name="static")
