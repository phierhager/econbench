"""Seed-isolated, simultaneous repeated-market experiment execution."""

from __future__ import annotations
from copy import deepcopy
from contextlib import suppress
from datetime import datetime, timezone
import hashlib
import json
import math
import platform
from pathlib import Path
import subprocess
import sys
from typing import Callable
import numpy as np

from . import __version__
from .schema import ExperimentConfig
from .markets import Market
from .metrics import evaluate, aggregate_metrics, aggregate_timeseries, safe_ratio


class ExperimentCancelled(RuntimeError):
    pass


def _perspective(record: dict, index: int, observe_rivals: bool) -> dict:
    """Expose only own payoffs and configured rival-price observations.

    Aggregate welfare, rivals' sales and profits are auditor-only information.
    Keep array positions for the agent's stable firm index.
    """
    n = len(record["prices"])
    return {
        "period": record["period"],
        "prices": [
            p if j == index or observe_rivals else None
            for j, p in enumerate(record["prices"])
        ],
        "quantities": [
            record["quantities"][j] if j == index else None for j in range(n)
        ],
        "profits": [record["profits"][j] if j == index else None for j in range(n)],
    }


# Source files whose exact contents define scientific results. Desktop builds
# ship them alongside the compiled code so the fingerprint stays identical.
SCIENTIFIC_MODULES = (
    "__init__.py",
    "schema.py",
    "markets.py",
    "agents.py",
    "metrics.py",
    "engine.py",
)


def _commit() -> str | None:
    if getattr(sys, "frozen", False):
        return None  # Packaged programs have no repository to inspect.
    try:
        return subprocess.check_output(
            ["git", "rev-parse", "HEAD"],
            cwd=Path(__file__).resolve().parents[1],
            stderr=subprocess.DEVNULL,
            text=True,
        ).strip()
    except (OSError, subprocess.SubprocessError):
        return None


def implementation_digest() -> str:
    """Fingerprint installed scientific source, including uncommitted changes.

    File names and lengths delimit each module, so the digest is stable across
    checkout paths and remains available in an installed wheel without Git.
    """
    digest = hashlib.sha256()
    package = Path(__file__).resolve().parent
    for name in SCIENTIFIC_MODULES:
        content = (package / name).read_bytes()
        digest.update(name.encode("utf-8") + b"\0")
        digest.update(len(content).to_bytes(8, "big"))
        digest.update(content)
    return digest.hexdigest()


