# Validation record

Economic and service checks verified on 5 November 2026 using Python 3.12.14 and Node 24.22.1. UI refinements verified on 6 November 2026.

- `python -m pytest -q`: **111 tests passed**, including 23 parameterized subtests. Economic coverage includes ties, demand conservation, welfare accounting, independent counterfactual calculations, constrained logit references, simultaneous decisions, hidden-information isolation, signed fixed-grid regret, seed independence, and invariance of pre-shock learning to future interventions. Service coverage includes persistence, exports, invalid configurations, cancellation, failures, workspace authentication, personal-key isolation, HTTPS enforcement, key expiry/forgetting, ownership migration and fail-closed hosting configuration.
- `ECONBENCH_PYTHON=.venv/bin/python npm run test:ui`: passed. Uses actual baseline simulation output and mocked HTTP responses in jsdom. Checks navigation, charts, seed/window selection, all three personal-key forms, forgetting keys, no browser storage of keys, provider defaults, market/deployment controls, prompt editing, add/remove firm, submit/poll, saved studies, comparison, methodology and audits.
- `node --check econbench/static/app.js`: passed.
- The simplified UI also passed the DOM workflow with disclosure state preserved during provider/market changes, exact configuration preservation when opening settings, repetition counts mapped to reproducible seeds, updated call estimates, and automatic reveal of invalid hidden fields. Chromium browser checks completed a real conventional-learner study without provider calls and checked results, study setup and model connections at desktop (1440 px) and phone (390 px) widths, plus study setup on a tablet (768 px). Screenshots were visually inspected; those views had no horizontal page overflow or browser script errors. This is a focused browser check, not a comprehensive accessibility audit.
- The full suite also passed after synchronizing the frozen runtime lockfile. The Render Blueprint passed validation against [Render’s official JSON schema](https://render.com/schema/render.yaml.json). Hosting checks do not provision a live Render account or service.
- Both CLI market examples completed. Logit references were approximately 1.472927 (competitive) and 1.924981 (joint-profit); the default two-firm homogeneous grid references were 0.100, 0.113 and 0.126.
- Six-matchup contender round robin completed, then resumed from matching results. Automated tests reject changed configurations, changed implementation fingerprints, incomplete trajectories and malformed checkpoints without initiating replacement calls.
- The Python distribution wheel built successfully and included all three static UI assets. Dependency lockfiles and a CI workflow are committed.

Live provider calls were not made. OpenAI, Anthropic Claude, native Gemini, compatible-endpoint and
Ollama response handling was tested with controlled responses. Concurrent
accounts and a three-provider market execute against mocked transports, including
checks that no provider key reaches database files, exports or error messages. Server-side
configuration readiness is not a successful model preflight. No hosted deployment
or institutional multi-user rollout was performed.

The arenas use stylized, explicit market models. Validation of the mathematical
implementation does not establish calibration to a specific real industry,
reproduction of the source paper's estimates, or regulatory certification.
