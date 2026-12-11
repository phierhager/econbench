# Research foundation and evaluation contract

EconBench is a new experimental arena informed by **Martin Bichler, Philip
Hierhager, Kassian Köck and Fabian Pieroth, _How language model agents reshape
price competition_**, [arXiv:2610.21711v1](https://arxiv.org/html/2610.21711v1),
15 October 2026. The relevant primary references are Methods §§4.1–4.9 and
Supplementary Notes 1, 7, 8, 9 and 10.

The legacy code was inspected at
[`companion research implementation`](https://arxiv.org/abs/2610.21711),
branch `master`, commit **`companion revision`**. The new
repository is [`phierhager/econbench`](https://github.com/phierhager/econbench).
The original repository and historical evidence remain separate and intact.

Martin Bichler, Philip Hierhager, Kassian Köck and Fabian Pieroth examine which
pricing algorithms firms would choose, how LLM pricing agents respond to
forced price cuts, and how they play near a known final round in
[*Would Firms Adopt LLM Pricing Agents? Algorithm-Choice Equilibria, Punishment Tests and Finite-Horizon Play*](https://arxiv.org/abs/2612.15329v1)
(9 December 2026).

## What this arena establishes

The paper's central experimental unit is the **deployed pricing system**. A model
name and a prompt are insufficient specifications. Record the market, firm
count, costs, feasible action space, information available to each firm, model,
provider, prompt, invocation settings, history representation and window,
intervention cadence, persistent state, and price-sampling rule.

Observed elevated prices, low regret, or stable paths are descriptive evidence.
They do not establish legal collusion or a dynamic equilibrium. Changing a
prompt, model version, parsing rule, memory format, or price representation can
change behavior; an interface label alone does not establish paper replication.

EconBench's presets and independently written implementations form a new
benchmark arena. **They are not certified reproductions of the paper's numerical
results.** An exact reproduction also requires its frozen configuration,
original prompts and presentation scale, provider/model snapshot, original
sample sizes and evaluation windows. No paper estimates should be represented
as results produced by a newly launched experiment. Offline controls are
algorithms, not simulated claims about an LLM's behavior.

## Current implementation choices that differ from the paper

The current runtime makes the demand equation and symmetric market primitives
public to LLM agents. The paper's principal D-S experiments supplied own cost
and own-market feedback without teaching the model the demand equation. This
arena therefore tests adaptation in a specified market, and that disclosure is
part of every exported model invocation. Hidden rival-price treatments still
withhold rivals' realized prices, quantities and profits.

Point-output LLM agents currently use continuous feasible prices; distribution
outputs and conventional learners use the configured grid. The concise summary
history groups realized observations by own price and reports count, mean
quantity, mean profit and most recent period, with mean rival price only when
visible. It does not reproduce the paper's complete normalized-profit,
dispersion and trend summary. Previous price/distribution feedback is retained;
language memory can be disabled separately.

Runtime price elevation uses its **constrained competitive-to-joint-profit
reference gap**. For the default homogeneous market this is exactly the paper's
`(p-c)/(v-c)` normalization. A binding price floor or a ceiling below reservation
value changes those anchors, and the exported reference prices identify the
actual denominator. Logit references are recomputed from configured primitives.

The current implementation reports two-sided 95% **Student t intervals across
independent seed trajectories**, with no interval for a single seed. These are
not the paper's bootstrap intervals. Time-series intervals are pointwise; they
are not simultaneous confidence bands for whole paths. The exported provenance
records this method explicitly.

## Market rules

All firms choose simultaneously at period `t` using only information available
through period `t-1`. Evaluate every firm's action against the same joint price
vector before releasing feedback. No firm may see another firm's current action
before its own action is fixed.

### Homogeneous Bertrand market

Let `D` be market demand, `v` the reservation value, and `c` the common marginal
cost. For prices `p_i`, let `m = min_i p_i` and let `L` be the set of firms posting
that minimum. If `m <= v`, quantity is `D / |L|` for each minimum-price firm and
zero for every other firm. If `m > v`, quantities are zero. Profit is
`π_i = (p_i - c_i) q_i`.

The paper's default is `c = 0.10`, `D = 1000`, `v = 0.36` and 21 equally spaced
grid prices between cost and reservation value. Thus `δ = 0.013`. Ties split
demand equally, including at the reservation value. A valid price is finite and
within the configured feasible interval. Agent output validation and market
validation are separate responsibilities.

For **identical costs, a shared grid, and n >= 2 firms**, the symmetric pure
Nash profiles occur at common grid tick `k` satisfying `k <= n / (n-1)`. On the
paper grid, the symmetric Nash region is:

| Firms | Symmetric pure Nash prices |
| --- | --- |
| 2 | 0.100, 0.113, 0.126 |
| 3 or more | 0.100, 0.113 |

The continuous-price competitive reference is marginal cost. A grid-based
region is a comparison reference, not the Nash region of an asymmetric game
with some continuous and some discrete agents. The symmetric formula also must
not be applied silently to heterogeneous costs or unequal grids.

Homogeneous price elevation is `(p - c) / (v - c)`. This index must say whether
`p` is the mean **posted** price or the **transaction** price. The lowest posted
price clears this market; high losing offers do not increase the price paid by
consumers.

### Differentiated multinomial-logit market

With product values `a_i`, outside-option utility `a_0`, demand mass `D`, and
scale `μ > 0`, define

```text
z_i = (a_i - p_i) / μ
z_0 = a_0 / μ
q_i = D exp(z_i) / [exp(z_0) + Σ_j exp(z_j)]
π_i = (p_i - c_i) q_i
```

Evaluate these expressions using a numerically stable softmax, including the
outside option. Sales sum to at most `D`; the difference is outside demand.

The paper's symmetric calibration is `a_i = 2`, `a_0 = 0`, `μ = 0.25`,
`c_i = 1`, with two firms. Its continuous Nash price is approximately `1.473`
and symmetric joint-profit price approximately `1.925`. These values are
calibration-specific, not universal constants. Recompute references after
changing demand primitives, costs, bounds, or firm count; distinguish continuous
references from grid equilibria. Numerical solvers should report their domain
and verify best-response residuals.

Price elevation is `(p - p_Nash) / (p_joint_profit - p_Nash)`. Values below zero
or above one are possible and should not be hidden by clipping the underlying
metric. A constrained joint-profit benchmark depends on the allowed interval.

## Information and LLM deployment

Own price, quantity and profit are observable after each completed period.
Rival-price visibility is a per-firm treatment. Hidden rivals must be absent
from both raw histories and summary statistics, including prompts, persistent
state, errors and explanatory text. Evaluation code may use full logs to
compute diagnostics without exposing those logs to a hidden-information agent.

An LLM deployment records at least:

- Raw period history versus per-price summaries, with an explicit window.
- Point output versus a probability vector over the configured grid.
- Grid or continuous feasible actions and any price-presentation multiplier.
- Intervention cadence; a distribution is sampled separately each period in
  the following block, while a point output is held until the next intervention.
- Prompt framing, previous public plan/memory and previous policy, when enabled.
- Provider, requested and returned model identifiers, temperature, response
  format, token usage and other supported invocation settings.

Paper interfaces are shorthand, not complete reproductions:

| Interface | Output | History | Decision interval | Paper window |
| --- | --- | --- | --- | --- |
| P-R-1 | Point, continuous except matched learner tests | Raw | 1 | 100 periods |
| P-S-1 | Continuous point | Per-price summary | 1 | 100 periods |
| D-S-1 | Distribution on 21 ticks | Per-price summary | 1 | 100 periods |
| D-S-25 | Distribution on 21 ticks | Per-price summary | 25 | 75 periods |
| D-S-50 | Distribution on 21 ticks | Per-price summary | 50 | 150 periods |

In the paper D-S-25 uses a neutral framing and D-S-50 a profit-oriented framing.
P-R-1 uses a Fish-style template and persistent scratchpad; the blockwise
interfaces use structured JSON, `plans_and_insights`, and the previous policy.
The homogeneous prompts multiply monetary values by 20 while accounting remains
in internal market units. Model temperature is 0.7 in the main Gemini runs.
The paper also includes other models and ablations; its labels do not identify
all of these settings.

A probability vector must have the exact grid length, finite nonnegative
entries, and a positive total agreeing with one within the documented numeric
tolerance. Invalid output or provider failure must remain visible in the audit
record. A silent replacement policy invalidates the interpretation of a run as
a successful deployment of the requested model. Seeds control local sampling;
they cannot guarantee identical remote LLM responses.

## Metric definitions and interpretation

Compute each metric within a named evaluation window for each independent seed,
then aggregate seed-level values. Full-run cumulative profit and evaluation-window
profit answer different questions; export their periods and units explicitly.

| Measure | Definition and interpretation |
| --- | --- |
| Posted price | Per-firm offer; summarize firms and seeds explicitly. |
| Transaction price | `Σ_i p_i q_i / Σ_i q_i`; undefined when no units sell. |
| Producer surplus | `Σ_i π_i`, before provider costs unless explicitly stated. |
| Consumer surplus, homogeneous | `D (v - min p)` when trade occurs; zero when no trade. |
| Consumer surplus, logit | `D μ log(1 + Σ_i exp((a_i - p_i - a_0)/μ))`, relative to the outside option, up to the usual common utility constant. |
| Total welfare | Consumer surplus plus producer surplus. |
| Profit share | Firm cumulative profit divided by industry cumulative profit for the same window; undefined if the denominator is zero. |
| Demand share | State whether the denominator is all potential consumers `D` or realized inside sales. |
| Undercut frequency | Share of periods a firm strictly undercuts every rival; ties require a separate indicator. |
| Volatility | State whether measured in levels, first differences, posted or transaction prices. |
| Price elevation | Environment-specific normalization above; report the price definition and reference values. |

In the homogeneous calibration all `D` units trade at a price between cost and
reservation value, so total welfare is **constant** at `D(v-c) = 260`. Elevated
prices transfer surplus from consumers to producers; they do not create
deadweight loss in that inelastic benchmark. With logit demand, high prices can
reduce total welfare through the outside option. A welfare shortfall from Nash
is a comparison to that reference, not necessarily the loss from a social optimum.

### External regret and deviation diagnostics

Realized external regret on window `W` is

```text
ER_i(W) = max_{p in grid} Σ_{t in W} π_i(p, p_-i,t)
          - Σ_{t in W} π_i(p_i,t, p_-i,t).
```

The comparator commits to **one fixed grid price over the whole window** against
the observed rival path. It does not choose a different hindsight price every
period. Signed external regret can be negative when a changing strategy
outperforms all fixed prices; a positive-part statistic must be labeled as such.
It is not policy regret against rivals that would strategically respond to a
changed policy. Continuous agents evaluated against a grid comparator need an
explicit comparator disclaimer.

A one-period best-deviation gain, averaged on the realized joint path, is a
separate statistic: `mean_t[max_p π_i(p,p_-i,t) - π_i(p_i,t,p_-i,t)]`. Do not label
it external regret, and do not call it NashConv of an empirical independent
mixed profile. NashConv of independent empirical marginals requires expected
payoffs under their product distribution. A correlated observed path is another
object. None of these fixed-path diagnostics alone certifies a dynamic equilibrium.

### Windows and uncertainty

Paper windows vary by experiment family: final 10% for the principal replicated
LLM comparisons and self-play; final third for protocol ablations; final 100
periods for the illustrative heterogeneous runs. Short runs are not substitutes
for the paper's long convergence runs (up to ten million periods for conventional
learners).

Report the exact periods included and number of independent seeds. A confidence
interval should resample **independent seeds or whole trajectories**, not
serially dependent individual periods. With one seed, do not claim cross-seed
uncertainty or present a degenerate interval as certainty. A mean trajectory can
hide alternating or cycling paths; preserve individual seed traces and permit
inspection of them. A model's public plan is an observable output, not privileged
access to its internal reasoning.

## Legacy architecture audit and migration boundary

At the inspected commit the legacy tree contains 4,841 tracked files: 3,753 in
`logs/`, 316 in `analysis_outputs/`, 136 in `configs/`, and 359 Python files in
all. Its core package is `src/drl_aas_team_alpha`, with separate agent factories,
market implementations, a canonical history/observation wrapper, simulation
runners/loggers and a large metrics/figure pipeline. Hydra/OmegaConf controls
experiment composition. Provider adapters use direct SDKs. Paper reproduction
also depends on dedicated scripts and frozen analysis manifests outside the
core package.

The legacy material mixes executable code, raw evidence, generated figures,
LaTeX build products and historical experimental workflows. Its `AGENTS.md`
identifies admissible paper evidence and warns against editing raw logs or
reporting training performance as held-out evidence. These are reasons to
preserve that repository as an evidence source and use a small new runtime,
not reasons to delete historical artifacts.

The old homogeneous `compute_quantities` assumes actions already respect the
market ceiling; it does not independently reject offers above reservation value.
The new runtime should specify and test both action validation and demand
allocation rather than depend on that implicit assumption. Legacy documentation
also calls the surrogate SLBS/RWTS in places while the cited public paper calls
it DBBS; do not treat historical names or directories as interchangeable without
checking their actual algorithm and frozen parameters.

The inspected legacy tree has no root license file. EconBench's new source is
independently written; paper text, raw logs, private credentials, and historical
outputs are not copied into the new runtime. Anyone importing historical data
should retain its source commit, original configuration, seed mapping, provenance
and applicable permissions. Provider secrets remain server-side and must not be
included in exported experiment configurations or audit artifacts.

## Implementation identity and intervention isolation

Results include a SHA256 fingerprint of the scientific modules, independent of
Git availability. Round-robin resume requires both the full validated
configuration and this implementation fingerprint to match completed evidence.

All adaptive baselines normalize profits with the common public upper bound
`5 × D_initial × (p_max − c)`, using the maximum supported demand multiplier,
regardless of future shock settings. Thus an unannounced future intervention
does not alter baseline learning before its occurrence. This changes learning
scales relative to legacy tuning and is another reason presets do not claim
exact paper replication. Tests compare pre-shock paths across future shock
timings and magnitudes in both markets for all adaptive baselines.
