"""Semantic algorithm and deployment tests; provider calls are always mocked."""

import json
import math
import os
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import numpy as np

from econbench.agents import (
    AgentError,
    Exp3Agent,
    LLMAgent,
    QLearningAgent,
    RegretMatchingAgent,
    UCBAgent,
    make_agent,
    provider_readiness,
)
from econbench.schema import AgentConfig, MarketConfig


class FakeMarket:
    config = MarketConfig(grid_size=3)
    grid = np.array([0.1, 0.23, 0.36])
    profit_scale = 260.0
    n_agents = 2


def record(prices=(0.23, 0.36), profit=130, period=1, demand=1000):
    return {
        "period": period,
        "prices": list(prices),
        "quantities": [500, 911123],
        "profits": [profit, 811123],
        "demand": demand,
    }


def agent(kind="llm", **kwargs):
    return make_agent(
        AgentConfig(kind=kind, **kwargs),
        FakeMarket(),
        np.random.default_rng(123),
        index=0,
    )


class BaselineTests(unittest.TestCase):
    def test_exp3_importance_weighted_update(self):
        learner = agent("exp3", learning_rate=0.3, exploration=0.2)
        learner.act([], 1)
        selected = learner.last_action
        prob = learner.last_prob
        learner.observe(record(profit=130))
        expected = np.zeros(3)
        expected[selected] = (0.3 / 3) * (0.5 / prob)
        expected -= expected.max()
        np.testing.assert_allclose(learner.log_weights, expected)

    def test_exp3_reward_normalization_uses_fixed_market_upper_bound(self):
        learner = agent("exp3")
        self.assertEqual(learner.reward(record(profit=130, demand=2000)), 0.5)
        self.assertEqual(learner.reward(record(profit=130, demand=1000)), 0.5)
        with self.assertRaises(AgentError):
            learner.reward(record(profit=261))

    def test_ucb_initializes_all_arms_once(self):
        learner = agent("ucb")
        choices = []
        for t in range(1, 4):
            choices.append(learner.act([], t))
            learner.observe(record(profit=0))
        self.assertEqual(set(choices), set(FakeMarket.grid))
        np.testing.assert_array_equal(learner.counts, [1, 1, 1])

    def test_ucb_selects_highest_mean_with_equal_counts(self):
        learner = agent("ucb")
        learner.counts[:] = 10
        learner.means[:] = [0, 0.7, 0.2]
        self.assertEqual(learner.act([], 31), 0.23)

    def test_regret_matching_uses_full_vector(self):
        learner = agent("regret_matching")
        learner.act([], 1)
        learner.observe(record(profit=0), [0, 260, 0])
        np.testing.assert_allclose(learner.regrets, [0, 1, 0])
        self.assertEqual(learner.act([], 2), 0.23)
        with self.assertRaises(AgentError):
            learner.observe(record())
        with self.assertRaises(AgentError):
            agent("regret_matching", observe_rivals=False)

    def test_q_learning_own_previous_price_state(self):
        learner = agent("q_learning", learning_rate=0.5, discount=0.9)
        learner.act([], 1)
        action, state = learner.last_action, learner.previous_state
        learner.observe(record(profit=130))
        self.assertEqual(learner.q[state, action], 0.25)
        self.assertEqual(learner.state, action)

    def test_undercut_is_strict_and_bounded(self):
        learner = agent("undercut")
        self.assertEqual(learner.act([], 1), 0.36)
        self.assertEqual(learner.act([record(prices=(0.36, 0.36))], 2), 0.23)
        self.assertEqual(learner.act([record(prices=(0.36, 0.1))], 2), 0.1)
        with self.assertRaises(AgentError):
            agent("undercut", observe_rivals=False).act([], 1)

    def test_baseline_independent_reproducibility(self):
        for kind in ("exp3", "ucb", "regret_matching", "q_learning", "random"):
            first, second = agent(kind), agent(kind)
            for t in range(1, 10):
                self.assertEqual(first.act([], t), second.act([], t))
                first.observe(
                    record(), [0, 130, 260] if kind == "regret_matching" else None
                )
                second.observe(
                    record(), [0, 130, 260] if kind == "regret_matching" else None
                )


