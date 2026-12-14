"""Local UI and reproducible command-line execution."""

import argparse
import json
import os
from pathlib import Path


def main():
    # Research records, account files and exports are private to this OS user.
    os.umask(0o077)
    parser = argparse.ArgumentParser(description="EconBench pricing arena")
    sub = parser.add_subparsers(dest="command")
    serve = sub.add_parser("serve", help="Open the experiment UI and API")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", default=8000, type=int)
    run = sub.add_parser("run", help="Run an experiment from a JSON configuration")
    run.add_argument("config", type=Path)
    run.add_argument("--output", type=Path, default=Path("result.json"))
    benchmark = sub.add_parser(
        "benchmark", help="Run or resume a contender round robin"
    )
    benchmark.add_argument("config", type=Path)
    benchmark.add_argument("--output", type=Path, default=Path("benchmark-results"))
    publish = sub.add_parser(
        "publish-downloads",
        help="Offer desktop release archives on the website's landing page",
    )
    publish.add_argument("archives", type=Path, nargs="+")
    publish.add_argument(
        "--dest", type=Path, default=None, help="Defaults to ECONBENCH_DOWNLOADS_DIR"
    )
    publish.add_argument(
        "--prune", action="store_true", help="Remove previously published archives"
    )
    publish.add_argument(
        "--checksums",
        type=Path,
        required=True,
        help="The release's SHA256SUMS; every archive must match before publishing",
    )
    sync = sub.add_parser(
        "sync-downloads", help="Update website downloads from the latest public GitHub release"
    )
    sync.add_argument("--repository", required=True, help="Public GitHub owner/repository")
    sync.add_argument("--dest", type=Path, default=None, help="Defaults to ECONBENCH_DOWNLOADS_DIR")
    sync.add_argument("--prune", action="store_true", help="Remove previously published archives")
    args = parser.parse_args()
    if args.command == "sync-downloads":
        import httpx

        from .downloads import downloads_dir
        from .release_sync import sync_release

        os.umask(0o022)
        try:
            manifest, changed = sync_release(args.repository, args.dest or downloads_dir(), prune=args.prune)
        except (OSError, ValueError, httpx.HTTPError) as error:
            parser.exit(1, f"Download sync failed: {error}\n")
        print(f"Published {manifest.version}" if changed else f"Downloads already match {manifest.version}")
        return
    if args.command == "publish-downloads":
        from .downloads import downloads_dir, publish as publish_archives, read_checksums

        # Published archives must be readable by the web server.
        os.umask(0o022)
        manifest = publish_archives(
            args.archives,
            args.dest or downloads_dir(),
            prune=args.prune,
            checksums=read_checksums(args.checksums),
        )
        for item in manifest.files:
            print(f"{item.sha256}  {item.filename}")
        return
    if args.command == "benchmark":
        from .benchmark import run_benchmark
        from .schema import ExperimentConfig, AgentConfig

        specification = json.loads(args.config.read_text())
        result = run_benchmark(
            ExperimentConfig.model_validate(specification["experiment"]),
            [AgentConfig.model_validate(a) for a in specification["contenders"]],
            include_self_play=specification.get("include_self_play", True),
            output_dir=args.output,
        )
        print(
            f"Completed {len(result['matchups'])} matchups; saved {args.output / 'manifest.json'}"
        )
    elif args.command == "run":
        from .engine import run_experiment
        from .schema import ExperimentConfig

        config = ExperimentConfig.model_validate_json(args.config.read_text())
        result = run_experiment(config)
        args.output.write_text(json.dumps(result, indent=2, allow_nan=False))
        print(f"Saved {args.output}")
    else:
        import uvicorn

        uvicorn.run(
            "econbench.api:app",
            host=getattr(args, "host", "127.0.0.1"),
            port=getattr(args, "port", 8000),
            limit_concurrency=100,
            backlog=128,
            timeout_keep_alive=5,
            server_header=False,
        )


if __name__ == "__main__":
    main()
