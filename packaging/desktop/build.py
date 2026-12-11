"""Build, archive and verify the desktop program for the current platform.

    python packaging/desktop/build.py               build + self-test the archive
    python packaging/desktop/build.py --gui-test    also open the native window

PyInstaller cannot cross-compile, so each platform builds on its own operating
system (see .github/workflows/desktop.yml). Verification extracts the finished
archive into a fresh folder and runs the program's ``--self-test`` from there,
testing exactly what users download.
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile
import zipfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))

from econbench import __version__  # noqa: E402
from econbench.distribution import APP_NAME, artifact_name, current_arch, current_platform  # noqa: E402
from econbench.downloads import sha256_file  # noqa: E402

sys.path.insert(0, str(HERE))
from icon import write_icons  # noqa: E402


def run(command: list[str], **kwargs) -> None:
    print("+", " ".join(map(str, command)), flush=True)
    subprocess.run(command, check=True, **kwargs)


def build(work: Path) -> Path:
    icons = write_icons(work / "icons")
    env = {**os.environ, "ECONBENCH_ICON_DIR": str(icons["png"].parent)}
    dist = work / "dist"
    run(
        [
            sys.executable,
            "-m",
            "PyInstaller",
            "--noconfirm",
            "--clean",
            "--log-level=WARN",
            f"--distpath={dist}",
            f"--workpath={work / 'pyinstaller'}",
            str(HERE / "econbench.spec"),
        ],
        env=env,
    )
    if current_platform() == "macos":
        return dist / f"{APP_NAME}.app"
    bundle = dist / APP_NAME
    if current_platform() == "linux":
        shutil.copy2(icons["png"], bundle / "econbench.png")
    return bundle


def archive(bundle: Path, output: Path) -> Path:
    output.mkdir(parents=True, exist_ok=True)
    target = output / artifact_name(__version__, current_platform(), current_arch())
    target.unlink(missing_ok=True)
    platform = current_platform()
    if platform == "macos":
        # ditto preserves the framework symlinks and metadata that zipfile drops.
        run(["ditto", "-c", "-k", "--sequesterRsrc", "--keepParent", str(bundle), str(target)])
    elif platform == "linux":
        with tarfile.open(target, "w:gz") as tar:
            tar.add(bundle, arcname=bundle.name)
    else:
        with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
            for path in sorted(bundle.rglob("*")):
                zf.write(path, Path(bundle.name) / path.relative_to(bundle))
    digest = sha256_file(target)
    target.with_name(target.name + ".sha256").write_text(f"{digest}  {target.name}\n")
    print(f"{digest}  {target}")
    return target


def extract(archive_path: Path, destination: Path) -> Path:
    platform = current_platform()
    if platform == "macos":
        run(["ditto", "-x", "-k", str(archive_path), str(destination)])
        return destination / f"{APP_NAME}.app" / "Contents" / "MacOS" / APP_NAME
    if platform == "linux":
        with tarfile.open(archive_path) as tar:
            tar.extractall(destination, filter="data")
        return destination / APP_NAME / APP_NAME
    with zipfile.ZipFile(archive_path) as zf:
        zf.extractall(destination)
    return destination / APP_NAME / f"{APP_NAME}.exe"


def verify(archive_path: Path, gui: bool, report_path: Path) -> None:
    with tempfile.TemporaryDirectory(prefix="econbench-verify-") as temporary:
        executable = extract(archive_path, Path(temporary))
        if not executable.is_file():
            raise SystemExit(f"Executable missing from archive: {executable}")
        command = [str(executable), "--self-test", "--report", str(report_path)]
        if gui:
            command.append("--gui")
        print("+", " ".join(command), flush=True)
        completed = subprocess.run(command, timeout=600)
    if not report_path.is_file():
        raise SystemExit(f"Self-test produced no report (exit code {completed.returncode})")
    report = json.loads(report_path.read_text(encoding="utf-8"))
    for check in report["checks"]:
        print(f"  {'PASS' if check['ok'] else 'FAIL'}  {check['name']}: {check['detail']}")
    if completed.returncode != 0 or not report["passed"]:
        raise SystemExit("Desktop self-test failed")
    print(f"Verified {archive_path.name}")


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", type=Path, default=ROOT / "dist" / "release")
    parser.add_argument("--work", type=Path, default=ROOT / "build" / "desktop")
    parser.add_argument("--skip-verify", action="store_true")
    parser.add_argument("--gui-test", action="store_true", help="Also verify the native window renders")
    args = parser.parse_args(argv)
    bundle = build(args.work)
    target = archive(bundle, args.out)
    if not args.skip_verify:
        report = args.out / f"self-test-{current_platform()}-{current_arch()}.json"
        verify(target, args.gui_test, report)


if __name__ == "__main__":
    main()
