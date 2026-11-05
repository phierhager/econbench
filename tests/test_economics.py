"""Window semantics, causal information boundaries, and seed uncertainty."""

import unittest
import numpy as np
from econbench.markets import Market
from econbench.schema import MarketConfig, ExperimentConfig, AgentConfig
from econbench.metrics import evaluate, interval, aggregate_metrics
from econbench.engine import _perspective, run_experiment, ExperimentCancelled


class OutcomeTests(unittest.TestCase):
    def setUp(self):
        self.market = Market(MarketConfig(), 2)

    def metrics(self, prices):
        records = [self.market.clear(p, period=t + 1) for t, p in enumerate(prices)]
        cf = np.array(
            [
                sum(
                    (
                        self.market.counterfactual_payoffs(p, i, period=t + 1)
                        for t, p in enumerate(prices)
                    ),
                    start=np.zeros(len(self.market.grid)),
                )
                for i in range(2)
            ]
        )
        return evaluate(records, self.market, ["A", "B"], cf)

    def test_posted_and_transacted_price_are_distinct(self):
        result = self.metrics([[0.1, 0.36], [0.1, 0.36]])
        self.assertAlmostEqual(result["posted_price"], 0.23)
        self.assertAlmostEqual(result["transaction_price"], 0.1)
        self.assertAlmostEqual(result["price_elevation"], 0.5)
        self.assertEqual(result["transaction_price_elevation"], 0)
        self.assertAlmostEqual(result["welfare_ratio"], 1)
        self.assertAlmostEqual(result["consumer_surplus_ratio"], 1)

    def test_monopoly_transfers_homogeneous_surplus(self):
        result = self.metrics([[0.36, 0.36], [0.36, 0.36]])
        self.assertEqual(result["consumer_surplus"], 0)
        self.assertAlmostEqual(result["welfare_ratio"], 1)
        self.assertAlmostEqual(result["price_elevation"], 1)
        self.assertAlmostEqual(result["hhi"], 5000)

    def test_regret_comparator_is_fixed_not_instantaneous(self):
        # An adaptive policy can earn more than every fixed comparator; signed
        # external regret preserves this information rather than clipping it.
        result = self.metrics([[0.23, 0.243], [0.113, 0.126]])
        self.assertLess(result["agents"][0]["external_regret"], 0)
        self.assertEqual(result["agents"][0]["undercut_rate"], 1)

    def test_zero_profit_and_no_trade_ratios_undefined(self):
        zero = self.metrics([[0.1, 0.1]])
        self.assertIsNone(zero["agents"][0]["profit_share"])
        market = Market(MarketConfig(price_floor=0.4, price_ceiling=0.6), 2)
        records = [market.clear([0.5, 0.5])]
        metrics = evaluate(records, market, ["A", "B"], np.zeros((2, 21)))
        self.assertIsNone(metrics["transaction_price"])
        self.assertIsNone(metrics["hhi"])
        self.assertIsNone(metrics["price_elevation"])

    def test_uncertainty_uses_seeds(self):
        single = interval([1])
        self.assertEqual(single["n"], 1)
        self.assertIsNone(single["ci_low"])
        repeated = interval([0, 1, 2])
        self.assertEqual(repeated["mean"], 1)
        self.assertLess(repeated["ci_low"], 0)
        self.assertGreater(repeated["ci_high"], 2)
        self.assertEqual(interval([None, None])["n"], 0)

    def test_information_view_has_no_auditor_payoffs(self):
        raw = self.market.clear([0.2, 0.3])
        hidden = _perspective(raw, 1, False)
        self.assertEqual(hidden["prices"], [None, 0.3])
        self.assertEqual(hidden["profits"], [None, raw["profits"][1]])
        self.assertNotIn("consumer_surplus", hidden)
        self.assertNotIn("demand", hidden)
        visible = _perspective(raw, 0, True)
        self.assertEqual(visible["prices"], raw["prices"])
        self.assertIsNone(visible["quantities"][1])


