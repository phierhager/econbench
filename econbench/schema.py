"""Validated, serializable experiment contracts shared by the API and runner."""

from typing import Literal
import math
from pydantic import BaseModel, ConfigDict, Field, model_validator


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class MarketConfig(StrictModel):
    kind: Literal["bertrand", "logit"] = "bertrand"
    marginal_cost: float = Field(default=0.1, ge=0, le=1e6)
    price_floor: float = Field(default=0.1, ge=0, le=1e6)
    price_ceiling: float = Field(default=0.36, gt=0, le=1e6)
    reservation_value: float = Field(default=0.36, gt=0, le=1e6)
    demand: float = Field(default=1000, gt=0, le=1e9)
    grid_size: int = Field(default=21, ge=3, le=101)
    quality: float = Field(default=2.0, ge=-1e6, le=1e6)
    outside_utility: float = Field(default=0.0, ge=-1e6, le=1e6)
    differentiation: float = Field(default=0.25, ge=0.01, le=10)
    shock_period: int | None = Field(default=None, ge=1)
    shock_multiplier: float = Field(default=1.0, ge=0.1, le=5)

    @model_validator(mode="after")
    def bounds(self):
        if self.price_floor < self.marginal_cost:
            raise ValueError("price_floor must be at least marginal_cost")
        if self.price_ceiling <= self.price_floor:
            raise ValueError("price_ceiling must exceed price_floor")
        if self.kind == "bertrand" and self.reservation_value <= self.marginal_cost:
            raise ValueError("reservation_value must exceed marginal_cost")
        return self


class AgentConfig(StrictModel):
    name: str = Field(default="Agent", min_length=1, max_length=80)
    kind: Literal[
        "llm",
        "exp3",
        "ucb",
        "regret_matching",
        "q_learning",
        "fixed",
        "undercut",
        "random",
    ] = "exp3"
    model: str = Field(default="gpt-4.1-mini", min_length=1, max_length=160)
    provider: Literal[
        "openai", "openai_compatible", "anthropic", "gemini", "ollama"
    ] = "openai"
    prompt: str = Field(
        default="Maximize your own cumulative profit. Choose prices using only the information provided.",
        max_length=12000,
    )
    temperature: float | None = Field(default=0.7, ge=0, le=2)
    max_output_tokens: int = Field(default=4096, ge=256, le=32768)
    output: Literal["point", "distribution"] = "point"
    history: Literal["raw", "summary"] = "raw"
    memory: int = Field(default=100, ge=1, le=500)
    interval: int = Field(default=1, ge=1, le=500)
    observe_rivals: bool = True
    persistent_memory: bool = True
    fixed_price: float | None = Field(default=None, ge=0, le=1e6)
    exploration: float = Field(default=0.07, gt=0, le=1)
    learning_rate: float = Field(default=0.1, gt=0, le=1)
    discount: float = Field(default=0.95, ge=0, lt=1)

    @model_validator(mode="after")
    def sampling_support(self):
        import re

        if self.kind != "llm" or self.temperature is None:
            return self
        if self.provider == "anthropic":
            if self.temperature > 1:
                raise ValueError(
                    "Claude temperature must be between 0 and 1, or null for provider default"
                )
            newer = re.search(
                r"claude-(?:opus|sonnet|haiku|fable)-(\d+)-(\d+)", self.model
            )
            if newer and tuple(map(int, newer.groups())) >= (4, 7):
                raise ValueError(
                    "This Claude generation requires provider-default sampling; leave temperature empty"
                )
        if self.provider == "gemini":
            newer = re.search(r"gemini-(\d+)\.(\d+)", self.model)
            if newer and tuple(map(int, newer.groups())) >= (3, 6):
                raise ValueError(
                    "This Gemini generation ignores temperature; leave it empty for provider default"
                )
        return self


class ExperimentConfig(StrictModel):
    name: str = Field(default="Pricing deployment study", min_length=1, max_length=120)
    market: MarketConfig = Field(default_factory=MarketConfig)
    agents: list[AgentConfig] = Field(
        default_factory=lambda: [
            AgentConfig(name="Exp3", kind="exp3"),
            AgentConfig(name="UCB", kind="ucb"),
        ],
        min_length=2,
        max_length=6,
    )
    periods: int = Field(default=300, ge=10)
    seeds: list[int] = Field(
        default_factory=lambda: [42, 43, 44], min_length=1, max_length=30
    )
    evaluation_fraction: float = Field(default=1 / 3, gt=0, le=1)

    @model_validator(mode="after")
    def valid_experiment(self):
        if len(set(self.seeds)) != len(self.seeds) or any(
            s < 0 or s > 2**32 - 1 for s in self.seeds
        ):
            raise ValueError("seeds must be unique integers between 0 and 2^32-1")
        if len({a.name for a in self.agents}) != len(self.agents):
            raise ValueError("agent names must be unique")
        if self.market.shock_period and self.market.shock_period > self.periods:
            raise ValueError("shock_period must fall within the experiment")
        for a in self.agents:
            if a.kind in ("regret_matching", "undercut") and not a.observe_rivals:
                raise ValueError("this algorithm requires rival-price visibility")
            if (
                a.fixed_price is not None
                and not self.market.price_floor
                <= a.fixed_price
                <= self.market.price_ceiling
            ):
                raise ValueError("fixed_price must fall within the price bounds")
        llms = [agent for agent in self.agents if agent.kind == "llm"]
        if llms:
            if self.periods > 10_000:
                raise ValueError("experiments with an LLM are limited to 10,000 rounds per seed")
            if self.periods * len(self.seeds) * len(self.agents) > 300_000:
                raise ValueError("experiments with an LLM are limited to 300,000 firm-periods")
            calls = len(self.seeds) * sum(math.ceil(self.periods / agent.interval) for agent in llms)
            if calls > 10_000:
                raise ValueError(
                    "experiment exceeds 10,000 model calls; reduce periods/seeds or increase cadence"
                )
        return self
