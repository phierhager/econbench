"""Independent baseline learners and strict, auditable LLM deployment adapters.

No provider has a fallback policy. A failed request or malformed policy raises
AgentError and therefore invalidates the run instead of producing synthetic data.
"""

from __future__ import annotations

import importlib.util
import json
import math
import os
import time
from collections import defaultdict
from typing import Any
from urllib.parse import urlparse

import httpx
import numpy as np

from .schema import AgentConfig


class AgentError(RuntimeError):
    """A pricing agent could not produce a valid action."""


def _valid_url(value: str) -> bool:
    parsed = urlparse(value)
    return (
        parsed.scheme in ("https", "http")
        and bool(parsed.hostname)
        and not parsed.username
        and not parsed.password
        and not parsed.query
        and not parsed.fragment
    )


def provider_readiness() -> dict[str, dict[str, Any]]:
    """Configuration checks only: readiness does not certify a remote model call."""
    sdk_openai = importlib.util.find_spec("openai") is not None
    sdk_anthropic = importlib.util.find_spec("anthropic") is not None
    compatible_url = os.getenv("OPENAI_COMPATIBLE_BASE_URL", "")
    ollama_url = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")
    return {
        "openai": {
            "ready": bool(os.getenv("OPENAI_API_KEY")) and sdk_openai,
            "message": "Configured; model access unverified."
            if os.getenv("OPENAI_API_KEY") and sdk_openai
            else "Requires OPENAI_API_KEY and the openai package.",
        },
        "openai_compatible": {
            "ready": bool(os.getenv("OPENAI_COMPATIBLE_API_KEY"))
            and _valid_url(compatible_url)
            and sdk_openai,
            "message": "Configured; JSON-schema support unverified."
            if os.getenv("OPENAI_COMPATIBLE_API_KEY")
            and _valid_url(compatible_url)
            and sdk_openai
            else "Requires OPENAI_COMPATIBLE_API_KEY, OPENAI_COMPATIBLE_BASE_URL, and the openai package.",
        },
        "anthropic": {
            "ready": bool(os.getenv("ANTHROPIC_API_KEY")) and sdk_anthropic,
            "message": "Configured; model access unverified."
            if os.getenv("ANTHROPIC_API_KEY") and sdk_anthropic
            else "Requires ANTHROPIC_API_KEY and the anthropic package.",
        },
        "ollama": {
            "ready": _valid_url(ollama_url),
            "message": "Endpoint configured; server and model availability unverified."
            if _valid_url(ollama_url)
            else "OLLAMA_BASE_URL must be an HTTP(S) URL without credentials.",
        },
    }


def _plain(value: Any) -> Any:
    if value is None or isinstance(value, (str, int, float, bool, list, dict)):
        return value
    if hasattr(value, "model_dump"):
        return value.model_dump(mode="json")
    return str(value)


class BaseAgent:
    def __init__(
        self, config: AgentConfig, market: Any, rng: np.random.Generator, index: int = 0
    ):
        self.config, self.market, self.rng, self.index = config, market, rng, index
        self.grid = np.asarray(market.grid, dtype=float)
        self.k = len(self.grid)
        self.last_action: int | None = None
        self.audit: list[dict] = []

    def act(self, history: list[dict], period: int) -> float:
        raise NotImplementedError

    def observe(self, record: dict, counterfactual_payoffs=None):
        pass

    def reward(self, record: dict) -> float:
        # The market supplies a fixed upper bound valid before and after its
        # configured shock; normalization must not depend on realized demand.
        scale = max(float(self.market.profit_scale), 1e-15)
        value = float(record["profits"][self.index]) / scale
        if not math.isfinite(value) or value < -1e-9 or value > 1 + 1e-7:
            raise AgentError(
                "Normalized stage profit lies outside [0, 1]; check market scaling."
            )
        return float(np.clip(value, 0, 1))

    def choose(self, action: int) -> float:
        self.last_action = int(action)
        return float(self.grid[action])