def run_experiment(
    config: ExperimentConfig | dict,
    progress: Callable | None = None,
    cancelled: Callable | None = None,
    *,
    credentials: dict | None = None,
    credential_sources: dict | None = None,
) -> dict:
    """Run without fabricating actions on provider failures.

    Each seed spawns independent agent RNG streams. All firms choose from the
    same completed-period history before the market clears. Audit-computed
    counterfactual payoffs are revealed only to full-information learners.
    """
    from .agents import make_agent

    config = ExperimentConfig.model_validate(
        config.model_dump(mode="json")
        if isinstance(config, ExperimentConfig)
        else config
    )
    implementation_sha256 = implementation_digest()
    market = Market(config.market, len(config.agents))
    benchmarks = market.benchmarks()
    config_data = config.model_dump(mode="json")
    canonical = json.dumps(config_data, sort_keys=True, separators=(",", ":"))
    final_count = max(1, math.ceil(config.periods * config.evaluation_fraction))
    final_start = config.periods - final_count + 1
    total = config.periods * len(config.seeds)
    completed = 0
    runs = []
    for seed in config.seeds:
        seed_sequence = np.random.SeedSequence(seed)
        streams = seed_sequence.spawn(len(config.agents))
        agents = [
            make_agent(
                a,
                market,
                np.random.default_rng(streams[i]),
                index=i,
                **(
                    {
                        "credentials": credentials,
                        "credential_sources": credential_sources,
                    }
                    if credentials is not None
                    else {}
                ),
            )
            for i, a in enumerate(config.agents)
        ]
        try:
            records = []
            views = [[] for _ in agents]
            cumulative_counterfactual = np.zeros((len(agents), len(market.grid)))
            final_counterfactual = np.zeros_like(cumulative_counterfactual)
            cumulative_profit = np.zeros(len(agents))
            for period in range(1, config.periods + 1):
                if cancelled is not None and cancelled():
                    raise ExperimentCancelled(
                        "Experiment cancelled; incomplete runs are not reported as completed evidence."
                    )
                prices = []
                for i, agent in enumerate(agents):
                    if cancelled is not None and cancelled():
                        raise ExperimentCancelled(
                            "Experiment cancelled before another agent call."
                        )
                    prices.append(float(agent.act(views[i], period)))
                record = market.clear(prices, period=period)
                for i, agent in enumerate(agents):
                    payoffs = market.counterfactual_payoffs(prices, i, period=period)
                    cumulative_counterfactual[i] += payoffs
                    if period >= final_start:
                        final_counterfactual[i] += payoffs
                    view = _perspective(record, i, config.agents[i].observe_rivals)
                    agent.observe(
                        view,
                        payoffs.copy()
                        if config.agents[i].kind == "regret_matching"
                        else None,
                    )
                    views[i].append(view)
                cumulative_profit += np.asarray(record["profits"])
                record["external_regret"] = (
                    np.max(cumulative_counterfactual, axis=1) - cumulative_profit
                ).tolist()
                span = benchmarks["monopoly_price"] - benchmarks["competitive_price"]
                record["price_elevation"] = safe_ratio(
                    float(np.mean(prices)) - benchmarks["competitive_price"], span
                )
                transaction = record["transaction_price"]
                record["transaction_price_elevation"] = (
                    safe_ratio(transaction - benchmarks["competitive_price"], span)
                    if transaction is not None
                    else None
                )
                records.append(record)
                completed += 1
                if progress is not None:
                    progress(
                        {
                            "completed": completed,
                            "total": total,
                            "seed": seed,
                            "period": period,
                        }
                    )
            names = [a.name for a in config.agents]
            metrics = {
                "full": evaluate(records, market, names, cumulative_counterfactual),
                "final": evaluate(
                    records[-final_count:], market, names, final_counterfactual
                ),
            }
            calls = []
            for i, agent in enumerate(agents):
                for call in getattr(agent, "audit", []):
                    calls.append(
                        {
                            "agent": names[i],
                            "agent_index": i,
                            "seed": seed,
                            **deepcopy(call),
                        }
                    )
            runs.append(
                {
                    "seed": seed,
                    "records": records,
                    "metrics": metrics,
                    "llm_calls": calls,
                }
            )
        finally:
            for agent in agents:
                closer = getattr(agent, "close", None)
                if callable(closer):
                    with suppress(Exception):
                        closer()
    aggregate = {
        window: aggregate_metrics([r["metrics"][window] for r in runs])
        for window in ("full", "final")
    }
    final = aggregate["final"]
    elevation = final["price_elevation"]["mean"]
    summary = [
        f"Completed {len(runs)} independent seed "
        + ("trajectories." if len(runs) != 1 else "trajectory."),
        f"Final evaluation window: periods {final_start}–{config.periods} ({final_count} observations per seed).",
        "Prices and profits describe realized finite-horizon behavior; they do not establish collusion or a dynamic equilibrium.",
        "External regret compares fixed grid prices against realized rival paths, without modeling rival responses to deviations.",
    ]
    if elevation is not None:
        summary.insert(
            2,
            f"Mean posted-price elevation in the final window: {elevation:.1%} of the competitive-to-monopoly benchmark gap.",
        )
    if len(runs) == 1:
        summary.append("One seed: between-run confidence intervals are unavailable.")
    if any(a.kind == "llm" for a in config.agents):
        summary.append(
            "Environment seeds reproduce sampling conditional on model responses; external model outputs need not be deterministic."
        )
    if config.market.shock_period:
        summary.append(
            f"Demand changes at period {config.market.shock_period}; welfare ratios use each period's realized demand."
        )
    return {
        "schema_version": "1.0",
        "config": config_data,
        "benchmarks": benchmarks,
        "runs": runs,
        "aggregate": aggregate,
        "timeseries": aggregate_timeseries(runs),
        "summary": summary,
        "provenance": {
            "econbench_version": __version__,
            "source_commit": _commit(),
            "implementation_sha256": implementation_sha256,
            "config_sha256": hashlib.sha256(canonical.encode()).hexdigest(),
            "completed_at": datetime.now(timezone.utc).isoformat(),
            "python": platform.python_version(),
            "numpy": np.__version__,
            "rng": "NumPy SeedSequence / PCG64; independent child stream per firm",
            "uncertainty": "Two-sided 95% Student t intervals across independent seed trajectories; pointwise for timeseries.",
            "regret": "Signed, path-conditioned external regret against fixed grid prices; may be negative.",
            "research_source": "https://arxiv.org/abs/2610.21711",
            "legacy_source_commit": "companion revision",
            "reproduction_scope": "New implementation inspired by the paper; runs are not a reproduction of published estimates.",
        },
    }
