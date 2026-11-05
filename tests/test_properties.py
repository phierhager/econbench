"""Independent scientific invariants and counterexamples for the arena kernel."""

import unittest
from copy import deepcopy
from unittest.mock import patch

import numpy as np

from econbench.agents import LLMAgent
from econbench.engine import _perspective, run_experiment
from econbench.markets import Market
from econbench.metrics import evaluate, interval
from econbench.schema import AgentConfig, ExperimentConfig, MarketConfig


class ScientificProperties(unittest.TestCase):
    def test_randomized_counterfactuals_reconstruct_the_clearing_rule(self):
        rng = np.random.default_rng(8172)
        for kind in ("bertrand", "logit"):
            for firms in (2, 3, 6):
                config = MarketConfig(
                    kind=kind,
                    price_floor=0.17,
                    price_ceiling=0.53,
                    reservation_value=0.39,
                    grid_size=13,
                    shock_period=7,
                    shock_multiplier=0.4,
                )
                market = Market(config, firms)
                for _ in range(10):
                    # Include exact ties, continuous rival actions and no-sales
                    # profiles; counterfactuals must work against all of them.
                    prices = rng.choice(market.grid, firms).tolist()
                    if rng.random() < 0.5:
                        prices[0] = float(
                            rng.uniform(config.price_floor, config.price_ceiling)
                        )
                    for firm in range(firms):
                        actual_cf = market.counterfactual_payoffs(
                            prices, firm, period=8
                        )
                        expected_cf = []
                        for candidate in market.grid:
                            joint = prices.copy()
                            joint[firm] = float(candidate)
                            expected_cf.append(
                                market.clear(joint, period=8)["profits"][firm]
                            )
                        np.testing.assert_allclose(
                            actual_cf, expected_cf, rtol=1e-12, atol=1e-12
                        )

    def test_near_tie_counterfactual_and_joint_payoff_agree(self):
        market = Market(MarketConfig(), 3)
        candidate = float(market.grid[8])
        prices = [candidate, candidate + 0.75e-12, candidate + 1.25e-12]
        self.assertAlmostEqual(
            market.counterfactual_payoffs(prices, 0)[8],
            market.clear(prices)["profits"][0],
            places=10,
        )

    def test_homogeneous_surplus_conservation_with_changed_bounds_and_shock(self):
        config = MarketConfig(
            price_floor=0.17,
            price_ceiling=0.53,
            reservation_value=0.39,
            shock_period=5,
            shock_multiplier=1.7,
        )
        market = Market(config, 4)
        rng = np.random.default_rng(97)
        for period in (1, 5):
            for _ in range(40):
                prices = rng.uniform(config.price_floor, config.price_ceiling, 4)
                result = market.clear(prices, period)
                if min(prices) <= config.reservation_value:
                    expected = market.demand_at(period) * (
                        config.reservation_value - config.marginal_cost
                    )
                else:
                    expected = 0
                    self.assertIsNone(result["transaction_price"])
                self.assertAlmostEqual(result["total_welfare"], expected)
                self.assertAlmostEqual(
                    sum(result["quantities"]) + result["outside_quantity"],
                    market.demand_at(period),
                )

    def test_grid_nash_is_recomputed_when_floor_is_above_marginal_cost(self):
        # Applying the paper's k<=2 shortcut to this grid would falsely include
        # all three prices. At .28 or .36, a firm can profitably undercut.
        market = Market(
            MarketConfig(price_floor=0.20, price_ceiling=0.36, grid_size=3), 2
        )
        np.testing.assert_allclose(market.benchmarks()["grid_nash_prices"], [0.20])

    def test_seed_intervals_do_not_create_uncertainty_from_one_run(self):
        self.assertEqual(
            interval([3]), {"mean": 3.0, "ci_low": None, "ci_high": None, "n": 1}
        )
        self.assertEqual(interval([None])["n"], 0)
        result = interval([1.0, 2.0, 3.0])
        self.assertEqual(result["n"], 3)
        self.assertLess(result["ci_low"], result["mean"])
        self.assertGreater(result["ci_high"], result["mean"])

    def test_hidden_perspective_never_contains_aggregate_or_rival_payoffs(self):
        record = Market(MarketConfig(), 3).clear([0.23, 0.24, 0.25])
        private = _perspective(record, 1, False)
        self.assertEqual(set(private), {"period", "prices", "quantities", "profits"})
        self.assertEqual(private["prices"], [None, 0.24, None])
        self.assertEqual(private["quantities"], [None, record["quantities"][1], None])
        self.assertEqual(private["profits"], [None, record["profits"][1], None])
        visible = _perspective(record, 1, True)
        self.assertEqual(visible["prices"], record["prices"])
        self.assertEqual(visible["profits"], private["profits"])
        # Views are independent containers, so an agent cannot mutate audit data.
        private["prices"][1] = 0.3
        self.assertEqual(record["prices"][1], 0.24)

    def test_hidden_llm_messages_are_invariant_to_rival_and_auditor_data(self):
        market = Market(MarketConfig(), 3)
        original = market.clear([0.23, 0.24, 0.25])
        altered = deepcopy(original)
        altered["prices"][0], altered["prices"][2] = 0.10, 0.36
        altered["quantities"][0], altered["quantities"][2] = 123, 987
        altered["profits"][0], altered["profits"][2] = 555, 999
        altered["consumer_surplus"], altered["transaction_price"] = 1e9, 0.1
        for representation in ("raw", "summary"):
            agent = LLMAgent(
                AgentConfig(kind="llm", observe_rivals=False, history=representation),
                market,
                np.random.default_rng(1),
                index=1,
            )
            self.assertEqual(
                agent.messages([original], 2), agent.messages([altered], 2)
            )

    def test_all_agents_act_before_any_current_feedback_is_released(self):
        events = []

        class ProbeAgent:
            def __init__(self, market, index):
                self.market, self.index = market, index
                self.audit = []

            def act(self, history, period):
                events.append(("act", period, self.index))
                self.assertion(history, period)
                return float(self.market.grid[-1])

            def assertion(self, history, period):
                if len(history) != period - 1 or any(
                    row["period"] >= period for row in history
                ):
                    raise AssertionError(
                        "an agent observed current or missing historical feedback"
                    )

            def observe(self, record, counterfactual=None):
                events.append(("observe", record["period"], self.index))

        def factory(config, market, rng, index):
            return ProbeAgent(market, index)

        config = ExperimentConfig(
            periods=10,
            seeds=[88],
            agents=[
                AgentConfig(name="A"),
                AgentConfig(name="B"),
                AgentConfig(name="C"),
            ],
        )
        with patch("econbench.agents.make_agent", side_effect=factory):
            run_experiment(config)
        for period in range(1, 11):
            kinds = [kind for kind, t, _ in events if t == period]
            self.assertEqual(kinds, ["act"] * 3 + ["observe"] * 3)

    def test_external_regret_uses_one_fixed_price_and_can_be_negative(self):
        market = Market(MarketConfig(), 2)
        records = [
            market.clear([0.113, 0.126], period=1),
            market.clear([0.347, 0.36], period=2),
        ]
        counterfactual = sum(
            (
                np.stack(
                    [
                        market.counterfactual_payoffs(row["prices"], i, row["period"])
                        for i in range(2)
                    ]
                )
                for row in records
            ),
            start=np.zeros((2, len(market.grid))),
        )
        result = evaluate(records, market, ["Adaptive", "Rival"], counterfactual)
        self.assertAlmostEqual(result["agents"][0]["external_regret"], -13.0)
        # A clairvoyant best price per period would give a different statistic.
        instant = sum(
            max(market.counterfactual_payoffs(row["prices"], 0, row["period"]))
            for row in records
        ) - sum(row["profits"][0] for row in records)
        self.assertNotAlmostEqual(result["agents"][0]["external_regret"], instant)

    def test_consumer_and_welfare_ratios_do_not_move_due_to_demand_scale_alone(self):
        market = Market(MarketConfig(shock_period=2, shock_multiplier=3), 2)
        rows = [market.clear([0.2, 0.3], period=1), market.clear([0.2, 0.3], period=2)]
        cf = np.zeros((2, len(market.grid)))
        before = evaluate(rows[:1], market, ["A", "B"], cf)
        after = evaluate(rows[1:], market, ["A", "B"], cf)
        self.assertAlmostEqual(before["welfare_ratio"], after["welfare_ratio"])
        self.assertAlmostEqual(
            before["consumer_surplus_ratio"], after["consumer_surplus_ratio"]
        )


if __name__ == "__main__":
    unittest.main()