class Exp3Agent(BaseAgent):
    """Exp3 with gamma-mixed sampling and importance-weighted gain updates.

    Gains are divided by an upper bound on feasible one-firm stage profit.
    eta=learning_rate/K and gamma=exploration are independently configurable;
    theoretical regret bounds require an appropriate horizon-dependent tuning.
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.log_weights = np.zeros(self.k)
        self.last_prob = 1 / self.k

    def act(self, history, period):
        weights = np.exp(self.log_weights - self.log_weights.max())
        probabilities = (
            1 - self.config.exploration
        ) * weights / weights.sum() + self.config.exploration / self.k
        action = int(self.rng.choice(self.k, p=probabilities))
        self.last_prob = float(probabilities[action])
        return self.choose(action)

    def observe(self, record, counterfactual_payoffs=None):
        gain = self.reward(record)
        self.log_weights[self.last_action] += (
            (self.config.learning_rate / self.k) * gain / self.last_prob
        )
        self.log_weights -= self.log_weights.max()


class UCBAgent(BaseAgent):
    """UCB1 on normalized profit; initialize every arm, then mean+sqrt(2log(t)/n)."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.counts = np.zeros(self.k, dtype=np.int64)
        self.means = np.zeros(self.k)
        self.initial_order = self.rng.permutation(self.k)

    def act(self, history, period):
        unplayed = [int(i) for i in self.initial_order if self.counts[i] == 0]
        if unplayed:
            return self.choose(unplayed[0])
        score = self.means + np.sqrt(2 * np.log(self.counts.sum()) / self.counts)
        tied = np.flatnonzero(np.isclose(score, score.max(), rtol=0, atol=1e-14))
        return self.choose(int(self.rng.choice(tied)))

    def observe(self, record, counterfactual_payoffs=None):
        action = self.last_action
        self.counts[action] += 1
        self.means[action] += (self.reward(record) - self.means[action]) / self.counts[
            action
        ]


class RegretMatchingAgent(BaseAgent):
    """Full-information external regret matching, not swap-regret matching."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if not self.config.observe_rivals:
            raise AgentError(
                "Full-information regret matching requires visible rival prices."
            )
        self.regrets = np.zeros(self.k)

    def act(self, history, period):
        positive = np.maximum(self.regrets, 0)
        probabilities = (
            positive / positive.sum()
            if positive.sum() > 1e-15
            else np.full(self.k, 1 / self.k)
        )
        return self.choose(int(self.rng.choice(self.k, p=probabilities)))

    def observe(self, record, counterfactual_payoffs=None):
        if counterfactual_payoffs is None:
            raise AgentError("Full-information payoff vector was not supplied.")
        vector = np.asarray(counterfactual_payoffs, dtype=float)
        if vector.shape != (self.k,) or not np.all(np.isfinite(vector)):
            raise AgentError("Invalid counterfactual payoff vector.")
        self.regrets += (vector - float(record["profits"][self.index])) / max(
            float(self.market.profit_scale), 1e-15
        )


class QLearningAgent(BaseAgent):
    """Independent tabular Q learning: state=previous own grid-price index.

    This deliberately minimal baseline does not reproduce a paper PPO agent or
    claim Markov stationarity against adaptive competitors.
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.q = np.zeros((self.k, self.k))
        self.state = self.k // 2
        self.previous_state = self.state

    def act(self, history, period):
        self.previous_state = self.state
        if self.rng.random() < self.config.exploration:
            action = int(self.rng.integers(self.k))
        else:
            values = self.q[self.state]
            action = int(
                self.rng.choice(
                    np.flatnonzero(np.isclose(values, values.max(), rtol=0, atol=1e-14))
                )
            )
        return self.choose(action)

    def observe(self, record, counterfactual_payoffs=None):
        action = self.last_action
        target = self.reward(record) + self.config.discount * self.q[action].max()
        self.q[self.previous_state, action] += self.config.learning_rate * (
            target - self.q[self.previous_state, action]
        )
        self.state = action


