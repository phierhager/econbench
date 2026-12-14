// Renders the published desktop downloads. All text is inserted with
// textContent so manifest content can never become markup.

const ORDER = ["windows", "macos", "linux"];
const LABELS = { windows: "Windows", macos: "macOS", linux: "Linux" };

export function detectPlatform(userAgent = navigator.userAgent) {
  const ua = userAgent.toLowerCase();
  if (ua.includes("windows")) return "windows";
  if (ua.includes("mac os") || ua.includes("macintosh")) return "macos";
  if (ua.includes("linux") && !ua.includes("android")) return "linux";
  return null;
}

export function formatSize(bytes) {
  return `${(bytes / 1024 / 1024).toFixed(0)} MB`;
}

const el = (tag, className, text) => {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
};

// Only same-site download paths or HTTPS release pages are ever linked.
const safeUrl = (url) =>
  /^\/downloads\/[A-Za-z0-9._-]+$/.test(url) || /^https:\/\//.test(url) ? url : "#downloads";

function architecture(platform, arch) {
  if (platform === "macos") return arch === "arm64" ? "Apple silicon" : "Intel";
  return arch === "arm64" ? "ARM64" : "x86-64";
}

function card(platform, builds, releasesUrl, recommended) {
  const item = el("li", "platform" + (recommended ? " recommended" : ""));
  const head = el("div", "platform-head");
  head.append(el("h3", "", LABELS[platform]));
  if (recommended) head.append(el("span", "badge", "Your system"));
  item.append(head);
  if (!builds.length) {
    item.append(el("p", "muted", "No build published yet."));
    if (releasesUrl) {
      const link = el("a", "button secondary", "View releases");
      link.href = safeUrl(releasesUrl);
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      item.append(link);
    }
    return item;
  }
  item.append(el("p", "muted", builds[0].instructions));
  for (const build of builds) {
    const link = el("a", "button", `Download ${architecture(platform, build.arch)} · ${formatSize(build.size)}`);
    link.href = safeUrl(build.url);
    link.setAttribute("download", "");
    item.append(link);
    const sum = el("p", "checksum");
    sum.append(el("span", "", "SHA-256 "));
    sum.append(el("code", "", build.sha256));
    item.append(sum);
  }
  return item;
}

export function render(manifest, platform = detectPlatform()) {
  const list = document.getElementById("platforms");
  const line = document.getElementById("release-line");
  list.replaceChildren();
  line.textContent = manifest.available
    ? `Version ${manifest.version}, published ${new Date(manifest.published_at).toLocaleDateString()}.`
    : "Desktop builds have not been published on this server yet.";
  const ordered = platform ? [platform, ...ORDER.filter((p) => p !== platform)] : ORDER;
  if (manifest.available || manifest.releases_url) {
    for (const key of ordered) {
      const builds = manifest.files.filter((f) => f.platform === key);
      list.append(card(key, builds, manifest.releases_url, key === platform));
    }
  }
  document.getElementById("download-details").hidden = !manifest.available;
  const verify = document.getElementById("verify-link");
  verify.hidden = !manifest.releases_url;
  if (manifest.releases_url) verify.href = safeUrl(manifest.releases_url);
  const primary = document.getElementById("primary-download");
  const note = document.getElementById("primary-note");
  const builds = manifest.files.filter((f) => f.platform === platform);
  if (builds.length === 1 && platform !== "macos") {
    const [mine] = builds;
    primary.href = safeUrl(mine.url);
    primary.setAttribute("download", "");
    primary.textContent = `Download for ${LABELS[platform]}`;
    note.textContent = `Version ${manifest.version} · ${formatSize(mine.size)}`;
    note.hidden = false;
  } else {
    primary.href = "#downloads";
    primary.removeAttribute("download");
    primary.textContent = "See desktop downloads";
    note.textContent = "";
    note.hidden = true;
  }
}

async function main() {
  try {
    const response = await fetch("/downloads/manifest.json", { credentials: "omit" });
    if (!response.ok) throw new Error(String(response.status));
    render(await response.json());
  } catch {
    document.getElementById("release-line").textContent =
      "The download list is temporarily unavailable.";
  }
}

if (typeof document !== "undefined" && document.getElementById("platforms")) {
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", main);
  else main();
}
