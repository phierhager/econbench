# Desktop programs and downloads

EconBench ships as native programs for Windows, macOS and Linux. Each program
contains Python, the experiment engine and the same web interface as the hosted
site, shown in the operating system's own web view (Edge WebView2 on Windows,
WKWebView on macOS, Qt WebEngine on Linux). The interface is therefore the same
on all three platforms.

The hosted site serves a public landing page at `/` that offers these
downloads. The web workspace has moved to `/app/` and still requires a login.

| Path | Access | Purpose |
| --- | --- | --- |
| `/` | public | Landing page with downloads |
| `/site/*`, `/favicon.ico`, `/robots.txt` | public | Landing page assets |
| `/downloads/manifest.json`, `/downloads/<archive>` | public | Published builds and checksums |
| `/healthz` | public | Health check |
| `/app/`, `/api/*`, `/static/*` | login | Web workspace |

Only `GET` and `HEAD` requests to these exact public paths skip the login
(`econbench/site.py`). Everything else stays behind it.

## Code layout

| Module | Responsibility |
| --- | --- |
| `econbench/distribution.py` | Supported platforms and release archive names, shared by build, publish and server |
| `econbench/downloads.py` | Validated download manifest, publishing and checksums |
| `econbench/site.py` | Public routes and the public-path allow-list |
| `econbench/http_security.py` | Security headers, cross-origin write blocking, body limits |
| `econbench/desktop/main.py` | Program entry point and command-line options |
| `econbench/desktop/server.py` | Loopback server on a random port, in a background thread |
| `econbench/desktop/guard.py` | Restricts the local server to the program's own window |
| `econbench/desktop/window.py` | Native window, with the default browser as a fallback |
| `econbench/desktop/selftest.py` | End-to-end checks run inside the shipped program |
| `econbench/desktop/instance.py` | One running program per data folder |
| `econbench/desktop/paths.py` | Per-user data folders |
| `packaging/desktop/` | PyInstaller spec, icon generation and the build script |

## Running from source

```sh
pip install -e '.[desktop]'
econbench-desktop              # native window
econbench-desktop --browser    # default browser instead
econbench-desktop --self-test  # headless end-to-end checks, exit code 0 or 1
```

Experiments are stored per user:

- Windows: `%LOCALAPPDATA%\EconBench`
- macOS: `~/Library/Application Support/EconBench`
- Linux: `$XDG_DATA_HOME/econbench` (default `~/.local/share/econbench`)

Logs are in the `logs` subfolder. `--data-dir` selects another folder. A second
program using the same folder exits with code 3 instead of disturbing the
running one.

## Building

PyInstaller cannot cross-compile, so each program is built on its own operating
system:

```sh
pip install -e '.[dev,desktop,build]'
python packaging/desktop/build.py            # build, archive, then verify the archive
python packaging/desktop/build.py --gui-test # also check that the native window renders
```

The build writes `dist/release/EconBench-<version>-<platform>-<arch>.<zip|tar.gz>`
and a `.sha256` file next to it. Verification extracts the archive into an empty
folder and runs `--self-test` from there, so it tests exactly the files users
download. The checks are:

1. the server starts and reports healthy;
2. a foreign `Host` header is refused (DNS-rebinding protection);
3. the workspace, API and assets are refused without a session;
4. an invalid launch token is refused;
5. the launch token works once and sets an HttpOnly, SameSite=Strict cookie;
6. the interface and its assets load with security headers;
7. the API reports the program's version;
8. cross-origin writes are refused;
9. a baseline experiment runs, persists, and exports as JSON (with its
   scientific fingerprint), CSV and a Markdown report;
10. with `--gui-test`, the native window renders the workspace.

Self-tests use a temporary data folder and never touch real experiments.

Linux builds need Qt WebEngine's runtime libraries at build time. On Ubuntu,
see the `apt-get install` list in `.github/workflows/desktop.yml`. Users'
desktops already have them.

## Continuous integration and releases

- The workflows run on standard GitHub-hosted runners when the repository is
  public. `checks.yml` runs the test suite on Linux, Windows and macOS for
  pushes to `main`, plus the browser UI, landing page and locked runtime checks.
- `desktop.yml` builds Linux x86-64, Windows x86-64, macOS Apple silicon and
  macOS Intel on pushes to `main` and version tags. The Linux build uses an
  Ubuntu 22.04 container. Each job tests the Python code, the website and the
  extracted archive, including the native window. Tag runs upload release
  artifacts.
- Pushing a tag `vX.Y.Z` that matches `econbench/__init__.py` publishes a GitHub
  Release after all four targets pass. The tagged commit must already be on
  `main`. The release attaches the four archives and `SHA256SUMS`.
- The release job runs in the `release` environment. In the repository
  settings, add required reviewers to that environment, and a tag ruleset that
  restricts who may create `v*` tags. Then no single account can publish a
  build.

All third-party Actions are pinned to full commit SHAs. Update them deliberately.

## Offering downloads on the website

### Automatic updates from GitHub Releases

First update the server's checkout and installed package using its usual
deployment procedure (`git pull --ff-only` followed by `uv sync --locked --no-dev`,
or reinstall the package if you use pip). Then run this once as the same OS user
that owns the website's downloads:

