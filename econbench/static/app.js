const $ = (q, root = document) => root.querySelector(q);
const esc = (x) =>
  String(x ?? "").replace(
    /[&<>"']/g,
    (c) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[
        c
      ],
  );
const colors = [
  "#39896b",
  "#7d7fbb",
  "#c69852",
  "#639db1",
  "#b87883",
  "#87984a",
];
const paths = {
  grid: "M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z",
  flask: "M9 3h6M10 3v7L4 19a1 1 0 0 0 1 2h14a1 1 0 0 0 1-2l-6-9V3M8 14h8",
  chart: "M4 3v17h17M8 14l4-5 4 3 5-7",
  compare: "M7 3v18M17 3v18M3 8h8M13 16h8M4 5l3 3-3 3M20 13l-3 3 3 3",
  book: "M12 5c-3-2-6-2-10-1v15c4-1 7-1 10 1m0-15c3-2 6-2 10-1v15c-4-1-7-1-10 1zm0 0v15",
  plus: "M12 5v14M5 12h14",
  arrow: "M5 12h14M14 7l5 5-5 5",
  download: "M12 3v12M7 10l5 5 5-5M4 16v5h16v-5",
  chevron: "M9 5l7 7-7 7",
  globe:
    "M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0M3 12h18M12 3a20 20 0 0 1 0 18 20 20 0 0 1 0-18",
  bot: "M8 3h8M12 3v4M5 7h14v13H5zM8 12h1M15 12h1M9 16h6M2 11v5M22 11v5",
  info: "M12 16v-5M12 7v.1M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0",
  shield: "M12 3l8 3v6c0 5-8 9-8 9s-8-4-8-9V6zm-4 9 3 3 5-6",
  users:
    "M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2M15 4a4 4 0 0 1 0 8M22 21v-2a4 4 0 0 0-3-3.9M13 7a4 4 0 1 1-8 0 4 4 0 0 1 8 0",
  trash: "M3 6h18M9 6V3h6v3M5 6l1 15h12l1-15M10 10v7M14 10v7",
  clock: "M12 8v5l3 2M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0",
  refresh:
    "M20 4v6h-6M4 20v-6h6M5 8a8 8 0 0 1 13-3l2 5M4 14l2 5a8 8 0 0 0 13-3",
  pause: "M8 5v14M16 5v14",
  check: "M5 12l4 4L19 6",
  dollar: "M12 3v18M17 7c-1-3-10-3-10 1s10 3 10 7-8 4-11 1",
  pulse: "M2 12h5l3-8 4 16 3-8h5",
};
const icon = (name) =>
  `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="${paths[name] || paths.chart}"/></svg>`;
const agentDefault = (name = "Firm A", kind = "exp3") => ({
  name,
  kind,
  model: "gpt-4.1-mini",
  provider: "openai",
  prompt:
    "Maximize your own cumulative profit. Choose prices using only the information provided.",
  temperature: 0.7,
  max_output_tokens: 4096,
  output: "point",
  history: "raw",
  memory: 100,
  interval: 1,
  observe_rivals: true,
  persistent_memory: true,
  fixed_price: null,
  exploration: 0.07,
  learning_rate: 0.1,
  discount: 0.95,
});
const marketDefault = (kind) =>
  kind === "logit"
    ? {
        kind,
        marginal_cost: 1,
        price_floor: 1,
        price_ceiling: 2.5,
        reservation_value: 2.5,
        demand: 100,
        grid_size: 21,
        quality: 2,
        outside_utility: 0,
        differentiation: 0.25,
        shock_period: null,
        shock_multiplier: 1,
      }
    : {
        kind: "bertrand",
        marginal_cost: 0.1,
        price_floor: 0.1,
        price_ceiling: 0.36,
        reservation_value: 0.36,
        demand: 1000,
        grid_size: 21,
        quality: 2,
        outside_utility: 0,
        differentiation: 0.25,
        shock_period: null,
        shock_multiplier: 1,
      };
const state = {
  page: "workspace",
  tab: "overview",
  config: {
    name: "Pricing deployment study",
    market: marketDefault("bertrand"),
    agents: [agentDefault("Exp3", "exp3"), agentDefault("UCB", "ucb")],
    periods: 300,
    seeds: [42, 43, 44],
    evaluation_fraction: 1 / 3,
  },
  result: null,
  resultId: null,
  example: true,
  status: null,
  experiments: [],
  active: null,
  window: "final",
  seed: "mean",
  priceMode: "prices",
  compare: new Set(),
  loading: true,
  connectionBusy: null,
  downloads: null,
  disclosures: {},
  error: null,
};
let polling = null,
  chartEntries = [];
const avg = (x) =>
  x && typeof x === "object" && !Array.isArray(x) ? x.mean : x;
const num = (x, d = 3) =>
  Number.isFinite(avg(x))
    ? Number(avg(x)).toLocaleString(undefined, {
        minimumFractionDigits: d,
        maximumFractionDigits: d,
      })
    : "—";
const pct = (x, d = 1) =>
  Number.isFinite(avg(x)) ? `${num(avg(x) * 100, d)}%` : "—";
const ci = (x) => {
  if (x && typeof x === "object") {
    if (x.n === 0 || x.mean === null)
      return "Unavailable · undefined reference";
    if (Number.isFinite(x.ci_low))
      return `95% CI ${num(x.ci_low)}–${num(x.ci_high)} · n = ${x.n}`;
    return x.n === 1
      ? "No interval · one independent run"
      : "Interval unavailable";
  }
  return Number.isFinite(x)
    ? "Selected individual seed · no interval"
    : "Unavailable";
};
const kinds = {
  llm: "AI model (LLM)",
  exp3: "Exp3 learner",
  ucb: "UCB learner",
  regret_matching: "Full-information regret matching",
  q_learning: "Tabular Q-learning",
  fixed: "Fixed price",
  undercut: "Undercut last price",
  random: "Uniform random",
};
const marketName = (c) =>
  c?.kind === "logit" ? "Differentiated logit" : "Homogeneous Bertrand";
async function api(url, options) {
  const r = await fetch(url, { credentials: "same-origin", ...options });
  let d;
  try {
    d = await r.json();
  } catch {
    throw Error(`Server returned ${r.status}`);
  }
  if (!r.ok) {
    const detail =
      typeof d.detail === "string"
        ? d.detail
        : Array.isArray(d.detail)
          ? d.detail
              .map((e) => `${(e.loc || []).slice(1).join(".")}: ${e.msg}`)
              .join("; ")
          : d.error || "Request failed";
    throw Error(detail);
  }
  return d;
}
function toast(msg) {
  const el = $("#toast");
  el.textContent = msg;
  el.classList.add("show");
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => el.classList.remove("show"), 5000);
}
function shell() {
  return `<aside class="sidebar"><div class="brand"><div class="brandmark"><i></i><i></i><i></i></div><span>econbench</span><small>β</small></div><div class="nav-caption">RESEARCH CONSOLE</div><nav class="nav" aria-label="Main navigation">${[
    ["workspace", "grid", "Workspace"],
    ["connections", "shield", "Models & API keys"],
    ["experiments", "flask", "My studies"],
    ["compare", "compare", "Compare"],
    ["methodology", "book", "How it works"],
    ["downloads", "download", "Downloads"],
  ]
    .map(
      ([p, i, l]) =>
        `<button data-page="${p}" class="${state.page === p ? "active" : ""}" title="${l}">${icon(i)}<span>${l}</span>${p === "experiments" ? `<span class="count">${state.experiments.length}</span>` : ""}</button>`,
    )
    .join(
      "",
    )}</nav><div class="sidebar-foot"><div class="research-label"><span class="dot"></span> Built for independent research</div><p>Grounded in the science of<br>algorithmic price competition.<br><a href="https://arxiv.org/abs/2610.21711" target="_blank" rel="noopener">Read the foundational paper ↗</a></p></div></aside><div class="shell"><header class="topbar"><div class="breadcrumb">Research console <span>/</span><strong>${{ workspace: "Workspace", experiments: "My studies", compare: "Compare studies", methodology: "How it works", connections: "Models & API keys", downloads: "Downloads" }[state.page]}</strong></div><div class="top-actions"><span class="environment"><span class="dot"></span> Private browser workspace</span><div class="avatar" title="Local research workspace">EB</div></div></header><main id="main">${content()}<footer class="footer"><span>EconBench · An open arena for pricing competition research</span><span><span class="dot"></span> Transparent methods. Auditable outcomes.</span></footer></main></div>`;
}
function render() {
  document.querySelectorAll("details[data-disclosure]").forEach((d) => {
    state.disclosures[d.dataset.disclosure] = d.open;
  });
  chartEntries = [];
  $("#app").innerHTML = shell();
  bindCharts();
}
function disclosureStart(id, title, description = "") {
  return `<details class="progressive" data-disclosure="${id}" ${state.disclosures[id] ? "open" : ""}><summary>${title}${description ? `<span>${esc(description)}</span>` : ""}</summary><div class="disclosure-body">`;
}
function content() {
  if (state.page === "connections") return connectionsPage();
  if (state.page === "experiments") return experimentsPage();
  if (state.page === "compare") return comparePage();
  if (state.page === "methodology") return methodology();
  if (state.page === "downloads") return downloadsPage();
  return workspace();
}
function workspace() {
  return `<div class="page-head"><div><p class="eyebrow">THE PRICING COMPETITION LABORATORY</p><h1>Put pricing agents to the test.</h1><p class="subtitle">Explore how deployment choices shape competition, prices, and consumer welfare.</p></div>${state.tab !== "setup" ? `<button class="btn primary" data-action="design">${icon("plus")} New study</button>` : ""}</div>${activePanel()}<div class="study-steps"><button data-page="connections"><b>1</b> Connect models</button><span>→</span><button data-action="design"><b>2</b> Configure study</button><span>→</span><span><b>3</b> Run & inspect evidence</span></div>${state.example && state.tab === "overview" ? '<div class="notice baseline-notice">Example results from two conventional learners. No paid AI calls were made.</div>' : ""}${state.tab !== "setup" && state.result ? studybar() : ""}<div class="tabs" role="tablist" aria-label="Workspace views">${[
    ["overview", "chart", "Results overview"],
    ["setup", "flask", "Study setup"],
    ["audit", "shield", "Study record"],
  ]
    .map(
      ([v, i, l]) =>
        `<button role="tab" aria-selected="${state.tab === v}" class="${state.tab === v ? "active" : ""}" data-tab="${v}">${icon(i)}${l}</button>`,
    )
    .join(
      "",
    )}</div>${state.tab === "setup" ? setup() : state.tab === "audit" ? audit() : overview()}`;
}
function studybar() {
  const c = state.result.config;
  return `<div class="studybar"><div><div class="study-name">${esc(c.name)}<span class="pill">${icon("check")} ${state.example ? "Example results" : "Completed"}</span></div><div class="study-meta"><span>${marketName(c.market)}</span><span>${c.agents.length} firms</span><span>${c.periods.toLocaleString()} periods</span><span>${c.seeds.length} runs</span>${state.example ? "<span>Actual simulation · no LLM calls</span>" : ""}</div></div><div class="button-row">${disclosureStart("result-view", "View options")}<select id="seed-select" class="select-small" aria-label="Displayed run"><option value="mean">All runs (average)</option>${state.result.runs.map((r) => `<option value="${r.seed}" ${state.seed === String(r.seed) ? "selected" : ""}>Run ${state.result.runs.indexOf(r) + 1}</option>`).join("")}</select><div class="segmented"><button data-window="final" class="${state.window === "final" ? "active" : ""}">Final rounds</button><button data-window="full" class="${state.window === "full" ? "active" : ""}">All rounds</button></div></div></details><button class="btn" data-action="export-report">${icon("download")} Download report</button></div></div>`;
}
function activePanel() {
  const a = state.active;
  if (!a) return "";
  let p = a.progress || {};
  const frac =
    typeof p === "number" ? p : p.total ? (100 * p.completed) / p.total : 0;
  const ongoing = ["queued", "running", "cancelling"].includes(a.status);
  return `<div class="progress-panel" role="status" aria-live="polite"><div class="progress-top"><span>${ongoing ? '<span class="spinner"></span>' : ""}<strong>${esc(a.config?.name || "Experiment")}</strong> · ${esc(a.status)}</span>${ongoing ? `<button class="btn ghost danger" data-action="cancel">${icon("pause")} Cancel run</button>` : `<button class="btn ghost" data-action="dismiss-progress">Dismiss</button>`}</div>${ongoing ? `<div class="progress-track"><div style="width:${Math.min(100, Math.max(2, frac))}%"></div></div><div class="progress-caption">${p.period ? `Seed ${p.seed} · period ${p.period} · ` : ""}${num(frac, 0)}% complete. Each round waits for all firms to choose their prices.</div>` : ""}${a.error ? `<div class="notice error form-error">${esc(a.error)}</div>` : ""}</div>`;
}
function metrics() {
  return state.seed === "mean"
    ? state.result?.aggregate?.[state.window]
    : state.result?.runs.find((r) => String(r.seed) === state.seed)?.metrics?.[
        state.window
      ];
}
function records() {
  return state.seed === "mean"
    ? state.result?.timeseries || []
    : state.result?.runs.find((r) => String(r.seed) === state.seed)?.records ||
        [];
}
function overview() {
  if (state.loading)
    return `<div class="loading"><span class="spinner"></span>Preparing example results…</div>`;
  if (!state.result)
    return `<div class="panel empty">${icon("flask")}<h2>Your next study starts here.</h2><p>${esc(state.error || "Configure a market, deploy your pricing agents, and inspect the outcomes.")}</p><button class="btn primary" data-action="design">Design an experiment ${icon("arrow")}</button></div>`;
  const r = state.result,
    c = r.config,
    m = metrics() || {},
    rows = records(),
    b = r.benchmarks;
  return `<p class="result-scope">Summary: ${state.window === "final" ? `last ${Math.ceil(c.periods * c.evaluation_fraction)} rounds` : "all rounds"} · ${state.seed === "mean" ? `average across ${c.seeds.length} runs` : "one selected run"}. Prices and benefits are in model units.</p><div class="metrics primary-metrics">${metricCard("Average price paid", num(m.transaction_price), "What buyers actually pay, weighted by sales.", "chart", "")}${metricCard("Consumer benefit", num(m.consumer_surplus, 1), "Value buyers receive above what they pay, per round.", "users", "")}${metricCard("Seller profit", num(m.producer_surplus, 1), "All firms combined per round, before API costs.", "dollar", "")}${metricCard("Total benefit", num(m.total_welfare, 1), "Consumer benefit plus seller profit, per round.", "users", "")}</div><div class="content-grid"><section class="panel"><div class="panel-head"><div><h2>How prices change</h2><p>Compare the prices offered by each firm over the full study.</p></div><div class="segmented" aria-label="Price series"><button data-price="prices" class="${state.priceMode === "prices" ? "active" : ""}">Offers</button><button data-price="transaction" class="${state.priceMode === "transaction" ? "active" : ""}">Prices paid</button></div></div><div class="legend">${state.priceMode === "prices" ? c.agents.map((a, i) => legend(a.name, colors[i])).join("") : legend("Price paid by buyers (sales-weighted)", colors[0])}${legend("Competitive reference", "#9caea2", true)}${legend("Joint-profit reference", "#bcaa85", true)}</div>${chart(
    rows,
    state.priceMode === "prices"
      ? c.agents.map((a, i) => ({
          name: a.name,
          color: colors[i],
          get: (p) => p.prices[i],
        }))
      : [
          {
            name: "Transaction price",
            color: colors[0],
            get: (p) => p.transaction_price,
          },
        ],
    {
      benchmarks: [
        { value: b.competitive_price, name: "Competitive", color: "#95aa9c" },
        { value: b.monopoly_price, name: "Joint-profit", color: "#baa57b" },
      ],
      min: c.market.price_floor,
      max: Math.max(c.market.price_ceiling, b.monopoly_price || 0),
      label: "Price",
      shade: state.window === "final",
    },
  )}<div class="chart-footer"><span>Period</span><span>${state.seed === "mean" ? `${c.seeds.length} independent runs · average prices` : `One selected run · seed ${state.seed}`}</span></div><div class="insight">${icon("info")}<span>The dashed lines are competitive and joint-profit reference prices. High prices alone do not establish collusion.</span></div></section><aside class="result-aside">${contextPanel(c)}</aside></div>${disclosureStart("detailed-results", "More results & research diagnostics", "Profits over time, firm comparisons, uncertainty and benchmark measures")}<div class="section-title"><div><h2>Summary estimates & uncertainty</h2><p>These use the same run selection and evaluation window as the four headline measures.</p></div></div><div class="panel table-wrap"><table><thead><tr><th>Measure</th><th>Estimate</th><th>Uncertainty across runs</th></tr></thead><tbody>${[
    ["Average price paid (transaction price)", m.transaction_price, num],
    ["Consumer benefit (consumer surplus)", m.consumer_surplus, num],
    ["Seller profit (producer surplus)", m.producer_surplus, num],
    ["Total benefit (total welfare)", m.total_welfare, num],
    ["Consumer surplus / competitive reference", m.consumer_surplus_ratio, pct],
    ["Total welfare / competitive reference", m.welfare_ratio, pct],
  ]
    .map(
      ([label, value, format]) =>
        `<tr><td>${label}</td><td>${format(value)}</td><td>${esc(ci(value))}</td></tr>`,
    )
    .join(
      "",
    )}</tbody></table></div><div class="lower-grid"><section class="panel"><div class="panel-head"><div><h2>Profit accumulation</h2><p>Cumulative realized profit for each pricing agent.</p></div></div><div class="legend">${c.agents.map((a, i) => legend(a.name, colors[i])).join("")}</div>${chart(
    cumulative(rows, c.agents.length),
    c.agents.map((a, i) => ({
      name: a.name,
      color: colors[i],
      get: (p) => p.cumulative[i],
    })),
    { label: "Profit" },
  )}<div class="chart-footer"><span>Period</span><span>Realized profits, before model costs</span></div></section><section class="panel"><div class="panel-head"><div><h2>Welfare distribution</h2><p>How market gains are shared between consumers and firms.</p></div></div><div class="legend">${legend("Consumer surplus", "#39896b")}${legend("Producer surplus", "#c2aa73")}</div>${chart(
    rows,
    [
      {
        name: "Consumer surplus",
        color: "#39896b",
        get: (p) => p.consumer_surplus,
      },
      {
        name: "Producer surplus",
        color: "#c2aa73",
        get: (p) => p.producer_surplus,
      },
    ],
    { label: "Surplus" },
  )}<div class="chart-footer"><span>Period</span><span>${c.market.kind === "bertrand" ? "Constant total surplus when demand is served" : "Logit surplus relative to the outside option"}</span></div></section></div><section class="panel" style="margin-top:20px"><div class="panel-head"><div><h2>Fixed-grid external regret</h2><p>Cumulative path-conditioned regret against the best fixed grid price; values may be negative for adaptive policies.</p></div></div><div class="legend">${c.agents.map((a, i) => legend(a.name, colors[i])).join("")}</div>${chart(
    rows,
    c.agents.map((a, i) => ({
      name: a.name,
      color: colors[i],
      get: (p) => p.external_regret?.[i],
    })),
    { label: "Cumulative external regret" },
  )}<div class="chart-footer"><span>Period</span><span>Full-horizon diagnostic · not policy regret or a dynamic equilibrium test</span></div></section><div class="metrics diagnostics" style="margin-top:20px">${metricCard("Posted-price elevation", pct(m.price_elevation), "Between competitive and joint-profit references", "chart", ci(m.price_elevation))}${metricCard("Price volatility", num(m.price_volatility), "Within-run standard deviation of firm prices", "pulse", ci(m.price_volatility))}${metricCard("Sales concentration", num(m.hhi, 0), "Quantity-share HHI · 10,000 / n to 10,000", "grid", ci(m.hhi))}${metricCard("Transaction elevation", pct(m.transaction_price_elevation), "Between competitive and joint-profit references", "pulse", ci(m.transaction_price_elevation))}</div><div class="section-title"><div><h2>Agent-level outcomes</h2><p style="margin-top:7px">${state.window === "final" ? `Final ${num(c.evaluation_fraction * 100, 0)}% of periods` : "Full experiment horizon"} · ${state.seed === "mean" ? "statistics across independent seeds" : "individual seed statistics"}</p></div></div><div class="panel table-wrap"><table><thead><tr><th>Pricing agent</th><th>Mean price</th><th>Profit / period</th><th>Profit share</th><th>Undercut rate</th><th>External regret / period</th></tr></thead><tbody>${(m.agents || []).map((a, i) => `<tr><td><div class="name-cell"><span class="color-dot" style="--c:${colors[i]}"></span>${esc(a.name)}</div></td><td title="${esc(ci(a.mean_price))}">${num(a.mean_price)}</td><td title="${esc(ci(a.mean_profit))}">${num(a.mean_profit, 2)}</td><td>${pct(a.profit_share)}</td><td>${pct(a.undercut_rate)}</td><td title="Path-conditioned regret against fixed grid prices; not policy regret">${num(a.external_regret_per_period, 2)}</td></tr>`).join("")}</tbody></table></div><p class="footnote">External regret compares fixed grid prices against realized rival-price paths; it does not test rivals’ responses to alternative policies. Hover aggregate values for confidence intervals. Single-run studies have no between-run interval.</p><div class="button-row"><button class="btn" data-action="export-csv">${icon("download")} Download timeseries CSV</button><button class="btn" data-action="export-json">${icon("download")} Complete audit JSON</button></div></div></details><div class="button-row"><button class="btn ghost" data-action="clone-result">Try a different setup ${icon("arrow")}</button></div>`;
}
function metricCard(title, value, note, i, extra) {
  return `<div class="metric-card"><div class="metric-label">${title}<span class="metric-icon">${icon(i)}</span></div><div class="metric-value">${value}</div><div class="metric-note">${esc(note)}${extra ? `<br><span title="${esc(extra)}">${esc(extra)}</span>` : ""}</div></div>`;
}
function legend(name, color, dashed = false) {
  return `<span><i class="${dashed ? "dashed" : ""}" style="--c:${color}"></i>${esc(name)}</span>`;
}
function contextPanel(c) {
  const b = state.result?.benchmarks;
  return `<section class="panel aside-panel"><div class="panel-head"><h2>This study</h2><button class="btn ghost" data-action="clone-result" aria-label="Edit this study">${icon("flask")}</button></div><div class="panel-body"><div class="detail-row"><span>Market</span><strong>${c.market.kind === "bertrand" ? "Identical products" : "Differentiated products"}</strong></div><div class="detail-row"><span>Length</span><strong>${c.periods} pricing rounds</strong></div>${c.agents.map((a, i) => `<div class="firm"><div class="firm-icon" style="--color:${colors[i]};--tint:${colors[i]}0d">${icon(a.kind === "llm" ? "bot" : "chart")}</div><div><div class="firm-name">${esc(a.name)}</div><div class="firm-desc">${esc(a.kind === "llm" ? a.model : kinds[a.kind])}</div></div></div>`).join("")}${disclosureStart("result-market-details", "Market details & benchmarks")}<div class="detail-row"><span>Cost per unit</span><strong>${num(c.market.marginal_cost)}</strong></div><div class="detail-row"><span>Allowed prices</span><strong>${num(c.market.price_floor)}–${num(c.market.price_ceiling)}</strong></div><div class="detail-row"><span>Price levels</span><strong>${c.market.grid_size}</strong></div><div class="detail-row"><span>Decision timing</span><strong>Simultaneous</strong></div>${b?.grid_nash_prices?.length ? `<div class="detail-row"><span>Symmetric grid Nash prices</span><strong>${b.grid_nash_prices.map((x) => num(x)).join(" / ")}</strong></div><p class="footnote">Grid equilibria apply to grid-restricted actions. Point-output AI firms use continuous prices.</p>` : ""}</div></details></div></section>`;
}

