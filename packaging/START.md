# Start EconBench

Extract the whole archive into a writable folder and open a terminal in the
extracted folder. The package includes Python. You do not need to install Python or Node.

- Linux and macOS: run `./econbench serve`.
- Windows PowerShell: run `.\econbench.exe serve`.

Open <http://127.0.0.1:8000> in your browser. Keep the terminal open while you
use the app. Press Ctrl+C to stop the server. If port 8000 is in use, add
`--port 8001` and open <http://127.0.0.1:8001> instead.

SQLite and study results are stored in `.econbench` in the folder where you
start the server. Set `ECONBENCH_DATA_DIR` to an absolute path to reuse the
same workspace across versions, or move your workspace folder to the new
release before starting it.

The opening calibration and included baseline examples run without an API key.
To write a baseline result without starting the browser UI, use
`./econbench run examples/baseline.json --output result.json` on Linux or macOS,
or `.\econbench.exe run examples/baseline.json --output result.json` on Windows.

These are portable command-line builds. The macOS build has no Apple Developer
ID signature or notarization, and the Windows build has no publisher signature.