```sh
.venv/bin/econbench sync-downloads --repository phierhager/econbench \
  --dest /absolute/path/to/website-data/downloads
```

Use the website's actual `ECONBENCH_DOWNLOADS_DIR` (or its data directory's
`downloads` subfolder) for `--dest`. The command fetches the latest published
stable GitHub Release, requires all four desktop archives, verifies them against
`SHA256SUMS`, then atomically updates the website's manifest. The running site
notices the new manifest without restarting. No GitHub token is needed for this
public repository.

To keep it updated, add this line with `crontab -e` on that server, replacing the
three absolute paths with your repository, downloads and log locations:

```cron
*/5 * * * * cd /absolute/path/to/econbench && /usr/bin/flock -n .downloads-sync.lock .venv/bin/econbench sync-downloads --repository phierhager/econbench --dest /absolute/path/to/website-data/downloads >> /absolute/path/to/download-sync.log 2>&1
```

This checks every five minutes. `flock` prevents overlapping syncs. Unchanged
releases fetch only metadata and checksums, then verify the local files, without
downloading the archives again. Failed downloads, incomplete releases and
checksum mismatches keep the current downloads available and exit with an error
in the log. Older releases cannot replace a newer published version. The sync
installs archives only; it never pulls or runs release code on the server.

New downloads appear after a successful **tagged release**, once the existing
desktop workflow has tested all four platforms and published its assets. A
`main` build on its own does not publish a release. This also works for releases
created by the workflow's `GITHUB_TOKEN`, which [does not trigger another
release-event workflow](https://docs.github.com/en/actions/concepts/security/github_token).

Older archives remain available for existing links. Add `--prune` to the sync
command if you want to delete archives from previous versions after publishing.

### Manual publishing

Copy a release's archives and `SHA256SUMS` to the server, then publish:

```sh
econbench publish-downloads EconBench-*.zip EconBench-*.tar.gz \
  --checksums SHA256SUMS --prune
```

`--checksums` is required. Publishing refuses any archive that is missing from
`SHA256SUMS` or does not match it. Download the release files with your own
tools; never take them from the web server being updated. Archives go to `ECONBENCH_DOWNLOADS_DIR` (default
`<ECONBENCH_DATA_DIR>/downloads`, or `--dest`). They are copied before the
manifest is replaced atomically, so visitors never see a partial release.
`--prune` removes older versions.

The server only offers files that are listed in the manifest, have a valid
release name, are regular files (not links), and still have their published
size. If a file is changed or replaced, the whole manifest is withdrawn. If
nothing is published, the landing page displays an honest empty state. Set
`ECONBENCH_RELEASES_URL` only if you have a separate, publicly accessible
release page to link. Visitors can download the server's published archives
without a GitHub account or a website password.

## Security model of the desktop program

Any program or web page on a computer can connect to a loopback port, so the
port alone protects nothing. The desktop server:

- listens only on `127.0.0.1`, on a random port;
- answers only requests whose `Host` is exactly `127.0.0.1:<port>`, which stops
  malicious websites using DNS rebinding;
- opens a session only through a random single-use launch token passed to its
  own window. The token is exchanged for an HttpOnly, SameSite=Strict cookie,
  which every request must carry. Each launch issues a new session, which
  invalidates earlier cookies. In browser mode, the token reaches the browser
  through an owner-only file in the private data folder, never a command line;
  the file is deleted after 30 seconds;
- sends the window to the workspace instead of the public landing page;
- refuses cross-origin writes and sends the same security headers as the
  hosted site;
- ignores hosted-server login settings in the user's environment and stores
  data in a private (`0700`) per-user folder.

The window opens external links in the system browser and never loads other
sites itself. Personal provider keys stay in memory only, as on the server.

Known limits:

- **Unsigned builds.** Until code-signing certificates are configured, Windows
  SmartScreen and macOS Gatekeeper warn on first launch. The checksum on the
  landing page comes from the same server as the download, so it only proves
  the download is intact. Users who need assurance about the source should
  compare against the SHA-256 checksum shown on the download page. Signing needs an Apple
  Developer ID with notarization, and a Windows code-signing certificate.
  `ECONBENCH_CODESIGN_IDENTITY` is passed to PyInstaller on macOS, but
  notarization is not automated.
- **Linux sandbox.** On distributions that restrict unprivileged user
  namespaces (Ubuntu 24.04 and later), Qt WebEngine's renderer sandbox cannot
  start, so the program disables it there only. The renderer loads only the
  program's own local origin.
- **Linux graphics.** The desktop window defaults to software rendering so it
  can start on X11 displays without GLX. The packaged Linux GUI test runs with
  GLX disabled.
- **Browser fallback.** With `--browser`, or when no native web view is
  available, the session cookie lives in the user's normal browser. Browsers
  share loopback cookies across ports, so another local service on `127.0.0.1`
  could receive it. Prefer the native window on shared computers. On Linux, the
  temporary browser launch file is kept in an owner-only folder under the home
  directory so confined browsers can read it. Experiment data stays in the
  configured data folder. The portable Linux build opens the default browser
  through `xdg-open` using the host library search path.
- **Architectures.** CI builds Linux x86-64, Windows x86-64, macOS Apple silicon
  and macOS Intel.