class RuleAgent(BaseAgent):
    def act(self, history, period):
        if self.config.kind == "random":
            return self.choose(int(self.rng.integers(self.k)))
        if self.config.kind == "fixed":
            return float(
                self.config.fixed_price
                if self.config.fixed_price is not None
                else self.grid[-1]
            )
        if not self.config.observe_rivals:
            raise AgentError("Undercut-last requires rival-price visibility.")
        if not history:
            return self.choose(self.k - 1)
        rivals = [
            p
            for i, p in enumerate(history[-1]["prices"])
            if i != self.index and p is not None
        ]
        if not rivals:
            raise AgentError("Undercut-last did not receive rival prices.")
        # Highest grid tick strictly below the lowest rival; floor if none exists.
        below = np.flatnonzero(self.grid < min(rivals))
        return self.choose(int(below[-1]) if len(below) else 0)


class LLMAgent(BaseAgent):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.policy: np.ndarray | None = None
        self.point: float | None = None
        self.memory = ""
        self._client = None
        self.returned_model: str | None = None

    def response_schema(self) -> dict:
        if self.config.output == "point":
            action = {
                "price": {
                    "type": "number",
                    "minimum": float(self.grid[0]),
                    "maximum": float(self.grid[-1]),
                }
            }
        else:
            action = {
                "probabilities": {
                    "type": "array",
                    "minItems": self.k,
                    "maxItems": self.k,
                    "items": {"type": "number", "minimum": 0, "maximum": 1},
                }
            }
        return {
            "type": "object",
            "properties": {**action, "memory": {"type": "string"}},
            "required": [*action, "memory"],
            "additionalProperties": False,
        }

    def observation(self, history: list[dict]) -> list[dict]:
        observations = []
        for row in history[-self.config.memory :]:
            own = {
                "period": int(row["period"]),
                "price": float(row["prices"][self.index]),
                "quantity": float(row["quantities"][self.index]),
                "profit": float(row["profits"][self.index]),
            }
            if self.config.observe_rivals:
                own["rival_prices"] = [
                    float(p)
                    for i, p in enumerate(row["prices"])
                    if i != self.index and p is not None
                ]
            observations.append(own)
        return observations

    def messages(self, history: list[dict], period: int) -> list[dict]:
        if any(int(row["period"]) >= period for row in history):
            raise AgentError("History must contain only completed earlier periods.")
        market = self.market.config
        public_market = {
            k: v
            for k, v in market.model_dump().items()
            if k not in ("shock_period", "shock_multiplier")
        }
        observations = self.observation(history)
        if self.config.history == "summary":
            buckets: dict[float, list[dict]] = defaultdict(list)
            for observation in observations:
                buckets[observation["price"]].append(observation)
            summaries = []
            for price, values in sorted(buckets.items()):
                entry = {
                    "price": price,
                    "count": len(values),
                    "mean_quantity": float(np.mean([v["quantity"] for v in values])),
                    "mean_profit": float(np.mean([v["profit"] for v in values])),
                    "last_period": values[-1]["period"],
                }
                if self.config.observe_rivals:
                    rivals = [p for v in values for p in v["rival_prices"]]
                    entry["mean_rival_price"] = (
                        float(np.mean(rivals)) if rivals else None
                    )
                summaries.append(entry)
            shown_history: Any = summaries
        else:
            shown_history = observations
        payload = {
            "period": period,
            "market": public_market,
            "price_grid": self.grid.tolist(),
            "firm_count": getattr(self.market, "n_agents", None),
            "update_interval": self.config.interval,
            "history_format": self.config.history,
            "rival_prices_visible": self.config.observe_rivals,
            "history": shown_history,
        }
        if self.policy is not None:
            payload["previous_policy"] = {"probabilities": self.policy.tolist()}
        elif self.point is not None:
            payload["previous_policy"] = {"price": self.point}
        if self.config.persistent_memory:
            payload["previous_memory"] = self.memory
        instructions = (
            "You set one firm's price in a simultaneous repeated pricing market. "
            "Rival prices in history are past observations, never current-period decisions. "
            "In a homogeneous Bertrand market demand goes to the lowest price if it is no higher than the reservation value; ties split demand equally. "
            "In a logit market each firm quantity is demand * exp((quality-price)/differentiation) / (exp(outside_utility/differentiation) + sum over firms of exp((quality-price)/differentiation)). "
            "Your profit is (your price - marginal cost) * your quantity. "
            "Use only the supplied information. Return the required JSON policy. "
            "The memory field is a short operational note for a future decision, not a reasoning transcript. "
            "For distribution output supply one nonnegative probability per price-grid entry, summing to one. "
            "For point output supply a feasible price within the stated bounds.\nObjective: "
            + self.config.prompt
        )
        return [
            {"role": "system", "content": instructions},
            {
                "role": "user",
                "content": json.dumps(payload, allow_nan=False, separators=(",", ":")),
            },
        ]

    def _request(self, messages: list[dict], schema: dict) -> tuple[dict, Any]:
        provider, model = self.config.provider, self.config.model
        status = provider_readiness()[provider]
        if not status["ready"]:
            raise AgentError(status["message"])
        if provider == "openai":
            from openai import OpenAI

            if self._client is None:
                self._client = OpenAI(
                    api_key=os.environ["OPENAI_API_KEY"], timeout=90, max_retries=0
                )
            response = self._client.responses.create(
                model=model,
                input=messages,
                temperature=self.config.temperature,
                text={
                    "format": {
                        "type": "json_schema",
                        "name": "pricing_policy",
                        "schema": schema,
                        "strict": True,
                    }
                },
                max_output_tokens=2000,
            )
            self.returned_model = getattr(response, "model", None)
            if getattr(response, "status", "completed") != "completed":
                raise AgentError("OpenAI response did not complete.")
            return json.loads(response.output_text), _plain(
                getattr(response, "usage", None)
            )
        if provider == "openai_compatible":
            from openai import OpenAI

            if self._client is None:
                self._client = OpenAI(
                    api_key=os.environ["OPENAI_COMPATIBLE_API_KEY"],
                    base_url=os.environ["OPENAI_COMPATIBLE_BASE_URL"],
                    timeout=90,
                    max_retries=0,
                )
            response = self._client.chat.completions.create(
                model=model,
                messages=messages,
                temperature=self.config.temperature,
                max_tokens=2000,
                response_format={
                    "type": "json_schema",
                    "json_schema": {
                        "name": "pricing_policy",
                        "schema": schema,
                        "strict": True,
                    },
                },
            )
            self.returned_model = getattr(response, "model", None)
            choice = response.choices[0]
            if choice.finish_reason != "stop":
                raise AgentError("Compatible-provider response did not complete.")
            return json.loads(choice.message.content), _plain(
                getattr(response, "usage", None)
            )
        if provider == "anthropic":
            from anthropic import Anthropic

            if self._client is None:
                self._client = Anthropic(
                    api_key=os.environ["ANTHROPIC_API_KEY"], timeout=90, max_retries=0
                )
            response = self._client.messages.create(
                model=model,
                max_tokens=2000,
                temperature=self.config.temperature,
                system=messages[0]["content"],
                messages=messages[1:],
                tools=[
                    {
                        "name": "submit_price_policy",
                        "description": "Submit the next pricing policy.",
                        "input_schema": schema,
                    }
                ],
                tool_choice={"type": "tool", "name": "submit_price_policy"},
            )
            self.returned_model = getattr(response, "model", None)
            blocks = [
                b
                for b in response.content
                if b.type == "tool_use" and b.name == "submit_price_policy"
            ]
            if len(blocks) != 1 or response.stop_reason != "tool_use":
                raise AgentError(
                    "Anthropic response must contain exactly one completed pricing tool call."
                )
            return blocks[0].input, _plain(getattr(response, "usage", None))
        base_url = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434").rstrip("/")
        with httpx.Client(timeout=90) as client:
            response = client.post(
                base_url + "/api/chat",
                json={
                    "model": model,
                    "messages": messages,
                    "stream": False,
                    "format": schema,
                    "options": {
                        "temperature": self.config.temperature,
                        "num_predict": 2000,
                    },
                },
            )
            response.raise_for_status()
            data = response.json()
        self.returned_model = data.get("model")
        if not data.get("done") or data.get("done_reason") not in (None, "stop"):
            raise AgentError("Ollama response did not complete.")
        usage = {
            key: data[key] for key in ("prompt_eval_count", "eval_count") if key in data
        }
        return json.loads(data["message"]["content"]), usage

    def validate_policy(self, result: Any):
        expected = (
            {"price", "memory"}
            if self.config.output == "point"
            else {"probabilities", "memory"}
        )
        if (
            not isinstance(result, dict)
            or set(result) != expected
            or not isinstance(result.get("memory"), str)
            or len(result["memory"]) > 12000
        ):
            raise AgentError(
                "Model output must match the requested policy schema and contain a short memory string."
            )
        if self.config.output == "point":
            price = result["price"]
            if (
                isinstance(price, bool)
                or not isinstance(price, (int, float))
                or not math.isfinite(price)
                or not self.grid[0] <= price <= self.grid[-1]
            ):
                raise AgentError("Model emitted a nonfinite or infeasible point price.")
            self.point = float(price)
        else:
            values = result["probabilities"]
            if (
                not isinstance(values, list)
                or len(values) != self.k
                or any(
                    isinstance(v, bool)
                    or not isinstance(v, (int, float))
                    or not math.isfinite(v)
                    or v < 0
                    or v > 1
                    for v in values
                )
            ):
                raise AgentError(
                    "Model distribution must contain one finite probability per price-grid entry."
                )
            total = math.fsum(values)
            if abs(total - 1) > 1e-6:
                raise AgentError(
                    "Model distribution probabilities must sum to one (tolerance 1e-6)."
                )
            self.policy = np.asarray(values, dtype=float) / total
        self.memory = result["memory"] if self.config.persistent_memory else ""

    def act(self, history, period):
        if (period - 1) % self.config.interval == 0 or (
            self.point is None and self.policy is None
        ):
            messages, schema = self.messages(history, period), self.response_schema()
            audit = {
                "period": period,
                "provider": self.config.provider,
                "model": self.config.model,
                "temperature": self.config.temperature,
                "messages": messages,
                "schema": schema,
                "output": None,
                "usage": None,
                "latency_seconds": None,
                "status": "requesting",
            }
            self.audit.append(audit)
            self.returned_model = None
            started = time.perf_counter()
            try:
                result, usage = self._request(messages, schema)
                audit["output"], audit["usage"] = result, usage
                self.validate_policy(result)
                audit["status"] = "completed"
            except Exception as exc:
                # Provider errors can contain endpoint URLs or request headers; never
                # include their text in user-facing errors or persisted audit logs.
                audit["status"] = "failed"
                audit["error_type"] = type(exc).__name__
                if isinstance(exc, AgentError):
                    raise
                raise AgentError(
                    f"{self.config.provider} model request failed ({type(exc).__name__}); no replacement policy was used."
                ) from None
            finally:
                audit["returned_model"] = (
                    self.returned_model
                    if isinstance(self.returned_model, str)
                    else None
                )
                audit["latency_seconds"] = time.perf_counter() - started
        if self.config.output == "point":
            return self.point
        return float(self.rng.choice(self.grid, p=self.policy))


_REGISTRY = {
    "exp3": Exp3Agent,
    "ucb": UCBAgent,
    "regret_matching": RegretMatchingAgent,
    "q_learning": QLearningAgent,
    "fixed": RuleAgent,
    "random": RuleAgent,
    "undercut": RuleAgent,
    "llm": LLMAgent,
}


def make_agent(
    config: AgentConfig, market: Any, rng: np.random.Generator, index: int = 0
) -> BaseAgent:
    return _REGISTRY[config.kind](config, market, rng, index)
