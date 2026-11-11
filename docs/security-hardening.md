# Server security

EconBench is a research service. These measures reduce common risks but do not
establish that the application, VM or institution's network is secure against
every attack.

## Protections available without administrator access

- Named accounts can be restricted to particular server-funded providers.
  Personal provider keys and new experiment records are scoped to the login
  and browser cookie. Older records without browser ownership remain shared.
- Login attempts not already verified by the bounded in-memory cache are
  limited to 10 per minute per source, with IPv6 grouped by /64. Excess requests
  get 429 and Retry-After. The limiter uses ASGI's client address after trusted
  proxy processing, not caller-supplied headers. Already verified credentials
  can continue polling when another visitor on the same network hits the limit.
- New passwords must have at least 16 characters. Account files store randomly
  salted PBKDF2-HMAC-SHA256 hashes with 600,000 iterations. Only keyed fingerprints
  of successful credentials are cached for five minutes (maximum 256 entries).
  Editing a password hash invalidates its previous cached verification.
- The CLI uses umask 077. New data directories and results are private, and
  request bodies are bounded at 2 MiB, including streamed bodies without a
  Content-Length. Uvicorn has a 100-connection/task concurrency limit and a
  bounded connection backlog. Run a single server process.
- HTTPS responses include HSTS for this hostname only, a content security policy,
  frame restrictions and browser feature restrictions. The app's default bind
  address remains loopback. Authentication failures remain visible in logs.

- The public landing page, its assets, `/downloads/*` and `/healthz` are the
  only paths reachable without login, and only with `GET`/`HEAD`. Ambiguous
  paths (`..`, `//`, backslashes, hidden files) are never public. Public pages
  use a stricter content security policy with no inline styles or scripts.
  They set no cookies, and their script inserts manifest text only as text.
- Downloads are served only when they are listed in a validated manifest,
  are regular files inside the downloads folder, and still have their published
  size. `publish-downloads --checksums SHA256SUMS` refuses archives that do not
  match the release checksums.
- Interactive API documentation (`/docs`, `/redoc`, `/openapi.json`) is
  disabled. Responses also set `Cross-Origin-Opener-Policy` and
  `Cross-Origin-Resource-Policy` to `same-origin`.
- Failed experiments log a redacted traceback for the operator. Users still
  see only a generic message.
- CI pins every third-party GitHub Action to a commit SHA, gives workflows
  read-only repository tokens, and grants release-writing permission only to
  the tagged-release job. Desktop security is described in
  [desktop programs](desktop.md#security-model-of-the-desktop-program).

The in-memory limiter resets on restart and does not prevent all distributed
password guessing or denial of service. Strong unique passwords remain necessary.
Institutional SSO/MFA or VPN restrictions provide additional protection. A funded
login can make paid model calls; set appropriate provider-side billing controls.

## Password changes

From the repository directory:

```sh
.venv/bin/python scripts/configure_accounts.py --reset-passwords
```

This prompts for both existing accounts without changing their usernames or
provider permissions. Passwords never appear in shell history or command output.
Use four or more randomly chosen words and store them in a password manager.
Do not directly replace a `password_hash` with a plaintext password.

## Apache changes requiring sudo

The helper is specific to this VM's existing virtual hosts. Preview:

```sh
python3 scripts/harden_apache.py
```

Apply from the repository directory:

```sh
sudo python3 scripts/harden_apache.py --apply
```

It redirects the default HTTP site to `https://econbench.example.org`,
adds that HTTPS hostname as an explicit alias, strips caller-supplied forwarding
chains before Apache adds the actual peer, and adds a 2 MiB request limit and
security headers. It preserves the existing certificate paths and proxy target.
Original configuration is backed up under `/etc/apache2/econbench-backups/`.
It tests configuration before and after changes, reloads gracefully, and restores
the old files if validation or reload fails.

Coordinate with IT so these edits are retained in their Ansible configuration.
The helper does not change SSH, firewall rules, institutional certificate renewal
or who is permitted to visit the site. Restricting the site to TUM/VPN users is an
access policy decision and should use IT's actual approved networks.

After applying, verify HTTP redirects and HTTPS still requires login:

```sh
curl -I http://econbench.example.org/
curl -I https://econbench.example.org/
```

Expected statuses are 301 and 401 respectively, or temporarily 429 if your source
has exceeded the login-attempt limit. Keep valid login credentials out of curl
command arguments and shell history.

## Maintenance

The VM's unattended-upgrades service was enabled and active when checked on
2026-11-10. System package and firewall administration require sudo. The project's
installed Python environment was audited with pip-audit; pip was upgraded to 26.3
and a repeat audit reported no known vulnerabilities. That result is time-bound
and does not inspect application logic or unknown vulnerabilities.

Keep dependency audit tooling separate from the runtime environment, and repeat
audits after dependency changes or newly published advisories. Keep private
backups of important research results outside this VM.

References: [OWASP authentication guidance](https://cheatsheetseries.owasp.org/cheatsheets/Authentication_Cheat_Sheet.html),
[OWASP password storage](https://cheatsheetseries.owasp.org/cheatsheets/Password_Storage_Cheat_Sheet.html),
[Apache redirect documentation](https://httpd.apache.org/docs/2.4/rewrite/remapping.html).
