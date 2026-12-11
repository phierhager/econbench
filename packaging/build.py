"""Build a portable archive for the current OS and architecture."""

import os
import platform
from pathlib import Path
import shutil
import subprocess
import sys
import tomllib

ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "dist"


def main():
    with (ROOT / "pyproject.toml").open("rb") as file:
        version = tomllib.load(file)["project"]["version"]
    if len(sys.argv) > 1 and sys.argv[1] != f"v{version}":
        raise SystemExit(f"Release tag must be v{version}")

    system = {"Darwin": "macos", "Linux": "linux", "Windows": "windows"}[platform.system()]
    machine = platform.machine().lower()
    architecture = {"amd64": "x86_64", "aarch64": "arm64"}.get(machine, machine)
    name = f"econbench-{version}-{system}-{architecture}"
    output = DIST / name
    output.mkdir(parents=True, exist_ok=True)

    subprocess.run(
        [
            sys.executable, "-m", "PyInstaller",
            "--noconfirm", "--clean", "--onefile", "--noupx",
            "--name", "econbench",
            "--distpath", str(output),
            "--workpath", "build/portable/work",
            "--specpath", "build/portable",
            "--paths", str(ROOT),
            "--hidden-import", "econbench.api",
            "--add-data", f"{ROOT / 'econbench' / 'static'}:econbench/static",
            # The scientific fingerprint hashes the original source bytes at runtime.
            *[
                argument
                for module in ("__init__", "schema", "markets", "agents", "metrics", "engine")
                for argument in (
                    "--add-data", f"{ROOT / 'econbench' / (module + '.py')}:econbench"
                )
            ],
            str(ROOT / "packaging" / "entrypoint.py"),
        ],
        cwd=ROOT,
        check=True,
    )
    shutil.copytree(ROOT / "examples", output / "examples", dirs_exist_ok=True)
    shutil.copyfile(ROOT / "packaging" / "START.md", output / "START.md")
    archive = shutil.make_archive(
        str(DIST / name), "zip" if os.name == "nt" else "gztar", DIST, name
    )
    print(archive)


if __name__ == "__main__":
    main()
