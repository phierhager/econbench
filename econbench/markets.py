"""Small, explicit Bertrand market mechanisms and independently computed references.

Demand is deterministic conditional on a submitted price vector. Decisions are
simultaneous; this module has no access to agent state or learning rules.
"""

from __future__ import annotations

import math
from copy import deepcopy
from typing import Sequence

import numpy as np
from scipy.optimize import brentq, minimize_scalar
from scipy.special import logsumexp

from .schema import MarketConfig


class Market:
    """Symmetric-cost homogeneous or differentiated-logit pricing market."""

    def __init__(self, config: MarketConfig, n_agents: int):
        if n_agents < 2:
            raise ValueError("a pricing market requires at least two firms")
        self.config = config
        self._benchmark_cache = None
        self.n_agents = n_agents
        self.grid = np.linspace(
            config.price_floor, config.price_ceiling, config.grid_size
        )
        # All supported treatments share a public demand-scale bound of five
        # (MarketConfig.shock_multiplier <= 5). Using the configured future
        # multiplier would leak an unannounced intervention into pre-shock
        # learning. This bound is fixed even for runs without a demand shock.
        self.profit_scale = max(
            1e-12,
            config.demand * (config.price_ceiling - config.marginal_cost) * 5.0,
        )

    def demand_at(self, period: int = 1) -> float:
        c = self.config
        return c.demand * (
            c.shock_multiplier
            if c.shock_period is not None and period >= c.shock_period
            else 1.0
        )

    def _prices(self, prices: Sequence[float]) -> np.ndarray:
        p = np.asarray(prices, dtype=float)
        if p.shape != (self.n_agents,) or not np.isfinite(p).all():
            raise ValueError("prices must be one finite value per firm")
        if np.any(p < self.config.price_floor) or np.any(p > self.config.price_ceiling):
            raise ValueError("price outside the configured market bounds")
        return p

    def clear(self, prices: Sequence[float], period: int = 1) -> dict:
        """Allocate demand, pay profits, and compute welfare for submitted prices.

        Exactly equal homogeneous prices tie and split equally. Buyers purchase at their reservation
        value (weak inequality); above it they choose the outside option. Logit
        consumer surplus is measured relative to the outside utility baseline.
        """
        p = self._prices(prices)
        c = self.config
        demand = self.demand_at(period)
        if c.kind == "bertrand":
            minimum = float(np.min(p))
            if minimum <= c.reservation_value:
                winners = p == minimum
                quantities = winners.astype(float) * demand / int(winners.sum())
                cs = demand * max(0.0, c.reservation_value - minimum)
            else:
                quantities = np.zeros(self.n_agents)
                cs = 0.0
        else:
            # Subtracting the outside utility first makes CS independent of
            # arbitrary common utility translations. logsumexp avoids overflow.
            utility = (c.quality - p - c.outside_utility) / c.differentiation
            log_denominator = float(logsumexp(np.r_[0.0, utility]))
            quantities = demand * np.exp(utility - log_denominator)
            cs = demand * c.differentiation * log_denominator
        profits = (p - c.marginal_cost) * quantities
        sold = float(np.sum(quantities))
        ps = float(np.sum(profits))
        return {
            "period": int(period),
            "prices": p.tolist(),
            "quantities": quantities.tolist(),
            "profits": profits.tolist(),
            "consumer_surplus": float(cs),
            "producer_surplus": ps,
            "total_welfare": float(cs + ps),
            "transaction_price": float(np.dot(p, quantities) / sold)
            if sold > 0
            else None,
            "demand": float(demand),
            "outside_quantity": max(0.0, float(demand - sold)),
        }

    def counterfactual_payoffs(
        self, prices: Sequence[float], firm: int, period: int = 1
    ) -> np.ndarray:
        """Grid profits against realized rivals; this is path-conditioned feedback.

        This calculation holds rival prices fixed. It does not predict how rival
        policies would respond to a changed past decision.
        """
        p = self._prices(prices)
        if not 0 <= firm < self.n_agents:
            raise ValueError("unknown firm index")
        c = self.config
        demand = self.demand_at(period)
        rivals = np.delete(p, firm)
        if c.kind == "bertrand":
            rival_min = float(np.min(rivals))
            tied_rivals = np.sum(rivals == rival_min)
            tied = self.grid == rival_min
            fraction = np.where(
                tied, 1.0 / (tied_rivals + 1), np.where(self.grid < rival_min, 1.0, 0.0)
            )
            fraction = np.where(self.grid <= c.reservation_value, fraction, 0.0)
            return demand * (self.grid - c.marginal_cost) * fraction
        utilities = (c.quality - rivals - c.outside_utility) / c.differentiation
        rival_log_denominator = float(logsumexp(np.r_[0.0, utilities]))
        own_utility = (c.quality - self.grid - c.outside_utility) / c.differentiation
        share = np.exp(own_utility - np.logaddexp(own_utility, rival_log_denominator))
        return demand * (self.grid - c.marginal_cost) * share

    def _symmetric_share(self, price: float) -> float:
        c = self.config
        u = (c.quality - price - c.outside_utility) / c.differentiation
        return math.exp(u - float(logsumexp(np.r_[0.0, np.full(self.n_agents, u)])))

    def benchmarks(self) -> dict:
        """Continuous constrained symmetric references and exact grid Nash tests.

        Benchmark welfare uses pre-shock demand. A pure demand-scale shock does
        not change reference prices; record-level welfare references must scale
        by that record's demand relative to the configured base demand.
        """
        if self._benchmark_cache is not None:
            return deepcopy(self._benchmark_cache)
        c = self.config
        if c.kind == "bertrand":
            competitive = c.price_floor
            monopoly = max(c.price_floor, min(c.reservation_value, c.price_ceiling))
            residual = 0.0
            continuous_kind = (
                "bounded continuous homogeneous Bertrand reference (price floor)"
            )
        else:

            def first_order(price):
                share = self._symmetric_share(price)
                return (
                    1.0 - (price - c.marginal_cost) * (1.0 - share) / c.differentiation
                )

            if first_order(c.price_floor) <= 0:
                competitive = c.price_floor
            elif first_order(c.price_ceiling) >= 0:
                competitive = c.price_ceiling
            else:
                competitive = float(
                    brentq(first_order, c.price_floor, c.price_ceiling, xtol=1e-13)
                )
            result = minimize_scalar(
                lambda price: (
                    -float(
                        self.n_agents
                        * (price - c.marginal_cost)
                        * self._symmetric_share(price)
                    )
                ),
                bounds=(c.price_floor, c.price_ceiling),
                method="bounded",
                options={"xatol": 1e-13},
            )
            candidates = [c.price_floor, c.price_ceiling, float(result.x)]
            monopoly = max(
                candidates,
                key=lambda price: (
                    self.n_agents
                    * (price - c.marginal_cost)
                    * self._symmetric_share(price)
                ),
            )
            # KKT residual respects active bounds, rather than claiming a
            # nonzero unconstrained derivative is a failed boundary solution.
            derivative = first_order(competitive)
            residual = (
                max(0.0, derivative)
                if competitive == c.price_floor
                else max(0.0, -derivative)
                if competitive == c.price_ceiling
                else abs(derivative)
            )
            continuous_kind = "bounded continuous symmetric logit Nash and symmetric joint-profit optimum"
        comp_record = self.clear([competitive] * self.n_agents, period=0)
        mono_record = self.clear([monopoly] * self.n_agents, period=0)
        grid_nash = []
        max_grid_gain = []
        for price in self.grid:
            prices = [float(price)] * self.n_agents
            actual = self.clear(prices, period=0)["profits"][0]
            gain = float(
                np.max(self.counterfactual_payoffs(prices, 0, period=0)) - actual
            )
            max_grid_gain.append(gain)
            if gain <= max(1e-10, self.profit_scale * 1e-10):
                grid_nash.append(float(price))
        notes = [
            "Continuous reference prices and finite-grid pure Nash candidates are distinct objects.",
            "Welfare reference levels use pre-shock demand; pure demand shocks scale all welfare levels proportionally.",
            "Static one-period deviations and path-conditioned regret do not certify dynamic equilibria or legal collusion.",
        ]
        if abs(monopoly - competitive) <= 1e-12:
            notes.append(
                "Price-elevation normalization is undefined because monopoly and competitive references coincide."
            )
        if c.kind == "bertrand":
            notes.append(
                "Homogeneous total welfare is constant whenever trade occurs; higher prices transfer surplus from consumers to firms."
            )
        self._benchmark_cache = {
            "competitive_price": float(competitive),
            "monopoly_price": float(monopoly),
            "grid_nash_prices": grid_nash,
            "grid_nash_test": "all unilateral deviations to every configured grid price",
            "reference_kind": continuous_kind,
            "competitive_solver_residual": float(residual),
            "price_grid": self.grid.tolist(),
            "reward_upper_bound": self.profit_scale,
            **{
                f"competitive_{key}": comp_record[key]
                for key in ("consumer_surplus", "producer_surplus", "total_welfare")
            },
            **{
                f"monopoly_{key}": mono_record[key]
                for key in ("consumer_surplus", "producer_surplus", "total_welfare")
            },
            "notes": notes,
        }
        return deepcopy(self._benchmark_cache)