class DeploymentTests(unittest.TestCase):
    def test_hidden_rivals_not_in_raw_or_summary(self):
        for history in ("raw", "summary"):
            learner = agent(history=history, observe_rivals=False)
            messages = learner.messages([record(prices=(0.23, 711123))], 2)
            encoded = json.dumps(messages)
            for other_firm_value in ("711123", "811123", "911123", "mean_rival_price"):
                self.assertNotIn(other_firm_value, encoded)
            payload = json.loads(messages[1]["content"])
            self.assertTrue(
                all("rival_prices" not in row for row in payload["history"])
            )
            self.assertNotIn("shock_period", payload["market"])
            self.assertNotIn("shock_multiplier", payload["market"])

    def test_visible_rivals_only_prices_not_profits_quantities(self):
        learner = agent(observe_rivals=True)
        encoded = json.dumps(learner.messages([record(prices=(0.23, 711123))], 2))
        self.assertIn("711123", encoded)
        self.assertNotIn("811123", encoded)
        self.assertNotIn("911123", encoded)

    def test_current_or_future_history_rejected(self):
        with self.assertRaises(AgentError):
            agent().messages([record(period=2)], 2)
        with self.assertRaises(AgentError):
            agent().messages([record(period=3)], 2)

    def test_point_cadence_holds_and_audits(self):
        learner = agent(interval=3)
        responses = [
            ({"price": 0.25, "memory": "first"}, {"input_tokens": 10}),
            ({"price": 0.2, "memory": "second"}, None),
        ]
        with patch.object(learner, "_request", side_effect=responses) as request:
            prices = [learner.act([], t) for t in range(1, 5)]
        self.assertEqual(prices, [0.25, 0.25, 0.25, 0.2])
        self.assertEqual(request.call_count, 2)
        self.assertEqual(len(learner.audit), 2)
        self.assertEqual(learner.audit[0]["status"], "completed")
        self.assertEqual(learner.audit[0]["output"], {"price": 0.25, "memory": "first"})
        self.assertEqual(learner.audit[0]["usage"], {"input_tokens": 10})
        self.assertGreaterEqual(learner.audit[0]["latency_seconds"], 0)
        self.assertIn("first", learner.audit[1]["messages"][1]["content"])

    def test_distribution_cadence_resamples_between_calls(self):
        learner = agent(output="distribution", interval=50)
        with patch.object(
            learner,
            "_request",
            return_value=({"probabilities": [0.5, 0, 0.5], "memory": ""}, None),
        ) as request:
            prices = [learner.act([], t) for t in range(1, 31)]
        self.assertEqual(request.call_count, 1)
        self.assertEqual(set(prices), {0.1, 0.36})

    def test_persistent_memory_can_be_disabled(self):
        learner = agent(persistent_memory=False)
        learner.validate_policy({"price": 0.2, "memory": "SECRET_PRIOR_NOTE"})
        self.assertEqual(learner.memory, "")
        self.assertNotIn("SECRET_PRIOR_NOTE", json.dumps(learner.messages([], 2)))
        self.assertNotIn(
            "previous_memory", json.loads(learner.messages([], 2)[1]["content"])
        )

    def test_point_validation_rejects_nonfinite_boolean_and_out_of_bounds(self):
        for value in (math.nan, math.inf, -math.inf, True, 0.09, 0.37, "0.2"):
            with self.subTest(value=value), self.assertRaises(AgentError):
                agent().validate_policy({"price": value, "memory": ""})
        learner = agent()
        learner.validate_policy({"price": 0.1, "memory": ""})
        learner.validate_policy({"price": 0.36, "memory": ""})

    def test_distribution_rejects_invalid_vectors(self):
        for value in (
            [1, 0],
            [0, 0, 0],
            [0.5, 0.5, 0.5],
            [-0.1, 0.5, 0.6],
            [math.nan, 0, 1],
            [True, 0, 0],
            ["1", 0, 0],
            None,
        ):
            with self.subTest(value=value), self.assertRaises(AgentError):
                agent(output="distribution").validate_policy(
                    {"probabilities": value, "memory": ""}
                )
        learner = agent(output="distribution")
        learner.validate_policy(
            {"probabilities": [0.3333333, 0.3333333, 0.3333333], "memory": ""}
        )
        self.assertAlmostEqual(learner.policy.sum(), 1)

    def test_schema_requires_exact_fields(self):
        for result in (
            {"price": 0.2},
            {"price": 0.2, "memory": "", "extra": 1},
            {"price": 0.2, "memory": []},
            "text",
        ):
            with self.assertRaises(AgentError):
                agent().validate_policy(result)

    def test_provider_failure_no_fallback_or_exception_secret(self):
        learner = agent()
        with patch.object(
            learner, "_request", side_effect=RuntimeError("secret-key-123")
        ):
            with self.assertRaises(AgentError) as caught:
                learner.act([], 1)
        self.assertNotIn("secret-key-123", str(caught.exception))
        self.assertNotIn("secret-key-123", json.dumps(learner.audit))
        self.assertEqual(learner.audit[0]["status"], "failed")
        self.assertIsNone(learner.point)

    def test_invalid_policy_failure_no_fallback(self):
        learner = agent(output="distribution")
        with patch.object(
            learner,
            "_request",
            return_value=({"probabilities": [1, 1, 1], "memory": ""}, None),
        ):
            with self.assertRaises(AgentError):
                learner.act([], 1)
        self.assertIsNone(learner.policy)
        self.assertEqual(learner.audit[0]["status"], "failed")

    def test_openai_responses_uses_strict_schema(self):
        learner = agent(provider="openai")
        response = SimpleNamespace(
            status="completed",
            model="resolved-model-snapshot",
            output_text='{"price":0.2,"memory":"note"}',
            usage={"input_tokens": 5},
        )
        create = MagicMock(return_value=response)
        learner._client = SimpleNamespace(responses=SimpleNamespace(create=create))
        with patch(
            "econbench.agents.provider_readiness",
            return_value={"openai": {"ready": True}},
        ):
            result, usage = learner._request(
                learner.messages([], 1), learner.response_schema()
            )
        self.assertEqual(result["price"], 0.2)
        self.assertEqual(learner.returned_model, "resolved-model-snapshot")
        self.assertEqual(usage, {"input_tokens": 5})
        self.assertTrue(create.call_args.kwargs["text"]["format"]["strict"])
        self.assertEqual(create.call_args.kwargs["model"], learner.config.model)

    def test_compatible_response_refusal_does_not_become_policy(self):
        learner = agent(provider="openai_compatible")
        choice = SimpleNamespace(
            finish_reason="content_filter",
            message=SimpleNamespace(content='{"price":0.2,"memory":""}'),
        )
        create = MagicMock(return_value=SimpleNamespace(choices=[choice]))
        learner._client = SimpleNamespace(
            chat=SimpleNamespace(completions=SimpleNamespace(create=create))
        )
        with patch(
            "econbench.agents.provider_readiness",
            return_value={"openai_compatible": {"ready": True}},
        ):
            with self.assertRaises(AgentError):
                learner._request(learner.messages([], 1), learner.response_schema())

    def test_anthropic_native_json_supports_thinking_models(self):
        learner = agent(provider="anthropic")
        block = SimpleNamespace(type="text", text='{"price":0.2,"memory":""}')
        create = MagicMock(
            return_value=SimpleNamespace(
                content=[SimpleNamespace(type="thinking"), block],
                stop_reason="end_turn",
                usage={"input_tokens": 3},
            )
        )
        learner._client = SimpleNamespace(messages=SimpleNamespace(create=create))
        with patch(
            "econbench.agents.provider_readiness",
            return_value={"anthropic": {"ready": True}},
        ):
            result, usage = learner._request(
                learner.messages([], 1), learner.response_schema()
            )
            self.assertEqual(result["price"], 0.2)
            wire = create.call_args.kwargs["output_config"]["format"]
            self.assertEqual(wire["type"], "json_schema")
            self.assertNotIn("minimum", wire["schema"]["properties"]["price"])
            self.assertIn(
                "minimum", wire["schema"]["properties"]["price"]["description"]
            )
            self.assertNotIn("tool_choice", create.call_args.kwargs)
            create.return_value = SimpleNamespace(
                content=[block], stop_reason="max_tokens"
            )
            with self.assertRaises(AgentError):
                learner._request(learner.messages([], 1), learner.response_schema())

    def test_provider_status_does_not_echo_environment_values(self):
        with patch.dict(
            os.environ,
            {
                "OPENAI_API_KEY": "secret-key-123",
                "OPENAI_COMPATIBLE_BASE_URL": "https://user:secret@host",
                "OLLAMA_BASE_URL": "file:///etc/passwd",
            },
            clear=True,
        ):
            status = provider_readiness()
        self.assertNotIn("secret-key-123", json.dumps(status))
        self.assertFalse(status["openai_compatible"]["ready"])
        self.assertFalse(status["ollama"]["ready"])


if __name__ == "__main__":
    unittest.main()
