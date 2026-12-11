# Use the chair server without a hosting subscription

An ordinary Linux SSH account can run EconBench in its own directory, with a
virtual environment and a high-numbered local port. A graphical desktop,
Docker, and root privileges are not required for that part. This uses existing
chair resources rather than renting another server. Use an ordinary application
server where the chair permits this workload, not a cluster login node.

There are two separate steps: run the application on the server, then provide
visitors with a route to it. A public web address requires the chair's HTTPS
web gateway, or a permitted tunnel. SSH access alone does not establish that
incoming web traffic is allowed.

## Install in your own account

SSH into the server using your usual host or SSH alias. The private GitHub
repository must be accessible using your normal GitHub authentication on that
machine. Never put a personal access token in a clone URL.

```sh
git clone https://github.com/phierhager/econbench.git
cd econbench
uv sync --frozen --no-dev
```

This uses `uv` to install from the committed lockfile. If `uv` is not available,
see its [user-level installation instructions](https://docs.astral.sh/uv/getting-started/installation/),
or use an available Python 3.11+ interpreter:

```sh
python3 -m venv .venv
.venv/bin/python -m pip install --require-hashes -r requirements.txt
.venv/bin/python -m pip install --no-deps .
```

No model inference runs during installation.

## Start a protected workspace

For an initial session, keep the server running in the foreground. To keep it
running after disconnecting from SSH, start a `tmux` session first if available:

```sh
tmux new -s econbench
```

Inside that session, enter the repository directory and run the following in
Bash. Passwords are entered interactively rather than written into shell history:

```sh
cd "$HOME/econbench"
umask 077
export ECONBENCH_DATA_DIR="$HOME/.local/share/econbench"
mkdir -p "$ECONBENCH_DATA_DIR"
export ECONBENCH_REQUIRE_AUTH=true
export ECONBENCH_USERNAME=econbench
read -r -s -p 'Choose a workspace password: ' ECONBENCH_PASSWORD
export ECONBENCH_PASSWORD
.venv/bin/econbench serve --host 127.0.0.1 --port 8000
```

Use the repository's actual path if it is not `$HOME/econbench`. Other model
providers use the variables listed in the [README](../README.md#connect-a-model).
Visitors can attach their own OpenAI, Claude or Gemini keys through **Models & API keys**. No provider credentials are required for conventional-learner experiments. Shared server credentials require explicit opt-in; see the [personal-key guide](personal-api-keys.md). An empty
workspace password fails closed because authentication is required.

With `tmux`, press **Ctrl+B**, then **D** to detach. Reconnect with
`tmux attach -t econbench`. A chair's login policy can still terminate user
processes at logout; if that happens, ask IT for a supported user service. For
startup after reboot, IT can enable a user service or configure its normal
service supervisor with the same command and environment. An interactive
`tmux` session does not provide automatic reboot recovery.

The database and completed audit files stay in your account's persistent data
directory, independently of the application process. Keep backups. Wait for
experiments to finish before updating or stopping the service; incomplete runs
are marked interrupted on restart. Run one process and one instance.

## Two logins with different billing permissions

To give one login access to your server's Anthropic key and another no server
keys, run this once from the repository directory:

```sh
.venv/bin/python scripts/configure_accounts.py
```

The script prompts for two usernames (defaults: `researcher` and `guest`) and
their passwords (at least 16 characters). It saves salted password hashes in
`.econbench/users.json` with file permissions `0600`. Keep this file private
and outside version control; the default location is already ignored by Git. The first account has
`"server_providers": ["anthropic"]`; the second has `"server_providers": []`.
Edit the file to change provider permissions. To replace both passwords, run
`.venv/bin/python scripts/configure_accounts.py --reset-passwords`; for just one,
use `--change-password USERNAME`. Changes apply to subsequent requests without
restarting. Old plaintext files can be migrated with `--hash-existing` after
stopping any older server version that does not support hashes.
Invalid or missing configured
files fail closed, including on `/healthz`.

Stop the running app with Ctrl+C inside its tmux session after experiments finish,
then start it with:

```sh
export ECONBENCH_USERS_FILE="$PWD/.econbench/users.json"
read -r -s -p 'Server Anthropic API key: ' ANTHROPIC_API_KEY
echo
export ANTHROPIC_API_KEY
.venv/bin/econbench serve --host 127.0.0.1 --port 8005
```

Port 8005 is appropriate when Apache forwards to that port on this same machine.
Use the port configured for your deployment. These environment variables must
be set again when starting a new shell or after reboot; tmux retains them while
its session exists. Enter secrets in the server terminal, not in chat.

`ECONBENCH_USERS_FILE` replaces the old single username/password login. Named
accounts use their own provider permissions even if `ECONBENCH_ALLOW_SERVER_KEYS`
is enabled. The Anthropic key remains in the server environment and is never
returned to either browser. The second account can still run baselines or attach
its own personal keys. Personal keys override server keys for new runs; removing
a personal key restores the funded account's server connection.

Browser workspaces and personal keys are bound to both the login and the browser
cookie. Switching logins cannot inherit another account's new experiments or
personal keys. Results still belong to the browser that created them; signing in
on another browser does not synchronize them. Historical experiments created
before browser ownership was introduced remain shared. These logins do not add
institutional SSO or spending limits. Use separate browser profiles or a private
window to test both accounts, since browsers cache HTTP Basic credentials.

The favicon is served locally. An initial `401` before successful login is the
normal HTTP Basic challenge; it must remain for the browser password prompt.

See [security hardening](security-hardening.md) for login throttling, private
file permissions, dependency checks, and the Apache hardening helper.

## Open it yourself through SSH

On **your laptop**, in a separate terminal:

```sh
ssh -N -L 127.0.0.1:8000:127.0.0.1:8000 YOUR_USER@CHAIR_HOST
```

Use your normal SSH alias instead of `YOUR_USER@CHAIR_HOST` if appropriate.
Open **http://127.0.0.1:8000/app/** on your laptop and enter the workspace login. The address without `/app/` shows the public landing page with desktop downloads.
The connection to the server travels through SSH. If port 8000 is occupied on
your laptop, change the first `8000` to `8001` and browse to port 8001.

This is [SSH local port forwarding](https://man.openbsd.org/ssh.1#L). It lets you
use the full app without opening another incoming server port. Other visitors
would also need SSH access and forwarding; it does not create a public website.

## Give visitors a permanent university URL

For a stable arena, ask chair IT to route a university HTTPS hostname to the
application. If its reverse proxy runs on the same server, the target is
`http://127.0.0.1:8000`. If the gateway runs elsewhere, IT must provide an
approved path to the backend. Preserve the public `Host` header so EconBench's
same-origin request checks work, and retain the workspace authentication. Forward the HTTPS protocol and configure only the actual gateway addresses in Uvicorn’s `FORWARDED_ALLOW_IPS`, so remote personal keys are accepted only over verified HTTPS.

A useful request to IT is:

> Could you route an HTTPS hostname for EconBench to my Python web service on
> this server and provide a supported way to keep its single process running?
> It listens on local port 8000 and stores its experiment records in my account.

This can use infrastructure the chair already operates; whether a new hostname
is available is an institutional configuration question. There is no need to
purchase an external web-hosting subscription for this architecture.

### Public downloads behind Apache

If the university virtual host has a site-wide Basic Auth rule, add the
following block after that rule in the EconBench HTTPS virtual host. This
allows unauthenticated reads on the landing page, its assets, and the release
downloads. The workspace and API keep their existing authentication.

```apache
<LocationMatch "^/(?:site/landing\.(?:css|js)|downloads/(?:manifest\.json|EconBench-[A-Za-z0-9._+-]+\.(?:zip|tar\.gz))|favicon\.ico|robots\.txt|healthz)?$">
    AuthType None
    AuthMerging Off
    Require method GET HEAD
</LocationMatch>
```

Deploy the version with the public landing page and verify that the Apache
configuration passes `apachectl configtest` before reloading it. From a browser
without a session, `/` and `/downloads/manifest.json` should return HTTP 200,
while `/app/` and `/api/status` should still require authentication. Publish the
tested archives using the [download publishing instructions](desktop.md#offering-downloads-on-the-website).

## Give visitors a temporary free demo URL

If chair policy permits a tunnel, install the official
[`cloudflared` binary](https://developers.cloudflare.com/tunnel/downloads/)
for the server's architecture in a user-writable directory. In another session
on the same server, while EconBench is running:

```sh
cloudflared tunnel --url http://127.0.0.1:8000
```

[Cloudflare Quick Tunnels](https://developers.cloudflare.com/tunnel/get-started/quick-tunnels/)
provide a temporary `https://…trycloudflare.com` URL without a Cloudflare
account or domain. Visitors use the existing EconBench workspace login, so they
do not need SSH accounts. Keep both processes running. This requires permitted
outbound connectivity to Cloudflare; it is not a way to override chair network
restrictions.

The hostname changes when a new Quick Tunnel starts, and there is no uptime
guarantee. It is useful for demonstrations, not a permanent research endpoint.
A [regular named tunnel](https://developers.cloudflare.com/tunnel/get-started/)
requires a Cloudflare account and a domain on Cloudflare for published
applications; an existing university HTTPS gateway is usually the simpler
institutional arrangement.

## If you prefer a free cloud host

[Render offers free Python web services](https://render.com/docs/free). Create
a **Free web service** manually from the repository, without a persistent disk,
using the build/start commands from `render.yaml` and the same authentication
environment variables. Set `ECONBENCH_DATA_DIR` to a writable directory such as
`/tmp/econbench`. **The repository's existing `render.yaml` is the paid,
persistent profile; do not deploy that Blueprint expecting a free service.**

A free Render service sleeps after 15 minutes without inbound traffic. Its
local database and audit files are lost on spin-down, restart or redeployment.
It also has usage limits and can suspend unusually high outbound API traffic.
Use it for short trials and download the JSON/CSV evidence before leaving. The
current SQLite/file-based storage does not become durable by selecting a free
cloud plan. Long experiments and retained research records fit the chair server
better.

Hugging Face's [current Spaces documentation](https://huggingface.co/docs/hub/spaces-overview)
says new Docker/Gradio compute Spaces require a paid plan. Its free static
Spaces cannot run this existing Python backend, so that is not presented as a
zero-cost deployment option here.

Hosting and inference are separate. Model API usage can still incur charges;
a chair-provided model endpoint or a suitable locally hosted model can remove
external per-call API charges, subject to the chair's available hardware and
model access.