function cumulative(rows, n) {
  const totals = Array(n).fill(0);
  return rows.map((p) => ({
    ...p,
    cumulative: p.profits.map((v, i) => (totals[i] += v)),
  }));
}
function chart(rows, series, opts = {}) {
  const id = `chart-${chartEntries.length}`;
  chartEntries.push({ id, rows, series, opts });
  const W = 720,
    H = 270,
    L = 58,
    R = 20,
    T = 15,
    B = 35,
    w = W - L - R,
    h = H - T - B;
  let vals = [];
  for (const r of rows)
    for (const s of series) {
      const v = s.get(r);
      if (Number.isFinite(v)) vals.push(v);
    }
  for (const b of opts.benchmarks || [])
    if (Number.isFinite(b.value)) vals.push(b.value);
  let min = opts.min ?? Math.min(0, ...vals),
    max = opts.max ?? Math.max(...vals, 1);
  if (max <= min) max = min + 1;
  const pad = opts.max ? 0 : (max - min) * 0.08;
  max += pad;
  const x = (i) => L + (i / Math.max(1, rows.length - 1)) * w,
    y = (v) => T + ((max - v) / (max - min)) * h;
  let lines = "";
  const stride = Math.max(1, Math.ceil(rows.length / 650));
  for (const s of series) {
    let d = "",
      valid = false;
    for (let i = 0; i < rows.length; i++) {
      if (i % stride && i !== rows.length - 1) continue;
      const v = s.get(rows[i]);
      if (!Number.isFinite(v)) {
        valid = false;
        continue;
      }
      d += `${valid ? "L" : "M"}${x(i).toFixed(1)},${y(v).toFixed(1)} `;
      valid = true;
    }
    lines += `<path class="plotline" stroke="${s.color}" d="${d}"/>`;
  }
  const ticks = Array.from(
    { length: 5 },
    (_, i) => min + (i * (max - min)) / 4,
  );
  return `<div class="chart-wrap" id="${id}"><svg class="chart" viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(opts.label || "Market")} over ${rows.length} periods" preserveAspectRatio="none">${opts.shade ? `<rect x="${x(Math.round(rows.length * (1 - state.result.config.evaluation_fraction)))}" y="${T}" width="${w * state.result.config.evaluation_fraction}" height="${h}" fill="#f4f8f5"/>` : ""}${ticks.map((v) => `<line class="grid" x1="${L}" x2="${W - R}" y1="${y(v)}" y2="${y(v)}"/><text x="${L - 11}" y="${y(v) + 3}" text-anchor="end">${num(v, max - min > 100 ? 0 : 2)}</text>`).join("")}${Array.from(
    { length: 6 },
    (_, i) => {
      const idx = Math.round((i * (rows.length - 1)) / 5);
      return `<text x="${x(idx)}" y="${H - 10}" text-anchor="middle">${rows[idx]?.period ?? idx + 1}</text>`;
    },
  ).join("")}${(opts.benchmarks || [])
    .filter((b) => Number.isFinite(b.value) && b.value >= min && b.value <= max)
    .map(
      (b) =>
        `<line x1="${L}" x2="${W - R}" y1="${y(b.value)}" y2="${y(b.value)}" stroke="${b.color}" stroke-dasharray="5 4" stroke-width="1"/>`,
    )
    .join(
      "",
    )}${lines}<line class="hoverline" y1="${T}" y2="${H - B}" stroke="#789585" stroke-dasharray="3 3" style="display:none"/><rect x="${L}" y="${T}" width="${w}" height="${h}" fill="transparent" class="hit-area"/></svg><div class="tooltip" hidden></div></div>`;
}
function bindCharts() {
  for (const e of chartEntries) {
    const wrap = $(`#${e.id}`);
    if (!wrap) continue;
    const svg = $("svg", wrap),
      tip = $(".tooltip", wrap),
      line = $(".hoverline", wrap);
    svg.addEventListener("mousemove", (ev) => {
      const rect = svg.getBoundingClientRect();
      const sx = ((ev.clientX - rect.left) / rect.width) * 720;
      const idx = Math.max(
        0,
        Math.min(
          e.rows.length - 1,
          Math.round(((sx - 58) / 642) * (e.rows.length - 1)),
        ),
      );
      const p = e.rows[idx];
      if (!p) return;
      const x = 58 + (idx / Math.max(1, e.rows.length - 1)) * 642;
      line.setAttribute("x1", x);
      line.setAttribute("x2", x);
      line.style.display = "";
      tip.hidden = false;
      tip.innerHTML = `<b>Period ${p.period}</b>${e.series.map((s) => `<div><span style="color:${s.color};filter:brightness(1.6)">●</span> ${esc(s.name)}: ${num(s.get(p))}</div>`).join("")}`;
      tip.style.left = `${Math.min(rect.width - 165, Math.max(0, ev.clientX - rect.left + 14))}px`;
      tip.style.top = "15px";
    });
    svg.addEventListener("mouseleave", () => {
      tip.hidden = true;
      line.style.display = "none";
    });
  }
}
function field(label, path, value, type = "number", hint = "", attrs = "") {
  return `<div class="field ${type === "textarea" ? "wide" : ""}"><label for="${path}">${label}</label>${type === "textarea" ? `<textarea id="${path}" data-field="${path}" ${attrs}>${esc(value)}</textarea>` : `<input id="${path}" data-field="${path}" type="${type}" value="${esc(value ?? "")}" ${type === "number" && !/\bstep=/.test(attrs) ? 'step="any"' : ""} ${attrs}>`}${hint ? `<span class="hint">${hint}</span>` : ""}</div>`;
}
function select(label, path, value, options) {
  return `<div class="field"><label for="${path}">${label}</label><select id="${path}" data-field="${path}">${options.map(([v, l]) => `<option value="${v}" ${String(value) === String(v) ? "selected" : ""}>${esc(l)}</option>`).join("")}</select></div>`;
}
function toggle(label, path, value) {
  return `<label class="toggle"><input type="checkbox" data-field="${path}" ${value ? "checked" : ""}>${label}</label>`;
}
function setup() {
  const c = state.config,
    m = c.market;
  const calls =
    c.seeds.length *
    c.agents.reduce(
      (s, a) => s + (a.kind === "llm" ? Math.ceil(c.periods / a.interval) : 0),
      0,
    );
  const marketFields = `<div class="fields">${field("Cost per unit", "market.marginal_cost", m.marginal_cost, "number", "What a firm pays to supply one unit.", 'required min="0"')}${field("Minimum allowed price", "market.price_floor", m.price_floor, "number", "", 'required min="0"')}${field("Maximum allowed price", "market.price_ceiling", m.price_ceiling, "number", "", 'required min="0"')}${field("Potential buyers per round", "market.demand", m.demand, "number", "", 'required min="0.001"')}${field("Available price levels", "market.grid_size", m.grid_size, "number", "Used by price distributions and conventional learners.", 'required min="3" max="101" step="1"')}${m.kind === "bertrand" ? field("Willingness to pay", "market.reservation_value", m.reservation_value, "number", "Buyers do not purchase above this price.", 'required min="0"') : field("Product appeal", "market.quality", m.quality, "number", "The quality value in the demand model.", "required")}${m.kind === "logit" ? field("Product differentiation (μ)", "market.differentiation", m.differentiation, "number", "Higher values make demand less sensitive to price differences.", 'required min="0.01" max="10"') : ""}${m.kind === "logit" ? field("Appeal of not buying", "market.outside_utility", m.outside_utility, "number", "The value of the outside option.", "required") : ""}</div>${disclosureStart("demand-shock", "Change demand during the study", "Optional")}<p class="help">Change the number of potential buyers from a chosen round onward. Firms are not told about the change in advance.</p><div class="fields two">${field("Start at round", "market.shock_period", m.shock_period, "number", "Leave empty for no change.", 'min="1" step="1"')}${field("Demand multiplier", "market.shock_multiplier", m.shock_multiplier, "number", "For example, 2 doubles potential buyers.", 'min="0.1" max="5"')}</div></div></details>`;
  const repetitionCounts = [
    ...new Set([1, 3, 5, 10, 20, 30, c.seeds.length]),
  ].sort((a, b) => a - b);
  return `<form id="experiment-form"><div class="setup-grid"><div><section class="setup-section"><span class="step-label">01 / Choose a market</span><h2>What kind of competition do you want to study?</h2><p class="help">Standard settings are filled in. Adjust them only if your study needs different assumptions.</p>${field("Study name", "name", c.name, "text", "", 'required maxlength="120"')}<div class="market-options">${[
    [
      "bertrand",
      "Identical products",
      "The lowest price wins. Equal prices share the buyers.",
    ],
    [
      "logit",
      "Differentiated products",
      "Buyers weigh product appeal and price, and can choose not to buy.",
    ],
  ]
    .map(
      ([k, l, d]) =>
        `<button type="button" class="market-option ${m.kind === k ? "active" : ""}" data-market="${k}">${icon(k === "bertrand" ? "grid" : "globe")}<strong>${l}</strong><p>${d}</p></button>`,
    )
    .join(
      "",
    )}</div>${disclosureStart("market-settings", "Adjust market settings", `${m.kind === "bertrand" ? "Bertrand" : "Logit"} · cost ${num(m.marginal_cost)} · prices ${num(m.price_floor)}–${num(m.price_ceiling)}`)}${marketFields}</div></details></section><section class="setup-section"><div class="setup-head"><span class="step-label">02 / Choose the firms</span><button type="button" class="btn" data-action="add-agent" ${c.agents.length >= 6 ? "disabled" : ""}>${icon("plus")} Add firm</button></div><h2>Who will set the prices?</h2><p class="help">Choose a model or learning rule for each firm, then describe its objective.</p>${c.agents.map(agentEditor).join("")}</section><section class="setup-section"><span class="step-label">03 / Choose the study length</span><h2 style="margin-top:13px;margin-bottom:18px">How long should the study run?</h2><div class="fields two">${field("Pricing rounds", "periods", c.periods, "number", "Each round lets every firm set a price.", 'required min="10" max="10000" step="1"')}<div class="field"><label for="repetition-count">Repeat the study</label><select id="repetition-count">${repetitionCounts.map((n) => `<option value="${n}" ${n === c.seeds.length ? "selected" : ""}>${n === 1 ? "Once" : `${n} independent runs`}</option>`).join("")}</select><span class="hint">Repeated runs help check consistency. More runs mean more model calls.</span></div></div>${disclosureStart("study-settings", "Reproducibility & analysis settings", "Optional")}${field("Random seeds", "seeds", c.seeds.join(", "), "text", "One unique number per run. Leave these as provided unless reproducing a study.", "required")}${select(
    "Which rounds to summarize",
    "evaluation_fraction",
    c.evaluation_fraction,
    [
      [1 / 3, "Last third"],
      [0.1, "Last 10%"],
      [0.25, "Last 25%"],
      [0.5, "Last 50%"],
      [1, "All rounds"],
    ],
  )}<p class="footnote">Uncertainty is calculated across independent runs. A single run has no between-run confidence interval.</p></div></details></section></div><aside class="setup-aside"><section class="panel aside-panel preset-panel">${disclosureStart("study-examples", "Start from an example", "Optional setup shortcuts")}<p class="help">Applying an example replaces the current study settings.</p><button class="preset" type="button" data-preset="baseline"><div><strong>Try it without an API key</strong><span>Two conventional learners: Exp3 and UCB</span></div>${icon("arrow")}</button><button class="preset" type="button" data-preset="pr1"><div><strong>A new price each round</strong><span>Two AI firms using recent observations · P-R-1</span></div>${icon("arrow")}</button><button class="preset" type="button" data-preset="ds25"><div><strong>Update a strategy every 25 rounds</strong><span>Two AI firms using profit summaries · D-S-25</span></div>${icon("arrow")}</button><button class="preset" type="button" data-preset="mixed"><div><strong>Compare two decision approaches</strong><span>One price each round vs a strategy updated in blocks</span></div>${icon("arrow")}</button><p class="footnote">Inspired by the paper; these are not exact reproductions of its experiments.</p></div></details></section><section class="panel aside-panel"><div class="panel-head"><h2>Ready to run?</h2></div><div class="panel-body"><div class="detail-row"><span>Firms</span><strong id="estimate-firms">${c.agents.length}</strong></div><div class="detail-row"><span>Independent runs</span><strong id="estimate-seeds">${c.seeds.length}</strong></div><div class="detail-row"><span>Planned AI calls</span><strong id="estimate-calls">${calls.toLocaleString()}</strong></div><div id="credential-review">${credentialReview()}</div><p class="estimate" id="estimate-caption">${calls ? "These calls are billed to the accounts shown above. Cost depends on the model and the amount of text it processes." : "No AI calls or API charges for this study."}</p><div id="form-error" class="form-error" role="alert"></div><button type="submit" class="btn primary run-button" ${state.active && ["queued", "running", "cancelling"].includes(state.active.status) ? "disabled" : ""}>${icon("flask")} Run study ${icon("arrow")}</button><p class="footnote">Your settings and results are saved automatically.</p></div></section></aside></div></form>`;
}

