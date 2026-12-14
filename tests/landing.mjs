// Landing page behaviour against the server's real manifest format.
import { JSDOM } from "jsdom";
import assert from "node:assert/strict";
import fs from "node:fs";

const html = fs.readFileSync(new URL("../econbench/static/site/index.html", import.meta.url), "utf8");
const body = html.slice(html.indexOf("<body>"), html.indexOf("</body>") + 7);

function page(userAgent) {
  const dom = new JSDOM(body, { url: "https://econbench.example/", userAgent });
  globalThis.document = dom.window.document;
  return dom.window.document;
}

const digest = "a".repeat(64);
const manifest = {
  available: true,
  version: "1.2.3",
  published_at: "2026-11-11T10:00:00+00:00",
  releases_url: "https://github.com/phierhager/econbench/releases/latest",
  files: ["windows", "macos", "linux"].map((platform) => ({
    filename: `EconBench-1.2.3-${platform}-x86_64.${platform === "linux" ? "tar.gz" : "zip"}`,
    platform,
    arch: "x86_64",
    size: 150 * 1024 * 1024,
    sha256: digest,
    label: platform,
    instructions: `Install on ${platform}`,
    url: `/downloads/EconBench-1.2.3-${platform}-x86_64.${platform === "linux" ? "tar.gz" : "zip"}`,
  })),
};

// Importing with no #platforms element must not run the page script.
const { detectPlatform, render, formatSize } = await import("../econbench/static/site/landing.js");

assert.equal(detectPlatform("Mozilla/5.0 (Windows NT 10.0; Win64; x64)"), "windows");
assert.equal(detectPlatform("Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0)"), "macos");
assert.equal(detectPlatform("Mozilla/5.0 (X11; Linux x86_64)"), "linux");
assert.equal(detectPlatform("Mozilla/5.0 (Linux; Android 14)"), null);
assert.equal(formatSize(150 * 1024 * 1024), "150 MB");

// The visitor’s platform is offered first, with both Mac builds labeled.
let doc = page("Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0)");
const macArm = { ...manifest.files[1], arch: "arm64", url: manifest.files[1].url.replace("x86_64", "arm64") };
render({ ...manifest, files: [...manifest.files, macArm] }, "macos");
const cards = [...doc.querySelectorAll("#platforms > li")];
assert.equal(cards.length, 3);
assert.match(cards[0].textContent, /macOS/);
assert.ok(cards[0].classList.contains("recommended"));
assert.equal(doc.getElementById("primary-download").getAttribute("href"), "#downloads");
assert.match(cards[0].textContent, /Download Intel/);
assert.match(cards[0].textContent, /Download Apple silicon/);
assert.match(doc.body.textContent, new RegExp(digest));
assert.match(doc.getElementById("release-line").textContent, /Version 1\.2\.3/);
assert.equal(doc.getElementById("download-details").hidden, false);
assert.equal(doc.getElementById("verify-link").getAttribute("href"), manifest.releases_url);

// A private release page is omitted when no public release URL is configured.
doc = page("Mozilla/5.0 (X11; Linux x86_64)");
render({ ...manifest, available: false, version: null, files: [], releases_url: null }, "linux");
assert.match(doc.getElementById("release-line").textContent, /not been published/);
assert.equal(doc.querySelectorAll("#platforms > li").length, 0);
assert.ok(doc.getElementById("download-details").hidden);
assert.ok(doc.getElementById("verify-link").hidden);
assert.equal(doc.getElementById("primary-download").getAttribute("href"), "#downloads");
assert.match(doc.getElementById("primary-download").textContent, /desktop downloads/);
assert.ok(doc.getElementById("primary-note").hidden);

// Hostile manifest content is shown as text and never becomes a link target.
doc = page("Mozilla/5.0 (Windows NT 10.0)");
const hostile = {
  ...manifest,
  releases_url: "javascript:alert(1)",
  files: [
    {
      ...manifest.files[0],
      instructions: '<img src=x onerror="globalThis.pwned=1">',
      url: "javascript:alert(1)",
    },
  ],
};
render(hostile, "windows");
assert.equal(doc.querySelector("#platforms img"), null);
assert.match(doc.querySelector("#platforms").textContent, /<img src=x/);
assert.equal(globalThis.pwned, undefined);
for (const link of doc.querySelectorAll("a")) {
  assert.doesNotMatch(link.getAttribute("href") || "", /^javascript:/i);
}

// End to end: the page script fetches the manifest and renders on load.
doc = page("Mozilla/5.0 (X11; Linux x86_64)");
globalThis.fetch = async (url, options) => {
  assert.equal(url, "/downloads/manifest.json");
  assert.equal(options.credentials, "omit");
  return { ok: true, json: async () => manifest };
};
Object.defineProperty(globalThis, "navigator", {
  value: { userAgent: "Mozilla/5.0 (X11; Linux x86_64)" },
  configurable: true,
});
await import("../econbench/static/site/landing.js?run");
await new Promise((resolve) => setTimeout(resolve, 10));
assert.match(doc.querySelector("#platforms > li").textContent, /Linux/);

console.log("Landing page checks passed");
