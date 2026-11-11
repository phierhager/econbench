"""Frozen-program entry point (PyInstaller needs a script, not a module)."""

import multiprocessing

from econbench.desktop.main import main

if __name__ == "__main__":
    multiprocessing.freeze_support()
    raise SystemExit(main())
