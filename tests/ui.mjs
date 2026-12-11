import { JSDOM } from "jsdom";
import { execFileSync } from "node:child_process";
import fs from "node:fs";
import assert from "node:assert/strict";
const example = JSON.parse(
  execFileSync(
    process.env.ECONBENCH_PYTHON || "python",
    [
      "-c",
      `
import json
from econbench.engine import run_experiment
from econbench.schema import ExperimentConfig
print(json.dumps(run_experiment(ExperimentConfig(periods=30,seeds=[42,43]))))
`,
    ],
    { encoding: "utf8", maxBuffer: 32 * 1024 * 1024 },
  ),
);
const jobs = [
  {
    id: "one",
    status: "completed",
    config: example.config,
    created_at: new Date().toISOString(),
    result: example,
  },
  {
    id: "two",
    status: "completed",
    config: { ...example.config, name: "Comparison study" },
    created_at: new Date().toISOString(),
    result: example,
  },
];
const dom = new JSDOM('<div id="app"></div><div id="toast"></div>', {
  runScripts: "outside-only",
  url: "http://localhost:8000",
  pretendToBeVisual: true,
});
const w = dom.window;
w.structuredClone = structuredClone;
let submitted = null;
const connections = {
  openai: { ready: false, source: "none" },
  anthropic: { ready: false, source: "none" },
  gemini: { ready: false, source: "none" },
  ollama: { ready: false, source: "none" },
};
let lastCredentialProvider = null;
let credentialRequests = 0;
const downloadCatalog = {
  status: "pending",
  packages: [{ platform: "Linux x86-64", format: "tar.gz", url: null }],
};
w.fetch = async (url, options) => {
  let data;
  if (url === "/api/example") data = example;
  else if (url === "/api/downloads") data = structuredClone(downloadCatalog);
  else if (url === "/api/status")
    data = {
      providers: structuredClone(connections),
      shared_server_keys_enabled: false,
    };
  else if (url === "/api/credentials" && options?.method === "POST") {
    const payload = JSON.parse(options.body);
    assert.deepEqual(Object.keys(payload).sort(), ["api_key", "provider"]);
    assert.equal(options.credentials, "same-origin");
    lastCredentialProvider = payload.provider;
    credentialRequests++;
    connections[payload.provider] = {
      ready: true,
      source: "personal",
      attached: true,
      expires_at: Date.now() / 1000 + 3600,
    };
    data = { providers: structuredClone(connections) };
  } else if (
    url.startsWith("/api/credentials") &&
    options?.method === "DELETE"
  ) {
    for (const p of ["openai", "anthropic", "gemini"])
      if (url === "/api/credentials" || url.endsWith("/" + p))
        connections[p] = { ready: false, source: "none", attached: false };
    data = {
      providers: structuredClone(connections),
      cancellation_requests: 0,
    };
  } else if (url === "/api/experiments" && options?.method === "POST") {
    submitted = JSON.parse(options.body);
    data = { id: "created", status: "queued" };
  } else if (url === "/api/experiments")
    data = jobs.map(({ result, ...e }) => e);
  else if (url.includes("/api/experiments/created"))
    data = {
      id: "created",
      status: "completed",
      config: submitted,
      result: example,
    };
  else if (url.startsWith("/api/experiments/"))
    data = jobs.find((x) => url.includes(x.id));
  else throw new Error("Unexpected API URL " + url);
  return { ok: true, status: 200, json: async () => data };
};
const errors = [];
w.addEventListener("error", (e) => errors.push(e.error));
const src = fs.readFileSync("econbench/static/app.js", "utf8");
await w.eval(
  "(async()=>{" +
    src +
    ";globalThis.__test={state,render,metrics,records,applyPreset};})()",
);
const doc = w.document;
const click = (q) => {
  const el = doc.querySelector(q);
  assert.ok(el, q);
  el.click();
};
const input = (path, value) => {
  const el = doc.querySelector(`[data-field="${path}"]`);
  assert.ok(el, path);
  el.value = value;
  el.dispatchEvent(new w.Event("input", { bubbles: true }));
  if (el.tagName === "SELECT")
    el.dispatchEvent(new w.Event("change", { bubbles: true }));
};
assert.match(doc.body.textContent, /Example results/);
assert.equal(doc.querySelectorAll(".primary-metrics .metric-card").length, 4);
assert.equal(
  doc.querySelector('[data-disclosure="detailed-results"]').open,
  false,
);
assert.equal(doc.querySelectorAll(".metrics .metric-card").length, 8);
assert.ok(doc.querySelectorAll("svg.chart").length >= 3);
click('[data-price="transaction"]');
assert.match(doc.body.textContent, /Price paid by buyers/);
click('[data-disclosure="result-view"] > summary');
const seed = doc.querySelector("#seed-select");
seed.value = "42";
seed.dispatchEvent(new w.Event("change", { bubbles: true }));
assert.match(doc.body.textContent, /One selected run/);
assert.equal(doc.querySelector('[data-disclosure="result-view"]').open, true);
click('[data-window="full"]');
assert.equal(w.__test.state.window, "full");
click('[data-disclosure="detailed-results"] > summary');
assert.equal(
  w.__test.metrics().transaction_price,
  example.runs[0].metrics.full.transaction_price,
);
click('[data-page="connections"]');
await new Promise((r) => setTimeout(r, 10));
assert.equal(doc.querySelectorAll("[data-connection-form]").length, 3);
assert.match(doc.body.textContent, /trust the operator/);
assert.match(doc.body.textContent, /not an API key/);
for (const p of ["openai", "anthropic", "gemini"]) {
  const form = doc.querySelector(`[data-connection-form="${p}"]`);
  const keyInput = form.elements.namedItem("api_key");
  assert.equal(keyInput.type, "password");
  keyInput.value = "ui-fixture-personal-secret-" + p;
  form.dispatchEvent(
    new w.Event("submit", { bubbles: true, cancelable: true }),
  );
  await new Promise((r) => setTimeout(r, 10));
  assert.equal(lastCredentialProvider, p);
  assert.equal(doc.querySelector(`#personal-key-${p}`).value, "");
  assert.ok(
    !JSON.stringify(w.__test.state).includes("ui-fixture-personal-secret"),
  );
  assert.ok(!doc.body.innerHTML.includes("ui-fixture-personal-secret"));
}
assert.equal(credentialRequests, 3);
assert.equal(w.localStorage.length, 0);
assert.equal(w.sessionStorage.length, 0);
click('[data-forget-provider="gemini"]');
await new Promise((r) => setTimeout(r, 10));
assert.equal(w.__test.state.status.providers.gemini.ready, false);
click('[data-action="design"]');
assert.ok(doc.querySelector("#experiment-form"));
const originalConfig = JSON.stringify(w.__test.state.config);
assert.equal(
  doc.querySelector('[data-disclosure="market-settings"]').open,
  false,
);
assert.equal(
  doc.querySelector('[data-disclosure="study-settings"]').open,
  false,
);
click('[data-disclosure="market-settings"] > summary');
assert.equal(JSON.stringify(w.__test.state.config), originalConfig);
click('[data-market="logit"]');
assert.equal(w.__test.state.config.market.marginal_cost, 1);
assert.equal(
  doc.querySelector('[data-disclosure="market-settings"]').open,
  true,
);
click('[data-disclosure="study-examples"] > summary');
click('[data-preset="ds25"]');
assert.equal(w.__test.state.config.agents[0].output, "distribution");
assert.equal(doc.querySelector("#estimate-calls").textContent, "120");
click('[data-disclosure="firm-0"] > summary');
input("agents.0.interval", "10");
input("agents.0.provider", "gemini");
assert.equal(doc.querySelector('[data-disclosure="firm-0"]').open, true);
assert.equal(w.__test.state.config.agents[0].interval, 10);
assert.equal(w.__test.state.config.agents[0].model, "gemini-3.8-flash");
assert.equal(w.__test.state.config.agents[0].temperature, null);
input("agents.0.provider", "anthropic");
assert.equal(w.__test.state.config.agents[0].model, "claude-sonnet-5-5");
assert.equal(w.__test.state.config.agents[0].temperature, null);
input("agents.0.provider", "openai");
assert.equal(w.__test.state.config.agents[0].temperature, 0.7);
input("seeds", "7, 91");
assert.equal(doc.querySelector("#repetition-count").value, "2");
let repetitions = doc.querySelector("#repetition-count");
repetitions.value = "5";
repetitions.dispatchEvent(new w.Event("change", { bubbles: true }));
assert.deepEqual(Array.from(w.__test.state.config.seeds), [7, 91, 92, 93, 94]);
assert.equal(doc.querySelector("#estimate-calls").textContent, "350");
repetitions = doc.querySelector("#repetition-count");
repetitions.value = "1";
repetitions.dispatchEvent(new w.Event("change", { bubbles: true }));
assert.deepEqual(Array.from(w.__test.state.config.seeds), [7]);
assert.equal(doc.querySelector("#estimate-calls").textContent, "70");
input("agents.0.prompt", "A precise audit prompt");
assert.equal(w.__test.state.config.agents[0].prompt, "A precise audit prompt");
click('[data-action="add-agent"]');
assert.equal(w.__test.state.config.agents.length, 3);
click('[data-remove-agent="2"]');
assert.equal(w.__test.state.config.agents.length, 2);
click('[data-preset="baseline"]');
const marketDetails = doc.querySelector('[data-disclosure="market-settings"]');
marketDetails.open = false;
doc
  .querySelector('[data-field="market.shock_multiplier"]')
  .dispatchEvent(new w.Event("invalid"));
