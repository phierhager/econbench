# Personal model keys and private browser workspaces

Open **Models & API keys** in EconBench to attach an OpenAI, Anthropic Claude or
Google Gemini **developer API key**. A chat-product subscription is not an API
key. Connecting a key makes no provider request and does not verify model access.
Configure a short experiment to check the requested model before a large study.

The application sends keys to its Python backend over HTTPS, and the backend
calls the selected provider at its fixed official endpoint. Loopback addresses
are also supported for local development and SSH port forwarding. Keys are sent
in a JSON request body to `/api/credentials`, never in URLs or model prompts.
The application does not place them in localStorage, sessionStorage, SQLite,
experiment configurations, audit exports or application error messages.

Each browser has an independent random HttpOnly, host-only, SameSite=Strict
cookie. On HTTPS hosts it is Secure and uses the `__Host-` prefix. The server
stores only a digest of that cookie as the owner of a new experiment. Other
browser identities cannot list, read, export or cancel those new studies. This
is browser isolation, not named accounts or institutional SSO. Historical
pre-upgrade studies remain shared and are labeled as older shared studies.

Personal keys live only in process memory and expire for **new launches after
one hour**. Expired registry entries are cleaned on access and periodically by
the running server. Restarting the server forgets them. A launched job keeps a
runtime copy until it ends; closing a tab does not cancel a job. **Forget key**
also requests cancellation of your active or queued runs using that key. A
provider request already in flight may finish and incur charges. Replacing a
key applies to new runs. Forgetting it here does not revoke it at the provider.

The browser identity lasts 30 days after its last use. Export important evidence
before clearing cookies, changing browsers or leaving the workspace unused for
that long. Experiment files remain on the server's configured data directory;
loss of a browser cookie does not erase those files. Server restarts preserve
completed records but forget all personal keys.

## Trust and billing

You must trust the operator and machine hosting EconBench. The server necessarily
handles plaintext credentials in memory while making API calls; this design does
not hide them from a server administrator or guarantee cryptographic erasure from
RAM, swap or an administrator's instrumentation. Operators must not enable
request-body logging for the credential endpoint. Ordinary application access
logs contain paths, not credential bodies. Use provider account controls for
usage limits or alerts where available. API charges are separate from hosting.

Keys are injected into each run explicitly; the application never changes
process-wide environment variables to impersonate a visitor. Different visitors
can run concurrently with different provider accounts. A failed personal key
never silently falls back to a server key. Known credentials accidentally echoed
by a provider are redacted from persisted results, and the provenance marks that
redaction. Pasting an attached key into a study name or prompt is rejected.

Shared server credentials are **disabled in the web API by default**. An operator
can opt in with `ECONBENCH_ALLOW_SERVER_KEYS=true`; the UI then labels the billing
source as a shared server account. An attached personal key takes precedence.
The CLI and round-robin runner continue to use the operator's environment keys.
Ollama and custom compatible endpoints remain operator-configured connections;
visitors cannot supply arbitrary endpoint URLs with their personal keys.

## HTTPS gateways

EconBench requires the backend request to be recognized as HTTPS before accepting
remote personal keys. An `Origin` or an untrusted `X-Forwarded-Proto` header alone
cannot bypass the check. A TLS-terminating gateway must preserve the public Host
and set the appropriate forwarded protocol. Configure Uvicorn's
`FORWARDED_ALLOW_IPS` with the actual trusted proxy addresses or CIDRs, as explained
in its [proxy-header settings](https://uvicorn.dev/settings/). Do not trust
arbitrary clients to declare their own connection secure. A localhost reverse
proxy or SSH-forwarded localhost connection is supported. The Render operator
must likewise configure the actual ingress proxy trust if the backend otherwise
sees HTTP. No wildcard proxy trust is added by the repository.

## Model settings and evidence

The UI includes native provider choices, editable exact model identifiers,
optional temperature and an output-token limit. Empty temperature means provider
default, and is omitted from the request. Known newer Claude/Gemini generations
reject nonempty temperature here rather than silently ignoring a displayed
setting. The token limit can include model thinking; it is not a dollar estimate.

Claude uses [native JSON outputs](https://platform.claude.com/docs/en/build-with-claude/structured-outputs)
so adaptive-thinking models do not require an incompatible forced tool call.
Unsupported schema range/length constraints are sent as descriptions and still
validated strictly by EconBench. Audits retain both full and transmitted schemas.
Gemini uses the documented [generateContent API](https://ai.google.dev/api/generate-content)
with JSON schema and an `x-goog-api-key` header. Only the final structured policy
is retained; private thinking blocks are excluded. OpenAI uses Responses JSON
schema. Invalid, refused or incomplete responses fail the run without fallback.

Tests cover simultaneous personal accounts, all three provider request paths,
validation/error redaction, expiry, forgetting/cancellation, cookie attributes,
HTTPS checks, ownership migration and exports. Provider calls are mocked in
these tests: live account access and model availability still need a short run
with the user's own credentials.
