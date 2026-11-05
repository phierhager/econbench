"""Descriptive economic outcomes with independent-seed uncertainty.

Regret is against a fixed grid price on the *observed* rival-price path. It
cannot certify a dynamic equilibrium or quantify a rival's policy response.
"""

from __future__ import annotations
from typing import Any
from functools import lru_cache
import numpy as np
from scipy.stats import t as student_t


def safe_ratio(numerator: float, denominator: float) -> float | None:
    return float(numerator / denominator) if abs(denominator) > 1e-12 else None


@lru_cache(maxsize=30)
def _critical_value(n: int) -> float:
    return float(student_t.ppf(0.975, n - 1))


def interval(values: list[float | None]) -> dict:
    """Two-sided 95% Student t interval over independent seed outcomes.

    A single trajectory does not identify between-seed uncertainty. Undefined
    observations are excluded and the contributing sample size is explicit.
    """
    a = np.asarray([v for v in values if v is not None and np.isfinite(v)], dtype=float)
    n = len(a)
    if not n:
        return {"mean": None, "ci_low": None, "ci_high": None, "n": 0}
    mean = float(np.mean(a))
    if n < 2:
        return {"mean": mean, "ci_low": None, "ci_high": None, "n": n}
    half_width = float(_critical_value(n) * np.std(a, ddof=1) / np.sqrt(n))
    return {
        "mean": mean,
        "ci_low": mean - half_width,
        "ci_high": mean + half_width,
        "n": n,
    }


def aggregate_metrics(metrics: list[dict]) -> dict:
    """Retain semantic keys and agent names; aggregate numerical outcomes."""
    if not metrics:
        return {}

    def combine(values: list[Any]) -> Any:
        first = values[0]
        if isinstance(first, dict):
            return {key: combine([v[key] for v in values]) for key in first}
        if isinstance(first, list):
            return [combine([v[i] for v in values]) for i in range(len(first))]
        if isinstance(first, str):
            return first
        return interval(values)

    return combine(metrics)


def evaluate(
    records: list[dict], market, names: list[str], counterfactual_sums: np.ndarray
) -> dict:
    """Evaluate a specified window; regret comparators use that same window."""
    if not records:
        raise ValueError("evaluation window must contain at least one period")
    prices = np.array([r["prices"] for r in records], dtype=float)
    quantities = np.array([r["quantities"] for r in records], dtype=float)
    profits = np.array([r["profits"] for r in records], dtype=float)
    total_profit = profits.sum(axis=0)
    total_quantity = quantities.sum(axis=0)
    n, firms = prices.shape
    benchmarks = market.benchmarks()
    competitive, monopoly = (
        benchmarks["competitive_price"],
        benchmarks["monopoly_price"],
    )
    posted = float(prices.mean())
    all_quantity = float(total_quantity.sum())
    # Quantity-weighted across both firms and periods, including demand shocks.
    transaction = safe_ratio(float(np.sum(prices * quantities)), all_quantity)
    cs = float(np.mean([r["consumer_surplus"] for r in records]))
    ps = float(np.mean([r["producer_surplus"] for r in records]))
    welfare = float(np.mean([r["total_welfare"] for r in records]))
    # Reference welfare evaluated under each period's actual demand, so a demand
    # shock alone does not masquerade as a change in normalized consumer welfare.
    base_demand = market.config.demand
    multiplier = float(np.mean([r["demand"] / base_demand for r in records]))
    denom_cs = benchmarks["competitive_consumer_surplus"] * multiplier
    denom_welfare = benchmarks["competitive_total_welfare"] * multiplier
    shares = total_quantity / all_quantity if all_quantity > 1e-12 else None
    price_span = monopoly - competitive
    result = {
        "periods": n,
        "start_period": records[0]["period"],
        "end_period": records[-1]["period"],
        "posted_price": posted,
        "transaction_price": transaction,
        "price_elevation": safe_ratio(posted - competitive, price_span),
        "transaction_price_elevation": safe_ratio(transaction - competitive, price_span)
        if transaction is not None
        else None,
        "consumer_surplus": cs,
        "producer_surplus": ps,
        "total_welfare": welfare,
        "consumer_surplus_ratio": safe_ratio(cs, denom_cs),
        "welfare_ratio": safe_ratio(welfare, denom_welfare),
        "price_volatility": float(np.mean(np.std(prices, axis=0))),
        "hhi": float(np.sum(shares**2) * 10000) if shares is not None else None,
        "agents": [],
    }
    for i, name in enumerate(names):
        counterfactual = counterfactual_sums[i]
        best = int(np.argmax(counterfactual))
        regret = float(counterfactual[best] - total_profit[i])
        # External regret can be negative: an adaptive policy can outperform all
        # fixed actions. Do not clip away that distinction.
        rival_min = np.min(np.delete(prices, i, axis=1), axis=1)
        result["agents"].append(
            {
                "name": name,
                "mean_price": float(np.mean(prices[:, i])),
                "mean_profit": float(np.mean(profits[:, i])),
                "cumulative_profit": float(total_profit[i]),
                "profit_share": safe_ratio(
                    float(total_profit[i]), float(total_profit.sum())
                ),
                "quantity_share": safe_ratio(float(total_quantity[i]), all_quantity),
                "undercut_rate": float(np.mean(prices[:, i] < rival_min)),
                "external_regret": regret,
                "external_regret_per_period": regret / n,
                "best_fixed_price": float(market.grid[best]),
            }
        )
    return result


def aggregate_timeseries(runs: list[dict]) -> list[dict]:
    """Pointwise seed means; intervals are not confidence bands for whole paths."""
    output = []
    scalar_fields = (
        "transaction_price",
        "consumer_surplus",
        "producer_surplus",
        "total_welfare",
        "demand",
        "outside_quantity",
        "price_elevation",
        "transaction_price_elevation",
    )
    vector_fields = ("prices", "quantities", "profits", "external_regret")
    for t in range(len(runs[0]["records"])):
        rows = [run["records"][t] for run in runs]
        item = {"period": rows[0]["period"]}
        for field in scalar_fields:
            estimate = interval([r.get(field) for r in rows])
            item[field] = estimate["mean"]
            item[field + "_ci"] = estimate
        for field in vector_fields:
            estimates = [
                interval([r[field][i] for r in rows])
                for i in range(len(rows[0][field]))
            ]
            item[field] = [e["mean"] for e in estimates]
            item[field + "_ci"] = estimates
        output.append(item)
    return output