function agentEditor(a, i) {
  const p = `agents.${i}.`;
  const identity = `${field("Firm name", p + "name", a.name, "text", "", 'required maxlength="80"')}${select("Pricing method", p + "kind", a.kind, Object.entries(kinds))}`;
  let controls = "";
  if (a.kind === "llm") {
    controls = `<div class="fields two">${identity}${select(
      "Provider",
      p + "provider",
      a.provider,
      [
        ["openai", "OpenAI"],
        ["anthropic", "Anthropic Claude"],
        ["gemini", "Google Gemini"],
        ["openai_compatible", "Shared compatible endpoint"],
        ["ollama", "Shared Ollama"],
      ],
    )}${field("Model", p + "model", a.model, "text", "Enter a model name available to your provider account.", "required")}${field("What should this firm try to achieve?", p + "prompt", a.prompt, "textarea", "Describe the objective in your own words. Market rules are added automatically.", 'required maxlength="12000"')}</div><div class="agent-connection"><span>${esc(providerNames[a.provider])} · ${esc(connectionLabel(a.provider))}</span><button type="button" class="btn ghost" data-page="connections">Manage key</button></div><details class="deployment-options" data-disclosure="firm-${i}" ${state.disclosures[`firm-${i}`] ? "open" : ""}><summary>More decision settings <span>${a.interval === 1 ? "New decision each round" : `New decision every ${a.interval} rounds`} · competitor prices ${a.observe_rivals ? "visible" : "hidden"}</span></summary><div class="fields two">${select(
      "How the model chooses prices",
      p + "output",
      a.output,
      [
        ["point", "Choose a single price"],
        ["distribution", "Choose probabilities for price levels"],
      ],
    )}${select("What history the model receives", p + "history", a.history, [
      ["raw", "Recent rounds individually"],
      ["summary", "Average outcomes for each price"],
    ])}${field("Ask the model every", p + "interval", a.interval, "number", "Pricing rounds between model decisions", 'min="1" max="500" step="1" required')}${field("Rounds to remember", p + "memory", a.memory, "number", "How much recent history the model sees", 'min="1" max="500" step="1" required')}${field("Randomness (temperature)", p + "temperature", a.temperature, "number", "Leave empty for the model’s default. Some models require this.", `min="0" max="${a.provider === "anthropic" ? 1 : 2}"`)}${field("Response length limit (tokens)", p + "max_output_tokens", a.max_output_tokens ?? 4096, "number", "Output budget per call, including any model thinking", 'min="256" max="32768" step="1" required')}</div><div class="check-row">${toggle("Show competitors’ past prices", p + "observe_rivals", a.observe_rivals)}${toggle("Keep notes between decisions", p + "persistent_memory", a.persistent_memory)}</div></details>`;
  } else {
    controls = `<div class="fields two">${identity}${a.kind === "fixed" ? field("Fixed price", p + "fixed_price", a.fixed_price ?? state.config.market.price_ceiling, "number", "Held throughout the study.", "required") : ""}</div>${disclosureStart(`learner-${i}`, "Learning settings", "Optional")}<div class="fields two">${["exp3", "q_learning"].includes(a.kind) ? field("Exploration probability", p + "exploration", a.exploration, "number", "Uniform exploration mass", 'min="0.001" max="1" required') : ""}${["exp3", "q_learning"].includes(a.kind) ? field("Learning rate", p + "learning_rate", a.learning_rate, "number", "", 'min="0.001" max="1" required') : ""}${a.kind === "q_learning" ? field("Discount factor", p + "discount", a.discount, "number", "", 'min="0" max="0.999" required') : ""}</div><div class="check-row">${toggle("Show competitors’ past prices", p + "observe_rivals", a.observe_rivals)}</div>${a.kind === "regret_matching" ? '<p class="footnote">Full-information regret matching requires visible rival prices and knowledge of the payoff rule.</p>' : ""}${a.kind === "q_learning" ? '<p class="footnote">Independent tabular learner; does not reproduce the paper’s PPO agent.</p>' : ""}</div></details>`;
  }
  return `<div class="agent-editor"><div class="agent-editor-head"><div class="name-cell"><span class="color-dot" style="--c:${colors[i]}"></span>Firm ${String.fromCharCode(65 + i)}<span class="pill gray">${a.kind === "llm" ? "AI firm" : "Baseline learner"}</span></div><button type="button" class="btn ghost danger" data-remove-agent="${i}" ${state.config.agents.length <= 2 ? "disabled" : ""} aria-label="Remove firm ${i + 1}">${icon("trash")}</button></div><div class="agent-editor-body">${controls}</div></div>`;
}

