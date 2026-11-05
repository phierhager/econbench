"""Round-robin checkpoints must be complete, isolated, and configuration-specific."""

import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from econbench.benchmark import run_benchmark
from econbench.engine import run_experiment
from econbench.schema import AgentConfig, ExperimentConfig


class BenchmarkTests(unittest.TestCase):
    def setUp(self):
        self.config = ExperimentConfig(periods=10, seeds=[7])
        self.contenders = [
            AgentConfig(name="Fixed", kind="fixed"),
            AgentConfig(name="Random", kind="random"),
        ]

    def test_unordered_round_robin_with_selfplay(self):
        report = run_benchmark(self.config, self.contenders)
        self.assertEqual(report["status"], "completed")
        self.assertEqual(
            [m["agents"] for m in report["matchups"]],
            [["Fixed", "Fixed"], ["Fixed", "Random"], ["Random", "Random"]],
        )
        for match in report["matchups"]:
            self.assertEqual(match["status"], "completed")
            self.assertEqual(len(match["result"]["runs"][0]["records"]), 10)
            self.assertIn("price_elevation", match["metrics"])
        self.assertEqual(report["matchups"][0]["seats"], ["Fixed [A]", "Fixed [B]"])
        self.assertEqual(self.config.agents[0].name, "Exp3")
        self.assertEqual(self.contenders[0].name, "Fixed")

    def test_no_selfplay(self):
        report = run_benchmark(self.config, self.contenders, include_self_play=False)
        self.assertEqual(len(report["matchups"]), 1)
        self.assertEqual(report["matchups"][0]["agents"], ["Fixed", "Random"])

    def test_exact_completed_configs_resume_without_running(self):
        with tempfile.TemporaryDirectory() as directory:
            first = run_benchmark(
                self.config, self.contenders, output_dir=Path(directory)
            )
            with patch(
                "econbench.benchmark.run_experiment",
                side_effect=AssertionError("resume must not execute"),
            ):
                second = run_benchmark(
                    self.config, self.contenders, output_dir=Path(directory)
                )
            self.assertTrue(all(m["resumed"] for m in second["matchups"]))
            self.assertEqual(first["benchmark_sha256"], second["benchmark_sha256"])
            self.assertTrue(
                all(Path(m["result_path"]).exists() for m in second["matchups"])
            )
            manifest = json.loads((Path(directory) / "manifest.json").read_text())
            self.assertEqual(manifest["status"], "completed")
            self.assertEqual(list(Path(directory).glob("*.tmp")), [])

    def test_different_prompt_config_cannot_reuse(self):
        with tempfile.TemporaryDirectory() as directory:
            first = run_benchmark(
                self.config,
                self.contenders,
                include_self_play=False,
                output_dir=Path(directory),
            )
            changed = [
                self.contenders[0].model_copy(
                    update={"prompt": "A distinct experiment prompt."}
                ),
                self.contenders[1],
            ]
            with patch(
                "econbench.benchmark.run_experiment", wraps=run_experiment
            ) as run:
                second = run_benchmark(
                    self.config,
                    changed,
                    include_self_play=False,
                    output_dir=Path(directory),
                )
            self.assertEqual(run.call_count, 1)
            self.assertNotEqual(
                first["matchups"][0]["config_sha256"],
                second["matchups"][0]["config_sha256"],
            )
            self.assertFalse(second["matchups"][0]["resumed"])

    def test_incomplete_saved_result_rejected_without_calls(self):
        with tempfile.TemporaryDirectory() as directory:
            report = run_benchmark(
                self.config,
                self.contenders,
                include_self_play=False,
                output_dir=Path(directory),
            )
            path = Path(report["matchups"][0]["result_path"])
            saved = json.loads(path.read_text())
            saved["result"]["runs"][0]["records"].pop()
            path.write_text(json.dumps(saved))
            with patch(
                "econbench.benchmark.run_experiment",
                side_effect=AssertionError("must not silently rerun"),
            ):
                with self.assertRaisesRegex(ValueError, "incomplete trajectory"):
                    run_benchmark(
                        self.config,
                        self.contenders,
                        include_self_play=False,
                        output_dir=Path(directory),
                    )
            self.assertEqual(
                json.loads((Path(directory) / "manifest.json").read_text())["status"],
                "failed",
            )

    def test_mismatched_hash_rejected_without_calls(self):
        with tempfile.TemporaryDirectory() as directory:
            report = run_benchmark(
                self.config,
                self.contenders,
                include_self_play=False,
                output_dir=Path(directory),
            )
            path = Path(report["matchups"][0]["result_path"])
            saved = json.loads(path.read_text())
            saved["config_sha256"] = "wrong"
            path.write_text(json.dumps(saved))
            with patch(
                "econbench.benchmark.run_experiment",
                side_effect=AssertionError("must not silently rerun"),
            ):
                with self.assertRaises(ValueError):
                    run_benchmark(
                        self.config,
                        self.contenders,
                        include_self_play=False,
                        output_dir=Path(directory),
                    )

    def test_different_implementation_rejected_without_paid_replacement(self):
        with tempfile.TemporaryDirectory() as directory:
            report = run_benchmark(
                self.config,
                self.contenders,
                include_self_play=False,
                output_dir=Path(directory),
            )
            path = Path(report["matchups"][0]["result_path"])
            saved = json.loads(path.read_text())
            saved["result"]["provenance"]["implementation_sha256"] = "0" * 64
            path.write_text(json.dumps(saved))
            with patch(
                "econbench.benchmark.run_experiment",
                side_effect=AssertionError("must not silently rerun"),
            ):
                with self.assertRaisesRegex(ValueError, "implementation differs"):
                    run_benchmark(
                        self.config,
                        self.contenders,
                        include_self_play=False,
                        output_dir=Path(directory),
                    )

    def test_partial_failure_preserves_completed_pair_for_resume(self):
        with tempfile.TemporaryDirectory() as directory:
            calls = 0

            def fail_second(config):
                nonlocal calls
                calls += 1
                if calls == 2:
                    raise RuntimeError("interrupted")
                return run_experiment(config)

            with patch("econbench.benchmark.run_experiment", side_effect=fail_second):
                with self.assertRaises(RuntimeError):
                    run_benchmark(
                        self.config, self.contenders, output_dir=Path(directory)
                    )
            manifest = json.loads((Path(directory) / "manifest.json").read_text())
            self.assertEqual(
                [m["status"] for m in manifest["matchups"]],
                ["completed", "failed", "pending"],
            )
            with patch(
                "econbench.benchmark.run_experiment", wraps=run_experiment
            ) as run:
                resumed = run_benchmark(
                    self.config, self.contenders, output_dir=Path(directory)
                )
            self.assertEqual(run.call_count, 2)
            self.assertTrue(resumed["matchups"][0]["resumed"])

    def test_invalid_contenders_and_full_matchup_validation(self):
        with self.assertRaises(ValueError):
            run_benchmark(self.config, [])
        with self.assertRaises(ValueError):
            run_benchmark(self.config, [self.contenders[0]], include_self_play=False)
        with self.assertRaises(ValueError):
            run_benchmark(self.config, [self.contenders[0], self.contenders[0]])
        invalid = AgentConfig(name="Invalid", kind="fixed", fixed_price=10)
        with self.assertRaises(ValueError):
            run_benchmark(self.config, [invalid])


if __name__ == "__main__":
    unittest.main()