class RunnerTests(unittest.TestCase):
    def test_implementation_provenance_is_stable_and_git_independent(self):
        from unittest.mock import patch
        from econbench.engine import implementation_digest

        fingerprint = implementation_digest()
        self.assertRegex(fingerprint, r"^[0-9a-f]{64}$")
        self.assertEqual(fingerprint, implementation_digest())
        with patch("econbench.engine._commit", return_value=None):
            result = run_experiment(ExperimentConfig(periods=10, seeds=[1]))
        self.assertIsNone(result["provenance"]["source_commit"])
        self.assertEqual(result["provenance"]["implementation_sha256"], fingerprint)

    def test_future_demand_shocks_do_not_change_pre_shock_learning(self):
        for market_kind in ("bertrand", "logit"):
            base_market = MarketConfig(grid_size=5)
            if market_kind == "logit":
                base_market = MarketConfig(
                    kind="logit",
                    marginal_cost=1,
                    price_floor=1,
                    price_ceiling=3,
                    demand=100,
                    grid_size=5,
                )
            for learner_kind in ("exp3", "ucb", "regret_matching", "q_learning"):
                with self.subTest(market=market_kind, learner=learner_kind):
                    config = ExperimentConfig(
                        periods=100,
                        seeds=[92],
                        market=base_market,
                        agents=[
                            AgentConfig(name="Learner", kind=learner_kind),
                            AgentConfig(name="Rival", kind="random"),
                        ],
                    )
                    reference = run_experiment(config)["runs"][0]["records"]
                    bound = Market(base_market, 2).profit_scale
                    for period, multiplier in ((80, 0.25), (90, 5)):
                        treatment = config.model_copy(deep=True)
                        treatment.market.shock_period = period
                        treatment.market.shock_multiplier = multiplier
                        self.assertEqual(
                            Market(treatment.market, 2).profit_scale, bound
                        )
                        records = run_experiment(treatment)["runs"][0]["records"]
                        self.assertEqual(records[: period - 1], reference[: period - 1])
                        # Prices at the intervention itself use only earlier
                        # feedback; changed demand is not observed in advance.
                        self.assertEqual(
                            records[period - 1]["prices"],
                            reference[period - 1]["prices"],
                        )

    def test_seed_reproducibility_and_isolation(self):
        cfg = ExperimentConfig(
            periods=20,
            seeds=[42, 43],
            agents=[
                AgentConfig(name="A", kind="random"),
                AgentConfig(name="B", kind="random"),
            ],
        )
        a = run_experiment(cfg)
        b = run_experiment(cfg)
        self.assertEqual(a["runs"], b["runs"])
        cfg.seeds = [43]
        c = run_experiment(cfg)
        self.assertEqual(a["runs"][1], c["runs"][0])
        self.assertEqual(a["aggregate"]["final"]["posted_price"]["n"], 2)
        self.assertIsNone(c["aggregate"]["final"]["posted_price"]["ci_low"])

    def test_window_and_progress_count(self):
        calls = []
        cfg = ExperimentConfig(
            periods=10,
            seeds=[1],
            evaluation_fraction=0.3,
            agents=[
                AgentConfig(name="A", kind="fixed", fixed_price=0.1),
                AgentConfig(name="B", kind="fixed", fixed_price=0.36),
            ],
        )
        result = run_experiment(cfg, progress=calls.append)
        final = result["runs"][0]["metrics"]["final"]
        self.assertEqual(
            (final["start_period"], final["end_period"], final["periods"]), (8, 10, 3)
        )
        self.assertEqual(
            calls[-1], {"completed": 10, "total": 10, "seed": 1, "period": 10}
        )
        self.assertAlmostEqual(final["agents"][0]["cumulative_profit"], 0)

    def test_cancellation_does_not_return_completed_result(self):
        with self.assertRaises(ExperimentCancelled):
            run_experiment(
                ExperimentConfig(periods=10, seeds=[1]), cancelled=lambda: True
            )


if __name__ == "__main__":
    unittest.main()
