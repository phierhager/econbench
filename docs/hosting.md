# Optional paid hosting on Render

**For a no-subscription setup on the chair server or a free temporary demo, start with the [SSH and free hosting guide](self-hosting.md).** The configuration below is the paid managed-hosting option.

Use the [Render deployment button](https://render.com/deploy?repo=https://github.com/phierhager/econbench) to deploy the existing Python application. The committed [Blueprint](../render.yaml) configures one web service, HTTPS, a shared workspace login, and a persistent disk for experiment records. GitHub Pages serves static files and cannot execute the Python engine or store provider credentials for server-side requests.

The repository can remain private. Render supports [Deploy buttons with private GitHub repositories](https://render.com/docs/deploy-to-render) after you grant its GitHub App access to that repository. **The Blueprint provisions a paid service and a persistent disk.** Review Render's quoted cost before creating the resources. No Render account or deployment is created by committing this configuration.

## Deploy

1. Open [Deploy to Render](https://render.com/deploy?repo=https://github.com/phierhager/econbench) and sign in or create a Render account.
2. Connect GitHub and grant the Render GitHub App access to `phierhager/econbench`. If the deployment button cannot find the private repository, open **Render Dashboard → New → Blueprint**, connect that repository, and use `render.yaml` on `main`.
3. Review the proposed service and disk and create the Blueprint. The initial service is the smallest paid compute plan (`0.5c-512mb`) with a 1 GB disk in Frankfurt. Choose more memory for larger runs; runtime memory depends on periods, firms, seeds, retained calls and concurrent jobs.
4. Wait for the service to become live. Render supplies its actual HTTPS URL in the dashboard. The service name can acquire a suffix, so use the returned URL rather than assuming a hostname.
5. In the service's **Environment** settings, retrieve the generated `ECONBENCH_PASSWORD`, or set a strong replacement and choose **Save and deploy**. The default username is **`econbench`**. Opening the URL presents the browser's standard username/password dialog.
6. Visitors can attach their own OpenAI, Claude or Gemini developer key in **Models & API keys**. Configure the actual trusted HTTPS ingress proxy addresses in `FORWARDED_ALLOW_IPS` if the backend does not recognize HTTPS. Do not broadly trust client-supplied forwarding headers. If you intentionally want a shared provider account instead, set its environment key and `ECONBENCH_ALLOW_SERVER_KEYS=true`. Conventional learners require no provider key. Local Ollama is not provisioned by this service; `localhost` on Render is not your laptop. See [personal-key security](personal-api-keys.md).
7. Open the hosted UI, run a short conventional-learner study, and verify it remains in the experiment library after restarting the service. Then test a short LLM run with the chosen model before launching a large study. Configuration readiness is not a successful provider preflight.

Keys remain in Render's server environment. Do not put them in the repository, browser code, experiment JSON, or URL. Share the workspace URL and login only with collaborators authorized to run experiments against those accounts.

## What is protected and persisted

`ECONBENCH_PASSWORD` protects the UI, static assets and API. `ECONBENCH_REQUIRE_AUTH=true` makes a missing password fail closed instead of exposing the service. `/healthz` remains public for Render's health checks and reveals only basic availability/configuration health. This is a **shared workspace password**, not individual accounts, per-user storage isolation, or per-user spending limits.

Completed results, SQLite metadata and saved configurations live beneath `/var/data/econbench`, on the disk mounted by the Blueprint. The app runs one process and one service instance because its SQLite registry and thread executor are local to that process. Do not add Uvicorn workers or horizontal replicas without replacing the queue and storage architecture.

An interrupted or cancelled run is not published as completed evidence. A disk-backed replacement deploy can interrupt active experiments; wait for runs to finish before deploying or restarting. Completed results survive when the disk is retained. Download important JSON/CSV audits and back up the data directory; deleting the service's disk deletes that data. The included disk is finite, and the app does not automatically prune audit files.

Automatic application deployments on Git pushes are disabled (`autoDeployTrigger: "off"`) so a source update does not unexpectedly interrupt research runs. A Render operator can deploy a selected commit manually when the workspace is idle. Blueprint/environment updates may also trigger a deployment; review the dashboard action before applying them.

## Local password testing

```sh
export ECONBENCH_USERNAME=econbench
export ECONBENCH_PASSWORD='choose-a-local-test-password'
export ECONBENCH_REQUIRE_AUTH=true
uv run econbench serve
```

This local URL is plain HTTP on loopback. Internet deployment should use the HTTPS endpoint provided by the host. Remove the environment settings to restore the original unauthenticated local-only workflow.

## Other hosts

A Python web service or VM on Railway, Fly.io, Azure, AWS, GCP or an institutional server can run the same package. It needs a public HTTPS endpoint, a writable persistent data directory, secret environment variables, and a single long-lived process. Use the same password gate or put the service behind institutional SSO. The Blueprint validates against Render’s official schema; these checks do not provision a live Render service. Other providers are not provisioned here.

See Render's [Blueprint specification](https://render.com/docs/blueprint-spec), [persistent disks](https://render.com/docs/disks), and [environment-variable documentation](https://render.com/docs/configure-environment-variables) for the provider-side controls.
