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

## Open it yourself through SSH

On **your laptop**, in a separate terminal:

```sh
ssh -N -L 127.0.0.1:8000:127.0.0.1:8000 YOUR_USER@CHAIR_HOST
```

Use your normal SSH alias instead of `YOUR_USER@CHAIR_HOST` if appropriate.
Open **http://127.0.0.1:8000** on your laptop and enter the workspace login.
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
