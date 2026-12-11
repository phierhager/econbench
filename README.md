# EconBench

An experiment arena for evaluating **deployed LLM pricing systems** against one another and against learning algorithms. Start with the web UI: define a market, configure each firm's deployment, run independent seeds, inspect price and welfare paths, and export the evidence.

Built on the deployment-interface questions in [*How language model agents reshape price competition*](https://arxiv.org/abs/2610.21711). This is an independently written replacement for [`companion research implementation`](https://arxiv.org/abs/2610.21711), not a claim to reproduce its published estimates. The original research code, logs and paper remain in that repository. See [research foundation](docs/research-foundation.md) for provenance and precise differences.

## Desktop programs

Download EconBench for **Windows, macOS or Linux** from the landing page of a
hosted EconBench site, or from this repository's GitHub Releases. Each program
contains the engine and the same interface as the web workspace, in a native
window, and stores experiments on your computer. Builds are created and tested
end to end on each operating system in CI. See
[desktop programs and downloads](docs/desktop.md) for building, testing,
releasing, publishing on your site, and the desktop security model.

For follow-up research on algorithm adoption, responses to price cuts, and
play near a known final round, see [*Would Firms Adopt LLM Pricing Agents? Algorithm-Choice Equilibria, Punishment Tests and Finite-Horizon Play*](https://arxiv.org/abs/2612.15329v1).

## Start the arena

Python 3.11 or newer:

```sh
git clone https://github.com/phierhager/econbench.git
cd econbench
python -m venv .venv
source .venv/bin/activate
pip install -e '.[dev]'
econbench serve
```

Open **http://127.0.0.1:8000** for the public landing page and downloads, or **http://127.0.0.1:8000/app/** for the workspace. There is no JavaScript build step. Alternatively, `uv sync --extra dev` installs from the committed lockfile, then `uv run econbench serve`.

The opening calibration is an actual, deterministic Exp3 × UCB simulation, clearly labeled as a baseline. The workspace lets you create LLM or baseline experiments. It never presents synthetic actions as a model run.

## Internet access

For **no additional hosting subscription**, use an existing Linux server at your chair. A regular SSH account can install and run the app without root or Docker; a university HTTPS gateway can give it a permanent web address. A permitted Cloudflare Quick Tunnel can provide a temporary demo URL. See the [SSH server and free hosting guide](docs/self-hosting.md).

Render also offers a free Python tier, but local experiments are lost when that tier sleeps or restarts. The included `render.yaml` instead configures a **paid** service and persistent disk; it is an optional managed-hosting route, not a free deployment. See [Render setup](docs/hosting.md). GitHub Pages alone cannot execute this Python backend. Model API costs are separate from hosting costs.

## Deployments and markets

Each firm can use OpenAI, Anthropic Claude, Google Gemini, an OpenAI-compatible endpoint, Ollama, Exp3, UCB1, full-information external regret matching, independent tabular Q-learning, fixed pricing, undercut-last, or random pricing. LLM controls include model, objective prompt, temperature, point/distribution output, raw/summary history, memory window, decision interval, rival-price visibility, and persistent operational memory. Point outputs can use continuous prices; distributions and baseline learners use the configured grid (fixed pricing may also be continuous).

The P-R-1 and D-S-25 presets are **paper-inspired interface presets**. Unlike the paper, the new harness discloses the market primitives and demand equation to the model. History summaries, prompts, model snapshots, price presentation and scratchpad semantics differ. Exact replication requires the original frozen configurations and protocol.

Markets share common costs, product quality and a common action interval, with two to six firms:

- **Homogeneous Bertrand:** the cheapest offer wins inelastic demand, exact equal-price ties split demand, and consumers refuse prices above reservation value. Default cost 0.10, reservation price 0.36, demand 1,000, 21 grid ticks.
- **Differentiated logit:** stable multinomial-logit shares include an outside option; consumer surplus uses the log-sum formula relative to that option. The UI calibration uses cost 1, quality 2, scale 0.25, outside utility 0 and prices 1–2.5.
- **Demand intervention:** a configured period changes the demand mass by a multiplier. This is a transparent scale shock, not a calibrated model of a real industry.

All adaptive baselines normalize profit with the common bound `5 × initial demand × (price ceiling − cost)`, independent of configured future shocks. Five is the maximum supported demand multiplier. This prevents future interventions from changing learning before they occur.

Decisions are simultaneous. Agents receive only completed-period own prices, quantities and profits, plus past rival prices when enabled. Rival profits, quantities and evaluation-only welfare measures are withheld. Full-information regret matching and undercut-last require visible rivals. All experiments explicitly disclose the market primitives; future demand shock settings are withheld from LLM prompts.

## Evaluate outcomes

Full-run and final-window results include posted prices, quantity-weighted transaction prices, price elevation, consumer and producer surplus, total welfare, realized-sales HHI, temporal price-level volatility, per-firm profits/shares, undercut frequency, and signed fixed-grid external regret. The UI compares saved runs and plots price, profit, surplus and regret trajectories. JSON retains all seeds, settings, benchmarks and model-call records; CSV contains firm-period observations; the Markdown report summarizes the evaluation.

References are recomputed for each configuration. The continuous symmetric logit Nash and joint-profit references differ from finite-grid pure Nash candidates. Homogeneous default two-firm grid Nash prices are 0.100, 0.113 and 0.126. Mixed grid/continuous deployments do not inherit the homogeneous-grid equilibrium claim.

Intervals are **95% Student t intervals across independent seed-level summaries**, with contributing sample sizes. One seed has no between-seed interval. Pointwise trajectory intervals are not simultaneous confidence bands. Transaction-price summaries weight actual quantities within each seed; undefined ratios remain null. Price elevation is not clipped. Reported producer profit is before model API costs.

Elevated prices describe a price regime, not a legal collusion finding. Fixed-grid external regret conditions on realized rival paths; it is not policy regret, swap regret, NashConv, or proof of a dynamic equilibrium. Inelastic homogeneous demand has constant total welfare while trade occurs: higher prices transfer surplus to producers. Logit demand can change both welfare and participation. HHI here describes simulated inside sales, not a legally defined relevant market.

## Connect a model

Open **Models & API keys** in the UI and attach your own **OpenAI, Anthropic Claude or Google Gemini developer key**. Personal keys are held in server memory, expire for new runs after one hour, and are excluded from saved studies and audit exports. The connection form requires HTTPS or a local SSH-forwarded address. Connecting makes no paid call. The study review identifies whose account will be billed and shows the number of planned calls.

New experiments belong to the browser that launched them. Other browser sessions cannot inspect or cancel them. Export important results before clearing cookies. **Forget key** also requests cancellation of your runs using it; an already transmitted provider request can still finish. You must trust the server operator, who controls its memory. See [personal-key security and workspace behavior](docs/personal-api-keys.md) for the exact scope and limits.

For CLI runs, or an explicitly shared server connection, set credentials in the server environment using [.env.example](.env.example). The web API uses shared credentials only when the operator opts in with `ECONBENCH_ALLOW_SERVER_KEYS=true`. No personal-key failure falls back to them. The application does not automatically load `.env` files.

| Provider | Operator environment settings |
| --- | --- |
| OpenAI | `OPENAI_API_KEY` |
| Anthropic Claude | `ANTHROPIC_API_KEY` |
| Google Gemini | `GEMINI_API_KEY` (or `GOOGLE_API_KEY`) |
| OpenAI-compatible | `OPENAI_COMPATIBLE_API_KEY`, `OPENAI_COMPATIBLE_BASE_URL` |
| Ollama | `OLLAMA_BASE_URL` (default `http://localhost:11434`) |

Select a model identifier supported by that endpoint. OpenAI uses Responses JSON schema, compatible endpoints use Chat Completions JSON schema, Anthropic uses native JSON outputs, Gemini uses native JSON-schema responses, and Ollama uses JSON schema. Providers/models must support the submitted schema and temperature. Configuration readiness does not establish model access; the first call performs the real validation. The UI shows expected call count before execution. No live provider calls are made by the tests.

Invalid distributions, incomplete responses, unsupported parameters and request failures fail the experiment. There are no silent fallback actions or hidden SDK retries. An in-flight request has a 90-second timeout; cancellation takes effect after it returns. A remote request may already incur provider charges. Environment seeds reproduce local sampling conditional on model responses, not remote model generation. Completed JSON includes prompts, operational memory, structured outputs, requested/returned model IDs when provided, usage and latency. Provider charges are not estimated from guessed prices.

## Reproduce and benchmark

```sh
econbench run examples/baseline.json --output result.json
econbench run examples/logit.json --output logit-result.json
econbench benchmark examples/tournament.json --output benchmark-results
python -m pytest -q
```

The benchmark command runs every unordered contender pairing, including self-play unless disabled, with the same market and seeds. It resumes only completed results with matching configurations and scientific implementation fingerprints. Results stay per matchup; no leaderboard combines incomparable markets or silently treats profit as a regulatory quality score.

## Architecture and operation

The runtime has a small Python package, static HTML/CSS/JavaScript UI, and SQLite job registry. `schema.py` validates specifications, `markets.py` clears markets and computes references, `agents.py` handles policies and model calls, `engine.py` runs simultaneous periods, `metrics.py` evaluates outcomes, and `api.py` serves the workspace and exports. Tests cover market identities, counterfactual consistency, information boundaries, learning updates, structured-response parsing, seed independence, job persistence and export fidelity.

Run one server process. Two jobs execute concurrently; up to eight can be active or queued. Runs are bounded at 300,000 firm-periods and 10,000 model calls; the API lists the latest 200 experiments. SQLite and completed JSON live in `.econbench/`, or `ECONBENCH_DATA_DIR`. Back up this directory for durable research records. Server restarts explicitly mark unfinished jobs interrupted; they are never labeled completed. Cancelled/failed jobs retain their configuration and status but do not publish partial trajectories or partial call audits as completed results. Batch matching operates at completed-matchup granularity.

The default service binds to loopback for a trusted operator. The hosting Blueprint enables a shared workspace password; optional `ECONBENCH_USERNAME`, `ECONBENCH_PASSWORD` and `ECONBENCH_REQUIRE_AUTH=true` configure the same gate on another host. For individual institutional accounts, place the service behind institutional SSO with process/container isolation and protected persistent storage. This repository does not provision multi-user identity, a production queue, arbitrary uploaded agent execution, external field data, or production pricing integrations. Audit exports contain your prompts and model outputs; treat them as research data.

For separate Basic-auth logins with different server-key permissions, run `python scripts/configure_accounts.py` and set `ECONBENCH_USERS_FILE` to the generated file. The default `researcher` login can use the server's `ANTHROPIC_API_KEY`; `guest` must attach its own key or use baselines. These permissions override the global shared-key switch. See [two-login setup](docs/self-hosting.md#two-logins-with-different-billing-permissions). New browser workspaces are scoped to the login and browser cookie; this does not add institutional identity management or synchronize results across browsers.

The committed lockfiles support dependency reproduction. Optional UI workflow tests use Node 22.22.2 or newer: `npm ci`, then `ECONBENCH_PYTHON=.venv/bin/python npm run test:ui`. They exercise DOM events against real baseline output with mocked HTTP responses. There is no Node dependency in the running app. Tests mock provider APIs; live provider and rendered browser verification are separate from mathematical, service and DOM tests.