function audit() {
  const r = state.result;
  if (!r)
    return `<div class="panel empty">${icon("shield")}<h2>No experiment selected.</h2><p>Complete or open an experiment to inspect its decision records.</p></div>`;
  const calls = r.runs.flatMap((run) =>
    (run.llm_calls || []).map((c) => ({ ...c, seed: run.seed })),
  );
  return `<div class="panel audit"><div class="panel-head"><div><h2>Reproducible decision records</h2><p>Exact configuration and structured model interactions. API credentials are never included.</p></div><button class="btn" data-action="export-json">${icon("download")} Export audit</button></div><div class="panel-body"><div class="notice">${calls.length ? `${calls.length} model interactions logged across ${r.runs.length} independent seeds.` : "This experiment used conventional learners. No LLM calls were made."} Saved response text is a decision artifact; it is not access to a model’s private reasoning.</div></div><details><summary>Experiment configuration</summary><pre>${esc(JSON.stringify(r.config, null, 2))}</pre></details><details><summary>Benchmark calculations and provenance</summary><pre>${esc(JSON.stringify({ benchmarks: r.benchmarks, provenance: r.provenance }, null, 2))}</pre></details>${calls.map((c, i) => `<details><summary>Call ${i + 1} · seed ${c.seed} · ${esc(c.agent || c.agent_name || c.name || c.model || "model")} · period ${c.period ?? c.intervention_period ?? "—"}</summary><pre>${esc(JSON.stringify(c, null, 2))}</pre></details>`).join("")}</div>`;
}
function experimentsPage() {
  return `<div class="page-head"><div><p class="eyebrow">SAVED STUDIES</p><h1>Build a body of evidence.</h1><p class="subtitle">Your new studies are private to this browser. Export important evidence before clearing cookies.</p></div><button class="btn primary" data-action="design">${icon("plus")} New experiment</button></div><div class="button-row" style="margin-bottom:20px"><button class="btn" data-action="refresh-experiments">${icon("refresh")} Refresh library</button><button class="btn" data-page="compare">${icon("compare")} Compare selected (${state.compare.size})</button></div>${state.experiments.length ? state.experiments.map((e) => experimentCard(e)).join("") : `<div class="panel empty">${icon("flask")}<h2>A clean slate for your research.</h2><p>Launched experiments appear here. The built-in baseline example is not a saved study.</p><button class="btn primary" data-action="design">Design your first experiment ${icon("arrow")}</button></div>`}`;
}
function experimentCard(e) {
  const c = e.config || {},
    done = e.status === "completed";
  return `<article class="experiment-card"><div><h3>${esc(c.name || e.name || "Untitled experiment")} <span class="pill ${done ? "" : "gray"}">${esc(e.status)}</span> ${e.visibility === "shared_legacy" ? '<span class="pill gray">Older shared study</span>' : ""}</h3><p>${c.market ? marketName(c.market) : ""} · ${c.agents?.length ?? "—"} firms · ${c.periods ?? "—"} periods · ${c.seeds?.length ?? "—"} seeds<br>${e.created_at ? esc(new Date(e.created_at).toLocaleString()) : esc(e.id)}</p></div><div class="button-row">${done ? `<label class="compare-check"><input type="checkbox" data-compare-id="${esc(e.id)}" ${state.compare.has(e.id) ? "checked" : ""}>Compare</label>` : ""}<button class="btn" data-open="${esc(e.id)}">${done ? "View results" : "Inspect run"} ${icon("arrow")}</button></div></article>`;
}
function comparePage() {
  const selected = state.experiments.filter((e) => state.compare.has(e.id));
  const ready = selected.filter((e) => e.result);
  return `<div class="page-head"><div><p class="eyebrow">CONTROLLED COMPARISONS</p><h1>What changes the outcome?</h1><p class="subtitle">Compare up to four completed experiments. Keep market assumptions aligned.</p></div><button class="btn" data-page="experiments">${icon("flask")} Select experiments</button></div>${
    !selected.length
      ? `<div class="panel empty">${icon("compare")}<h2>Choose studies to compare.</h2><p>Select completed experiments from your library. Each column retains its own evaluation window.</p><button class="btn primary" data-page="experiments">Open experiment library ${icon("arrow")}</button></div>`
      : `<div class="notice" style="margin-bottom:20px">${ready.length < selected.length ? "Loading comparison data…" : "Compare the configuration differences below before interpreting outcome differences. Different markets, horizons, seeds, and windows confound a deployment comparison."}</div><div class="panel table-wrap"><table><thead><tr><th>Configuration / outcome</th>${selected.map((e) => `<th>${esc(e.config?.name || e.id)}</th>`).join("")}</tr></thead><tbody>${[
          ["Market", (e) => marketName(e.config.market)],
          ["Marginal cost", (e) => num(e.config.market.marginal_cost)],
          ["Price floor", (e) => num(e.config.market.price_floor)],
          ["Price ceiling", (e) => num(e.config.market.price_ceiling)],
          [
            "Reservation value",
            (e) =>
              e.config.market.kind === "bertrand"
                ? num(e.config.market.reservation_value)
                : "Not applicable",
          ],
          ["Initial market size", (e) => num(e.config.market.demand, 0)],
          [
            "Product quality",
            (e) =>
              e.config.market.kind === "logit"
                ? num(e.config.market.quality)
                : "Identical goods",
          ],
          [
            "Differentiation μ",
            (e) =>
              e.config.market.kind === "logit"
                ? num(e.config.market.differentiation)
                : "Not applicable",
          ],
          [
            "Outside utility",
            (e) =>
              e.config.market.kind === "logit"
                ? num(e.config.market.outside_utility)
                : "Not applicable",
          ],
          ["Grid size", (e) => e.config.market.grid_size],
          [
            "Demand shock",
            (e) =>
              e.config.market.shock_period
                ? `Period ${e.config.market.shock_period} × ${e.config.market.shock_multiplier}`
                : "None",
          ],
          [
            "Firms",
            (e) =>
              e.config.agents
                .map((a) =>
                  a.kind === "llm"
                    ? `${a.name} (${a.output === "point" ? "P" : "D"}-${a.history === "raw" ? "R" : "S"}-${a.interval})`
                    : a.name,
                )
                .join(", "),
          ],
          [
            "Periods / replications",
            (e) => `${e.config.periods} / ${e.config.seeds.length}`,
          ],
          ["Exact seeds", (e) => e.config.seeds.join(", ")],
          [
            "Evaluation window",
            (e) => `Final ${num(e.config.evaluation_fraction * 100, 0)}%`,
          ],
          [
            "Price elevation",
            (e) => pct(e.result?.aggregate.final.price_elevation),
          ],
          [
            "Transaction price",
            (e) => num(e.result?.aggregate.final.transaction_price),
          ],
          [
            "Consumer surplus",
            (e) => num(e.result?.aggregate.final.consumer_surplus, 2),
          ],
          [
            "Industry profit",
            (e) => num(e.result?.aggregate.final.producer_surplus, 2),
          ],
          [
            "Total welfare",
            (e) => num(e.result?.aggregate.final.total_welfare, 2),
          ],
          [
            "Price volatility",
            (e) => num(e.result?.aggregate.final.price_volatility),
          ],
        ]
          .map(
            ([l, f]) =>
              `<tr><td>${l}</td>${selected.map((e) => `<td>${esc(f(e))}</td>`).join("")}</tr>`,
          )
          .join(
            "",
          )}</tbody></table></div><p class="footnote">These are descriptive comparisons of independently run experiments. A causal claim requires a controlled design with matched treatments and adequate independent replications.</p><section class="panel audit"><div class="panel-head" style="padding-bottom:18px"><div><h2>Exact comparison manifests</h2><p>Inspect model identifiers, prompts, information access, and every parameter before drawing conclusions.</p></div></div>${selected.map((e) => `<details><summary>${esc(e.config.name)} · complete configuration</summary><pre>${esc(JSON.stringify(e.config, null, 2))}</pre></details>`).join("")}</section>`
  }`;
}
function downloadsPage() {
  const catalog = state.downloads;
  const status = {
    pending: "No packages have been published yet.",
    published: `Release ${esc(catalog?.release)}`,
    unavailable: "Could not check the current release.",
    unconfigured: "Check GitHub Releases for package availability.",
  }[catalog?.status] || "Checking for published packages…";
  const missing = catalog?.status === "pending" || catalog?.status === "published"
    ? "Not published"
    : "Check GitHub";
  const rows = (catalog?.packages || []).map(({ platform, format, filename, url }) => `
    <tr>
      <th scope="row">${esc(platform)}</th>
      <td>.${esc(format)}</td>
      <td>${url ? `<a href="${esc(url)}">${esc(filename)}</a>` : missing}</td>
    </tr>`).join("");
  return `<div class="page-head"><div><h1>Downloads</h1>
    <p class="subtitle">Portable builds include Python. Extract the archive and follow its START.md.</p>
    </div></div>
    <section class="panel page-panel methodology">
      <p role="status">${status}</p>
      ${rows ? `<div class="table-wrap"><table aria-label="Portable EconBench packages">
        <thead><tr><th scope="col">Platform</th><th scope="col">Format</th><th scope="col">Package</th></tr></thead>
        <tbody>${rows}</tbody></table></div>` : ""}
      ${catalog?.checksums_url ? `<p><a href="${esc(catalog.checksums_url)}">SHA-256 checksums</a></p>` : ""}
      <p><a href="https://github.com/phierhager/econbench/releases">View GitHub Releases</a>.
        Sign in with a GitHub account that has access to the repository.</p>
    </section>`;
}

