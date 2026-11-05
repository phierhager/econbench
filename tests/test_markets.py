import unittest
import numpy as np
from econbench.markets import Market
from econbench.schema import MarketConfig


class MarketTests(unittest.TestCase):
    def test_homogeneous_ties_conserve_welfare(self):
        m = Market(MarketConfig(), 2)
        record = m.clear([0.23, 0.23])
        np.testing.assert_allclose(record["quantities"], [500, 500])
        self.assertAlmostEqual(record["consumer_surplus"], 130)
        self.assertAlmostEqual(record["producer_surplus"], 130)
        self.assertAlmostEqual(record["total_welfare"], 260)
        winner = m.clear([0.22, 0.23])
        self.assertEqual(winner["quantities"], [1000.0, 0.0])
        self.assertAlmostEqual(winner["total_welfare"], 260)

    def test_reservation_and_no_trade(self):
        m = Market(MarketConfig(price_ceiling=0.5), 2)
        self.assertEqual(m.clear([0.36, 0.36])["outside_quantity"], 0)
        record = m.clear([0.4, 0.5])
        self.assertEqual(record["outside_quantity"], 1000)
        self.assertEqual(record["total_welfare"], 0)
        self.assertIsNone(record["transaction_price"])

    def test_grid_nash_depends_on_firm_count(self):
        two = Market(MarketConfig(), 2).benchmarks()["grid_nash_prices"]
        three = Market(MarketConfig(), 3).benchmarks()["grid_nash_prices"]
        np.testing.assert_allclose(two, [0.1, 0.113, 0.126])
        np.testing.assert_allclose(three, [0.1, 0.113])

    def test_logit_reference_and_welfare(self):
        m = Market(
            MarketConfig(
                kind="logit",
                marginal_cost=1,
                price_floor=1,
                price_ceiling=3,
                demand=100,
            ),
            2,
        )
        b = m.benchmarks()
        self.assertAlmostEqual(b["competitive_price"], 1.4729, places=3)
        self.assertAlmostEqual(b["monopoly_price"], 1.9249, places=3)
        self.assertLess(b["competitive_solver_residual"], 1e-9)
        r = m.clear([1.5, 1.8])
        self.assertAlmostEqual(sum(r["quantities"]) + r["outside_quantity"], 100)
        self.assertAlmostEqual(
            r["total_welfare"], r["consumer_surplus"] + sum(r["profits"])
        )
        self.assertGreater(
            b["competitive_consumer_surplus"], b["monopoly_consumer_surplus"]
        )

    def test_counterfactual_matches_market_for_both_demand_models(self):
        for kind in ("bertrand", "logit"):
            m = Market(MarketConfig(kind=kind, shock_period=5, shock_multiplier=2), 3)
            prices = [0.2, 0.23, 0.23]
            for firm in range(3):
                cf = m.counterfactual_payoffs(prices, firm, period=5)
                for k, p in enumerate(m.grid):
                    changed = prices.copy()
                    changed[firm] = float(p)
                    self.assertAlmostEqual(
                        cf[k], m.clear(changed, period=5)["profits"][firm]
                    )

    def test_shock_is_inclusive_and_only_scales_demand(self):
        m = Market(MarketConfig(shock_period=5, shock_multiplier=0.5), 2)
        before = m.clear([0.2, 0.3], 4)
        after = m.clear([0.2, 0.3], 5)
        self.assertEqual(before["transaction_price"], after["transaction_price"])
        self.assertEqual(after["profits"][0], before["profits"][0] / 2)

    def test_logit_is_stable_at_extreme_utilities(self):
        m = Market(MarketConfig(kind="logit", quality=1000, differentiation=0.01), 2)
        r = m.clear([0.2, 0.2])
        self.assertTrue(np.isfinite(r["consumer_surplus"]))
        np.testing.assert_allclose(r["quantities"], [500, 500], atol=1e-7)
        self.assertTrue(np.isfinite(m.counterfactual_payoffs([0.2, 0.2], 0)).all())

    def test_reference_welfare_uses_base_demand_even_with_immediate_shock(self):
        base = Market(MarketConfig(), 2).benchmarks()
        shocked = Market(
            MarketConfig(shock_period=1, shock_multiplier=2), 2
        ).benchmarks()
        for key in (
            "competitive_consumer_surplus",
            "monopoly_producer_surplus",
            "competitive_total_welfare",
        ):
            self.assertEqual(base[key], shocked[key])

    def test_near_prices_are_not_ties_and_counterfactuals_agree(self):
        m = Market(MarketConfig(), 3)
        x = float(m.grid[8])
        prices = [x, x + 0.75e-12, x + 1.25e-12]
        self.assertEqual(m.clear(prices)["quantities"], [1000.0, 0.0, 0.0])
        self.assertAlmostEqual(
            m.clear(prices)["profits"][0], m.counterfactual_payoffs(prices, 0)[8]
        )

    def test_benchmark_cache_cannot_be_mutated_by_caller(self):
        m = Market(MarketConfig(), 2)
        first = m.benchmarks()
        first["grid_nash_prices"].append(999)
        self.assertNotIn(999, m.benchmarks()["grid_nash_prices"])

    def test_invalid_submissions_rejected(self):
        m = Market(MarketConfig(), 2)
        for p in ([0.1], [0.1, float("nan")], [0.01, 0.2], [0.2, 0.5]):
            with self.assertRaises(ValueError):
                m.clear(p)


if __name__ == "__main__":
    unittest.main()