assert.equal(marketDetails.open, true);
assert.equal(doc.querySelector('[data-disclosure="demand-shock"]').open, true);
input("periods", "10");
input("seeds", "7, 8");
doc
  .querySelector("#experiment-form")
  .dispatchEvent(new w.Event("submit", { bubbles: true, cancelable: true }));
await new Promise((r) => setTimeout(r, 25));
assert.equal(submitted.periods, 10);
assert.deepEqual(submitted.seeds, [7, 8]);
assert.match(doc.body.textContent, /Completed/);
click('[data-page="experiments"]');
for (const el of doc.querySelectorAll("[data-compare-id]")) {
  el.checked = true;
  el.dispatchEvent(new w.Event("change", { bubbles: true }));
}
// Renders replace controls, so select explicitly once again.
let el = doc.querySelector('[data-compare-id="two"]');
el.checked = true;
el.dispatchEvent(new w.Event("change", { bubbles: true }));
click('[data-page="compare"]');
await new Promise((r) => setTimeout(r, 20));
assert.match(doc.body.textContent, /Consumer surplus/);
assert.match(doc.body.textContent, /Comparison study/);
click('[data-page="methodology"]');
assert.match(doc.body.textContent, /External regret/);
click('[data-page="downloads"]');
await new Promise((r) => setTimeout(r, 0));
assert.match(doc.querySelector("main").textContent, /No packages have been published yet/);
assert.match(doc.querySelector("tbody").textContent, /Linux x86-64/);
assert.equal(doc.querySelector("tbody a"), null);
downloadCatalog.status = "published";
downloadCatalog.release = "v0.1.0";
const filename = "econbench-0.1.0-linux-x86_64.tar.gz";
const releaseBase = "https://github.com/phierhager/econbench/releases/download/v0.1.0/";
Object.assign(downloadCatalog.packages[0], { filename, url: releaseBase + filename });
downloadCatalog.checksums_url = releaseBase + "SHA256SUMS.txt";
click('[data-page="downloads"]');
await new Promise((r) => setTimeout(r, 0));
assert.equal(doc.querySelector("tbody a").href, releaseBase + filename);
assert.ok(doc.querySelector(`a[href="${downloadCatalog.checksums_url}"]`));
click('[data-page="workspace"]');
click('[data-tab="audit"]');
assert.match(doc.body.textContent, /Benchmark calculations/);
assert.equal(errors.length, 0, errors.map(String).join("\n"));

console.log(
  "UI DOM workflow passed: progressive disclosure, unchanged configurations, repeat counts, hidden-field validation, personal keys for all three providers, forgetting, no browser storage, provider defaults, baseline, plots, submit/poll, comparison and audit.",
);
dom.window.close();