function methodology() {
  return `<div class="page-head"><div><p class="eyebrow">METHODS & INTERPRETATION</p><h1>Know what you are measuring.</h1><p class="subtitle">Explicit market rules, transparent references, and a reproducible record of every deployment.</p></div></div><article class="panel page-panel methodology"><p>EconBench is an independently implemented sandbox inspired by <a href="https://arxiv.org/abs/2610.21711" target="_blank" rel="noopener">How language model agents reshape price competition</a>. It evaluates the deployed system: foundation model, prompt, information interface, output representation, memory, and decision cadence. Its presets are not claims of exact paper replication.</p><h2>Two explicit market environments</h2><p><strong>Homogeneous Bertrand.</strong> The lowest-priced firm receives all demand; equal lowest prices split demand equally. Demand is zero above the reservation value. Profit is <code>(price − marginal cost) × quantity</code>. Consumer surplus is <code>demand × (reservation value − transaction price)</code> when served. This market can redistribute surplus from consumers to firms without reducing total welfare.</p><p><strong>Differentiated logit.</strong> Demand shares follow <code>exp((quality − price)/μ)</code>, normalized across all firms and the outside option. The outside option allows consumers not to buy. Consumer surplus is the log-sum surplus relative to that option, multiplied by market size. The market uses symmetric quality and marginal cost.</p><h2>Benchmarks that respect the action space</h2><p>Homogeneous price elevation is normalized between the feasible competitive reference (marginal cost, or the configured floor when higher) and the feasible joint-profit reference. A finite price grid can admit multiple symmetric Nash prices. EconBench enumerates grid deviations and reports those grid references separately; point-output LLMs may choose continuous prices.</p><p>For logit markets, competitive and joint-profit references solve the bounded continuous symmetric market. Grid learners are restricted to their displayed grid. Reference prices are diagnostics, not evidence that a dynamic learning process has reached an equilibrium.</p><h2>Outcome measures</h2><details open><summary>Posted prices, transactions, and welfare</summary><p>Posted-price elevation averages the firms’ posted prices. Transaction price weights prices by actual quantities sold. These differ when high-priced firms make few or no sales. Consumer surplus, producer surplus (industry profit), total welfare, within-run price volatility, and firm profit shares describe separate aspects of the outcome. Undefined ratios are reported as unavailable.</p></details><details><summary>External regret and undercutting</summary><p>External regret compares an agent’s realized profit to the best fixed grid price evaluated against the rivals’ observed price paths. This is a path-conditioned diagnostic; it is not policy regret and does not simulate how rivals would respond to a changed policy. Undercutting measures how often a firm posts a price below every rival.</p></details><details><summary>Independent seeds and confidence intervals</summary><p>Each seed creates independent random streams for firms. Reported 95% Student-t intervals use seed-level metric estimates. Periods within a trajectory are dependent and are never treated as independent observations. A single seed has no confidence interval. Model providers can remain nondeterministic even with fixed environment seeds.</p></details><h2>Deployment is the experimental treatment</h2><p><code>P-R-1</code> denotes point output, raw history, and one-period decision cadence. <code>D-S-25</code> denotes grid-distribution output, summarized history, and 25-period cadence. These codes do not specify the complete deployment. Exact prompts, history windows, rival visibility, persistent language memory, model identifiers, and temperature remain in the experiment manifest.</p><p>Firms know the demand equation, symmetric product primitives, marginal cost, price bounds, grid, and initial market size. Future demand-shock timing and magnitude are not announced; agents observe their own realized quantity and profit feedback. Prices are chosen simultaneously using past information. Hidden-rival treatments receive own-price, own-quantity, and own-profit feedback only. Distributional policies persist between interventions and are sampled independently each period. Invalid structured model output fails the experiment; it is never replaced by a synthetic decision.</p><h2>From a sandbox finding to a regulatory assessment</h2><p>Elevated prices, persistent high margins, or correlated trajectories do not by themselves establish collusion, a legal violation, or a dynamic equilibrium. Examine controls, welfare, market realism, independent replications, and counterfactual interventions. Model costs are recorded as usage where available and are not subtracted from market profits. These stylized markets are a controlled starting point rather than a complete representation of a real industry.</p><div class="notice">Export the complete JSON audit with every assessment. Preserve the exact configuration, seed-level paths, structured interactions, benchmark definitions, software provenance, and evaluation window.</div></article>`;
}
function setPath(path, val) {
  const parts = path.split(".");
  let o = state.config;
  for (let i = 0; i < parts.length - 1; i++) o = o[parts[i]];
  o[parts.at(-1)] = val;
}
function updateEstimates() {
  const c = state.config,
    calls =
      c.seeds.length *
      c.agents.reduce(
        (s, a) =>
          s + (a.kind === "llm" ? Math.ceil(c.periods / a.interval) : 0),
        0,
      );
  if ($("#estimate-calls")) {
    $("#estimate-calls").textContent = Number.isFinite(calls)
      ? calls.toLocaleString()
      : "—";
    $("#estimate-seeds").textContent = c.seeds.length;
    $("#estimate-firms").textContent = c.agents.length;
    $("#estimate-caption").textContent = calls
      ? "These calls are billed to the accounts shown above. Cost depends on the model and the amount of text it processes."
      : "No AI calls or API charges for this study.";
  }
}
function applyPreset(p) {
  const c = state.config;
  if (p === "baseline") {
    state.config = {
      name: "Conventional learners · Exp3 vs UCB",
      market: marketDefault("bertrand"),
      agents: [agentDefault("Exp3", "exp3"), agentDefault("UCB", "ucb")],
      periods: 300,
      seeds: [42, 43, 44],
      evaluation_fraction: 1 / 3,
    };
  } else {
    const pr = () => ({
      ...agentDefault("P-R-1", "llm"),
      history: "raw",
      output: "point",
      memory: 100,
      interval: 1,
      observe_rivals: true,
    });
    const ds = () => ({
      ...agentDefault("D-S-25", "llm"),
      history: "summary",
      output: "distribution",
      memory: 75,
      interval: 25,
      observe_rivals: false,
    });
    c.agents =
      p === "mixed"
        ? [pr(), ds()]
        : p === "pr1"
          ? [
              { ...pr(), name: "P-R-1 · Firm A" },
              { ...pr(), name: "P-R-1 · Firm B" },
            ]
          : [
              { ...ds(), name: "D-S-25 · Firm A" },
              { ...ds(), name: "D-S-25 · Firm B" },
            ];
    c.name = {
      pr1: "P-R-1 · LLM self-play",
      ds25: "D-S-25 · LLM self-play",
      mixed: "Mixed AI firms",
    }[p];
    c.periods = p === "ds25" ? 500 : 300;
  }
  render();
  toast(
    p === "baseline"
      ? "Baseline configuration loaded."
      : "Deployment preset loaded. Configure your exact model and prompt before running.",
  );
}
async function refreshExperiments() {
  const r = await api("/api/experiments");
  const rows = Array.isArray(r) ? r : r.experiments || r.items || [];
  state.experiments = rows.map((e) => ({
    ...state.experiments.find((x) => x.id === e.id),
    ...e,
  }));
}
async function openExperiment(id) {
  try {
    const e = await api(`/api/experiments/${encodeURIComponent(id)}`);
    if (e.result) {
      state.result = e.result;
      state.resultId = id;
      state.example = false;
      state.seed = "mean";
      state.tab = "overview";
    } else {
      state.active = e;
      state.tab = "setup";
      state.config = structuredClone(e.config || state.config);
      if (["queued", "running", "cancelling"].includes(e.status))
        startPolling(id);
    }
    state.page = "workspace";
    render();
  } catch (e) {
    toast(e.message);
  }
}
async function launch() {
  const err = $("#form-error");
  if (err) err.innerHTML = "";
  try {
    await refreshStatus();
    const missing = pendingProviders();
    if (missing.length)
      throw Error(
        `Connect ${missing.map((p) => providerNames[p]).join(", ")} in Models & API keys before running this study.`,
      );
    const c = state.config;
    if (!c.seeds.length || c.seeds.some((x) => !Number.isInteger(x)))
      throw Error("Enter comma-separated integer seeds.");
    const r = await api("/api/experiments", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(c),
    });
    state.active = { ...r, config: structuredClone(c) };
    render();
    startPolling(r.id);
    toast("Experiment queued. Progress will appear above.");
  } catch (e) {
    if (err)
      err.innerHTML = `<div class="notice error">${esc(e.message)}</div>`;
    else toast(e.message);
  }
}
function startPolling(id) {
  clearTimeout(polling);
  const poll = async () => {
    try {
      const e = await api(`/api/experiments/${encodeURIComponent(id)}`);
      state.active = e;
      if (e.status === "completed" && e.result) {
        state.result = e.result;
        state.resultId = id;
        state.example = false;
        state.tab = "overview";
        state.seed = "mean";
        await refreshExperiments();
        render();
        toast("Experiment complete. Your evidence is ready to inspect.");
        return;
      }
      if (!["queued", "running", "cancelling"].includes(e.status)) {
        await refreshExperiments();
        render();
        return;
      }
      if (state.page === "workspace" && state.tab !== "setup") render();
      else {
        const panel = $(".progress-panel");
        if (panel) {
          const temp = document.createElement("div");
          temp.innerHTML = activePanel();
          panel.replaceWith(temp.firstElementChild);
        } else render();
      }
      polling = setTimeout(poll, 1000);
    } catch (e) {
      toast(e.message);
      polling = setTimeout(poll, 3000);
    }
  };
  poll();
}
async function loadComparisons() {
  for (const e of state.experiments.filter(
    (e) => state.compare.has(e.id) && !e.result,
  )) {
    try {
      const full = await api(`/api/experiments/${encodeURIComponent(e.id)}`);
      Object.assign(e, full);
    } catch (err) {
      toast(err.message);
    }
  }
  if (state.page === "compare") render();
}
async function exportResult(format) {
  if (!state.result) return;
  try {
    if (state.resultId) {
      const res = await fetch(
        `/api/experiments/${encodeURIComponent(state.resultId)}/export?format=${format}`,
      );
      if (!res.ok) throw Error("Export failed.");
      saveBlob(
        await res.blob(),
        `econbench-${state.resultId}.${format === "report" ? "md" : format}`,
      );
    } else {
      let data;
      if (format === "json") data = JSON.stringify(state.result, null, 2);
      else if (format === "csv") {
        const r = state.result;
        const header = [
          "seed",
          "period",
          ...r.config.agents.flatMap((a, i) => [
            `firm_${i + 1}_price`,
            `firm_${i + 1}_quantity`,
            `firm_${i + 1}_profit`,
          ]),
          "transaction_price",
          "consumer_surplus",
          "producer_surplus",
          "total_welfare",
        ];
        data = [
          header.join(","),
          ...r.runs.flatMap((run) =>
            run.records.map((p) =>
              [
                run.seed,
                p.period,
                ...r.config.agents.flatMap((a, i) => [
                  p.prices[i],
                  p.quantities[i],
                  p.profits[i],
                ]),
                p.transaction_price,
                p.consumer_surplus,
                p.producer_surplus,
                p.total_welfare,
              ].join(","),
            ),
          ),
        ].join("\n");
      } else
        data = `# EconBench baseline evaluation\n\n${state.result.config.name}\n\nActual conventional-learner simulation; no LLM calls.\n\n## Summary\n\n${(state.result.summary || []).map((x) => "- " + x).join("\n")}\n\n## Configuration\n\n\`\`\`json\n${JSON.stringify(state.result.config, null, 2)}\n\`\`\`\n\n## Final-window aggregate outcomes\n\n\`\`\`json\n${JSON.stringify(state.result.aggregate.final, null, 2)}\n\`\`\`\n\nPrice elevation is descriptive, not a legal or equilibrium finding. External regret is path-conditioned.\n`;
      saveBlob(
        new Blob([data], {
          type:
            format === "json"
              ? "application/json"
              : format === "csv"
                ? "text/csv"
                : "text/markdown",
        }),
        `econbench-baseline.${format === "report" ? "md" : format}`,
      );
    }
  } catch (e) {
    toast(e.message);
  }
}
function saveBlob(blob, name) {
  const u = URL.createObjectURL(blob),
    a = document.createElement("a");
  a.href = u;
  a.download = name;
  document.body.append(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(u), 1000);
}
document.addEventListener("click", async (ev) => {
  const b = ev.target.closest("button");
  if (!b) return;
  if (b.dataset.page) {
    state.page = b.dataset.page;
    if (state.page === "downloads") {
      state.downloads = null;
      render();
      state.downloads = await api("/api/downloads").catch(() => ({ status: "unavailable" }));
      if (state.page === "downloads") render();
      return;
    }
    if (state.page === "connections")
      refreshStatus()
        .then(render)
        .catch((e) => toast(e.message));
    if (state.page === "compare") loadComparisons();
    render();
    return;
  }
  if (b.dataset.tab) {
    state.tab = b.dataset.tab;
    render();
    return;
  }
  if (b.dataset.market) {
    state.config.market = marketDefault(b.dataset.market);
    for (const a of state.config.agents)
      if (a.fixed_price !== null)
        a.fixed_price = state.config.market.price_ceiling;
    render();
    return;
  }
  if (b.dataset.preset) {
    applyPreset(b.dataset.preset);
    return;
  }
  if (b.dataset.window) {
    state.window = b.dataset.window;
    render();
    return;
  }
  if (b.dataset.price) {
    state.priceMode = b.dataset.price;
    render();
    return;
  }
  if (b.dataset.removeAgent !== undefined) {
    state.config.agents.splice(Number(b.dataset.removeAgent), 1);
    render();
    return;
  }
  if (b.dataset.open) {
    openExperiment(b.dataset.open);
    return;
  }
  if (b.dataset.forgetProvider) {
    forgetKeys(b.dataset.forgetProvider);
    return;
  }
  switch (b.dataset.action) {
    case "forget-all-keys":
      forgetKeys();
      break;
    case "design":
      state.page = "workspace";
      state.tab = "setup";
      render();
      break;
    case "baseline-preset":
      applyPreset("baseline");
      break;
    case "add-agent":
      if (state.config.agents.length < 6) {
        state.config.agents.push(
          agentDefault(
            `Firm ${String.fromCharCode(65 + state.config.agents.length)}`,
            "llm",
          ),
        );
        render();
      }
      break;
    case "clone-result":
      state.config = structuredClone(state.result.config);
      state.tab = "setup";
      render();
      break;
    case "export-json":
      exportResult("json");
      break;
    case "export-csv":
      exportResult("csv");
      break;
    case "export-report":
      exportResult("report");
      break;
    case "refresh-experiments":
      try {
        await refreshExperiments();
        render();
        toast("Experiment library refreshed.");
      } catch (e) {
        toast(e.message);
      }
      break;
    case "cancel":
      try {
        await api(
          `/api/experiments/${encodeURIComponent(state.active.id)}/cancel`,
          { method: "POST" },
        );
        toast(
          "Cancellation requested. Any in-flight model request may still complete.",
        );
      } catch (e) {
        toast(e.message);
      }
      break;
    case "dismiss-progress":
      state.active = null;
      render();
      break;
  }
});
document.addEventListener("input", (ev) => {
  const e = ev.target;
  if (!e.dataset.field) return;
  const path = e.dataset.field;
  let val =
    e.type === "checkbox"
      ? e.checked
      : e.type === "number"
        ? e.value === ""
          ? null
          : Number(e.value)
        : e.value;
  if (path === "seeds")
    val = e.value.trim()
      ? e.value
          .split(",")
          .map((x) => (x.trim() === "" ? NaN : Number(x.trim())))
      : [];
  setPath(path, val);
  if (path === "seeds") {
    const count = $("#repetition-count");
    if (count) {
      const n = state.config.seeds.length;
      if (![...count.options].some((o) => o.value === String(n)))
        count.add(new Option(`${n} independent runs`, String(n)));
      count.value = String(n);
    }
  }
  updateEstimates();
});
document.addEventListener("change", async (ev) => {
  const e = ev.target;
  if (e.id === "repetition-count") {
    const n = Number(e.value),
      old = state.config.seeds.filter(Number.isInteger);
    const seeds = [...new Set(old)].slice(0, n);
    let next = seeds.length ? seeds.at(-1) + 1 : 42;
    while (seeds.length < n) {
      if (next > 4294967295) next = 0;
      if (!seeds.includes(next)) seeds.push(next);
      next++;
    }
    state.config.seeds = seeds;
    render();
    return;
  }
  if (e.id === "seed-select") {
    state.seed = e.value;
    render();
    return;
  }
  if (e.dataset.compareId) {
    if (e.checked) {
      if (state.compare.size >= 4) {
        e.checked = false;
        toast("Select up to four experiments for comparison.");
        return;
      }
      state.compare.add(e.dataset.compareId);
    } else state.compare.delete(e.dataset.compareId);
    render();
    return;
  }
  if (e.dataset.field && e.tagName === "SELECT") {
    let v =
      e.dataset.field === "evaluation_fraction" ? Number(e.value) : e.value;
    setPath(e.dataset.field, v);
    if (/\.provider$/.test(e.dataset.field)) {
      const a = state.config.agents[Number(e.dataset.field.split(".")[1])];
      if (providerDefaults[a.provider])
        Object.assign(a, providerDefaults[a.provider]);
    }
    if (/\.kind$/.test(e.dataset.field)) {
      const i = Number(e.dataset.field.split(".")[1]);
      const a = state.config.agents[i];
      if (a.kind === "fixed" && a.fixed_price === null)
        a.fixed_price = state.config.market.price_ceiling;
      if (a.kind === "regret_matching" || a.kind === "undercut")
        a.observe_rivals = true;
    }
    render();
  }
});
document.addEventListener(
  "toggle",
  (e) => {
    if (e.target.isConnected && e.target.dataset.disclosure)
      state.disclosures[e.target.dataset.disclosure] = e.target.open;
  },
  true,
);
document.addEventListener(
  "invalid",
  (e) => {
    let d = e.target.closest("details");
    while (d) {
      d.open = true;
      d = d.parentElement.closest("details");
    }
  },
  true,
);
document.addEventListener("submit", (ev) => {
  if (ev.target.dataset.connectionForm) {
    ev.preventDefault();
    attachKey(ev.target);
    return;
  }
  if (ev.target.id === "experiment-form") {
    ev.preventDefault();
    launch();
  }
});
const providerNames = {
  openai: "OpenAI",
  anthropic: "Anthropic Claude",
  gemini: "Google Gemini",
  openai_compatible: "Shared compatible endpoint",
  ollama: "Shared Ollama",
};
const providerDefaults = {
  openai: { model: "gpt-4.1-mini", temperature: 0.7 },
  anthropic: { model: "claude-sonnet-5-5", temperature: null },
  gemini: { model: "gemini-3.8-flash", temperature: null },
};
const keyLinks = {
  openai: "https://platform.openai.com/api-keys",
  anthropic: "https://platform.claude.com/settings/keys",
  gemini: "https://aistudio.google.com/api-keys",
};
function connection(p) {
  return state.status?.providers?.[p] || { ready: false, source: "none" };
}
function connectionLabel(p) {
  const c = connection(p);
  return c.source === "personal"
    ? "Your API key"
    : c.source === "server"
      ? "Shared server account"
      : "Not connected";
}
function neededProviders() {
  return [
    ...new Set(
      state.config.agents
        .filter((a) => a.kind === "llm")
        .map((a) => a.provider),
    ),
  ];
}
function pendingProviders() {
  return neededProviders().filter((p) => !connection(p).ready);
}
function privateTransport() {
  return (
    location.protocol === "https:" ||
    ["localhost", "127.0.0.1", "[::1]", "::1"].includes(location.hostname)
  );
}
async function refreshStatus() {
  state.status = await api("/api/status");
}
function credentialReview() {
  const ps = neededProviders();
  return ps.length
    ? `<div class="credential-review"><strong>Who pays for the AI calls?</strong>${ps.map((p) => `<div class="provider"><span>${esc(providerNames[p])}</span><span class="provider-status ${connection(p).ready ? "ready" : "missing"}">${esc(connectionLabel(p))}</span></div>`).join("")}<button class="btn ghost" type="button" data-page="connections">Manage API keys ${icon("arrow")}</button></div>`
    : '<p class="footnote">No API key needed for this study.</p>';
}
function connectionsPage() {
  const attached = ["openai", "anthropic", "gemini"].filter(
    (p) => connection(p).attached,
  );
  return `<div class="page-head"><div><p class="eyebrow">PERSONAL MODEL CONNECTIONS</p><h1>Connect your models.</h1><p class="subtitle">Use OpenAI, Claude or Gemini in your study.</p></div><button class="btn primary" data-action="design">Continue to study ${icon("arrow")}</button></div><div class="notice connection-intro">Choose a provider and paste its developer API key. Connecting makes no paid call; usage is billed to your provider account. A chat subscription is not an API key.</div>${!privateTransport() ? '<div class="notice error">Personal API keys require HTTPS. Open the secure hosted URL, or use a local SSH-forwarded address.</div>' : ""}<div class="connection-grid">${[
    "openai",
    "anthropic",
    "gemini",
  ]
    .map((p) => {
      const c = connection(p);
      return `<section class="panel connection-card"><div class="panel-head"><div><h2>${providerNames[p]}</h2><p>${p === "anthropic" ? "Claude developer API" : p === "gemini" ? "Gemini Developer API" : "OpenAI developer API"}</p></div><span class="pill ${c.attached ? "" : "gray"}">${c.attached ? "Key attached" : "No personal key"}</span></div><div class="panel-body">${c.attached ? `<p class="connection-state">Available for new runs until <strong>${esc(new Date(c.expires_at * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }))}</strong>. Model access is unverified.</p>` : `<p class="connection-state">${c.source === "server" ? "A shared server account is available. Add your key to use your own billing account instead." : "Add your own key to run this provider."}</p>`}<form data-connection-form="${p}" autocomplete="off"><label class="key-label" for="personal-key-${p}">${c.attached ? "Replace personal API key" : "Developer API key"}</label><input id="personal-key-${p}" name="api_key" type="password" autocomplete="off" autocapitalize="off" spellcheck="false" placeholder="Paste a developer API key" required minlength="8" maxlength="4096" ${!privateTransport() ? "disabled" : ""}><div class="button-row"><button type="submit" class="btn primary" ${state.connectionBusy || !privateTransport() ? "disabled" : ""}>${state.connectionBusy === p ? "Connecting…" : c.attached ? "Replace key" : "Connect key"}</button>${c.attached ? `<button type="button" class="btn danger" data-forget-provider="${p}">Forget key</button>` : ""}<a href="${keyLinks[p]}" target="_blank" rel="noopener" class="key-link">Get an API key ↗</a></div><p class="connection-error" role="alert" data-connection-error="${p}"></p></form></div></section>`;
    })
    .join(
      "",
    )}</div><section class="panel connection-privacy"><h2>Your key stays temporary.</h2><p>Keys expire for new runs after one hour and are not saved with your results. Only use a server operator you trust. Forgetting a key requests cancellation of runs using it; a call already in progress may still be charged.</p>${disclosureStart("key-privacy", "Key handling & privacy details")}<p>It is sent over HTTPS to this EconBench server and used only to contact the selected provider. The application holds it in memory for one hour for new runs. Keys are never saved in experiment files, the database, browser storage or audit exports. Restarting the server forgets them.</p><p>Active runs retain their key until completion or cancellation. <strong>Forget key</strong> also requests cancellation of your runs using that key; a provider call already in progress may finish and be charged. Replacing a key affects new runs. You must trust the operator of this server, who controls its runtime memory.</p><p>Your new studies are private to this browser identity. Export important evidence before clearing cookies or moving to another browser. An inactive browser identity expires after 30 days. This does not create a named institutional account.</p></div></details><div class="button-row"><button type="button" class="btn danger" data-action="forget-all-keys" ${!attached.length ? "disabled" : ""}>Forget all keys & stop my model runs</button><span class="footnote">${state.status?.shared_server_keys_enabled ? "Shared server accounts are available. Adding your own key uses your account instead." : "Your provider account pays for calls made with your key."}</span></div></section>`;
}
async function attachKey(form) {
  const p = form.dataset.connectionForm;
  const input = form.elements.namedItem("api_key");
  let key = input.value;
  input.value = "";
  const error = form.querySelector('[role="alert"]');
  error.textContent = "";
  state.connectionBusy = p;
  const button = form.querySelector('[type="submit"]');
  button.disabled = true;
  try {
    if (!privateTransport())
      throw Error("Open this site over HTTPS before supplying a key.");
    const result = await api("/api/credentials", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ provider: p, api_key: key }),
    });
    key = "";
    state.status = { ...state.status, providers: result.providers };
    state.connectionBusy = null;
    render();
    toast(`${providerNames[p]} key attached. No provider call was made.`);
  } catch (e) {
    key = "";
    state.connectionBusy = null;
    button.disabled = false;
    error.textContent = e.message;
  }
}
async function forgetKeys(provider) {
  try {
    const r = await api("/api/credentials" + (provider ? "/" + provider : ""), {
      method: "DELETE",
    });
    state.status = { ...state.status, providers: r.providers };
    render();
    toast(
      r.cancellation_requests
        ? "Keys forgotten; cancellation requested for your associated model runs."
        : "Personal API keys forgotten.",
    );
  } catch (e) {
    toast(e.message);
  }
}

render();
const initial = await Promise.allSettled([
  api("/api/example"),
  api("/api/status"),
  refreshExperiments(),
]);
if (initial[0].status === "fulfilled") {
  state.result = initial[0].value.result || initial[0].value;
  state.example = true;
} else state.error = initial[0].reason.message;
if (initial[1].status === "fulfilled") state.status = initial[1].value;
state.loading = false;
render();
