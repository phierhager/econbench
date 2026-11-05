"""A small, resumable round robin over explicitly supplied deployments.

Every matchup is a fresh experiment with fresh learner state. Results describe
individual matchups; there is no cross-market leaderboard or universal ranking.
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from .engine import run_experiment, implementation_digest
from .schema import AgentConfig, ExperimentConfig


def _digest(value: dict) -> str:
    canonical = json.dumps(
        value, sort_keys=True, separators=(",", ":"), allow_nan=False
    )
    return hashlib.sha256(canonical.encode()).hexdigest()


def _write_atomic(path: Path, value: dict):
    temporary = None
    try:
        with NamedTemporaryFile(
            "w",
            dir=path.parent,
            prefix="." + path.name + ".",
            suffix=".tmp",
            delete=False,
            encoding="utf-8",
        ) as handle:
            temporary = Path(handle.name)
            json.dump(
                value, handle, allow_nan=False, sort_keys=True, separators=(",", ":")
            )
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        if temporary is not None and temporary.exists():
            temporary.unlink()


def _validated_result(result: dict, config: ExperimentConfig, expected_hash: str):
    """Reject incomplete or mismatched evidence before treating it as resumable."""
    if not isinstance(result, dict) or result.get("schema_version") != "1.0":
        raise ValueError("unsupported result schema")
    result_config = ExperimentConfig.model_validate(result.get("config")).model_dump(
        mode="json"
    )
    if (
        result_config != config.model_dump(mode="json")
        or _digest(result_config) != expected_hash
    ):
        raise ValueError("result configuration does not match this matchup")
    if result.get("provenance", {}).get("config_sha256") != expected_hash:
        raise ValueError("result configuration hash does not match this matchup")
    if (
        result.get("provenance", {}).get("implementation_sha256")
        != implementation_digest()
    ):
        raise ValueError(
            "result scientific implementation differs; use a separate output directory"
        )
    runs = result.get("runs")
    if not isinstance(runs, list) or [r.get("seed") for r in runs] != config.seeds:
        raise ValueError(
            "result does not contain exactly the requested seed trajectories"
        )
    for run in runs:
        records = run.get("records")
        if (
            not isinstance(records, list)
            or len(records) != config.periods
            or [r.get("period") for r in records] != list(range(1, config.periods + 1))
        ):
            raise ValueError("result contains an incomplete trajectory")
    if not isinstance(result.get("aggregate", {}).get("final"), dict):
        raise ValueError("result does not contain final-window metrics")


def run_benchmark(
    config: ExperimentConfig,
    contenders: list[AgentConfig],
    include_self_play: bool = True,
    output_dir: Path | None = None,
) -> dict:
    """Execute unordered deployment pairs, optionally including self-play.

    ``output_dir`` enables atomic per-matchup checkpoints and ``manifest.json``.
    A completed checkpoint is reused only after comparing its entire validated
    experiment configuration and completion records. Invalid checkpoints raise
    rather than silently initiating potentially paid replacement model calls.
    LLM API calls occur only when executing explicitly supplied LLM contenders.
    """
    config = ExperimentConfig.model_validate(
        config.model_dump(mode="json")
        if isinstance(config, ExperimentConfig)
        else config
    )
    contenders = [
        AgentConfig.model_validate(
            a.model_dump(mode="json") if isinstance(a, AgentConfig) else a
        )
        for a in contenders
    ]
    if len(contenders) < (1 if include_self_play else 2):
        raise ValueError(
            "supply at least one contender with self-play or two without self-play"
        )
    if len(contenders) > 20:
        raise ValueError("a round robin supports at most 20 contenders")
    if len({a.name for a in contenders}) != len(contenders):
        raise ValueError("contender names must be unique")
    if not isinstance(include_self_play, bool):
        raise ValueError("include_self_play must be boolean")
    output_dir = Path(output_dir) if output_dir is not None else None
    if output_dir is not None:
        output_dir.mkdir(parents=True, exist_ok=True)
    base = config.model_dump(mode="json")
    contender_data = [a.model_dump(mode="json") for a in contenders]
    identity = {
        "base_config": base,
        "contenders": contender_data,
        "include_self_play": include_self_play,
    }
    report = {
        "schema_version": "1.0",
        **identity,
        "benchmark_sha256": _digest(identity),
        "status": "running",
        "matchups": [],
    }
    pair_configs = []
    for i, first in enumerate(contenders):
        for j in range(i if include_self_play else i + 1, len(contenders)):
            second = contenders[j]
            if i == j:
                # Distinct seat names are needed for the experiment contract;
                # contender names remain unchanged in matchup metadata.
                agents = [
                    first.model_copy(update={"name": first.name[:76] + " [A]"}),
                    second.model_copy(update={"name": second.name[:76] + " [B]"}),
                ]
            else:
                agents = [first, second]
            draft = config.model_copy(update={"agents": agents})
            pair = ExperimentConfig.model_validate(draft.model_dump(mode="json"))
            digest = _digest(pair.model_dump(mode="json"))
            path = output_dir / ("matchup-" + digest + ".json") if output_dir else None
            entry = {
                "agents": [first.name, second.name],
                "seats": [a.name for a in pair.agents],
                "config_sha256": digest,
                "status": "pending",
                "resumed": False,
            }
            if path is not None:
                entry["result_path"] = str(path.resolve())
            report["matchups"].append(entry)
            pair_configs.append((pair, path))

    def checkpoint():
        if output_dir is not None:
            _write_atomic(output_dir / "manifest.json", report)

    checkpoint()
    for entry, (pair, path) in zip(report["matchups"], pair_configs):
        entry["status"] = "running"
        checkpoint()
        try:
            if path is not None and path.exists():
                saved = json.loads(path.read_text(encoding="utf-8"))
                if (
                    saved.get("schema_version") != "1.0"
                    or saved.get("status") != "completed"
                    or saved.get("config_sha256") != entry["config_sha256"]
                ):
                    raise ValueError(
                        "existing matchup checkpoint is not a matching completed result"
                    )
                result = saved.get("result")
                _validated_result(result, pair, entry["config_sha256"])
                entry["resumed"] = True
            else:
                result = run_experiment(pair)
                _validated_result(result, pair, entry["config_sha256"])
                if path is not None:
                    _write_atomic(
                        path,
                        {
                            "schema_version": "1.0",
                            "status": "completed",
                            "config_sha256": entry["config_sha256"],
                            "result": result,
                        },
                    )
            entry.update(
                status="completed",
                metrics=result["aggregate"]["final"],
                summary=result.get("summary", []),
            )
            if path is None:
                entry["result"] = result
        except Exception as exc:
            entry.update(status="failed", error_type=type(exc).__name__)
            report["status"] = "failed"
            checkpoint()
            raise
        checkpoint()
    report["status"] = "completed"
    checkpoint()
    return report
