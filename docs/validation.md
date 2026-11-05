# Validation record

Verified on 5 November 2026 using Python 3.12.14 and Node 24.22.1.

- `python -m pytest -q`: **90 tests passed**, including 23 parameterized subtests. Economic coverage includes ties, demand conservation, welfare accounting, independent counterfactual calculations, constrained logit references, simultaneous decisions, hidden-information isolation, signed fixed-grid regret, seed independence, and invariance of pre-shock learning to future interventions. Service coverage includes persistence, exports, invalid configurations, cancellation, failures, shared workspace authentication, malformed credentials and fail-closed hosting configuration.
- `ECONBENCH_PYTHON=.venv/bin/python npm run test:ui`: passed. Uses actual baseline simulation output and mocked HTTP responses in jsdom. Checks navigation, charts, seed/window selection, market and deployment controls, prompt editing, add/remove firm, submit/poll, saved studies, comparison, methodology and audit views.
- `node --check econbench/static/app.js`: passed.
- The full suite also passed after synchronizing the frozen runtime lockfile. The Render Blueprint passed validation against [Render’s official JSON schema](https://render.com/schema/render.yaml.json). Hosting checks do not provision a live Render account or service.
- Both CLI market examples completed. Logit references were approximately 1.472927 (competitive) and 1.924981 (joint-profit); the default two-firm homogeneous grid references were 0.100, 0.113 and 0.126.
- Six-matchup contender round robin completed, then resumed from matching results. Automated tests reject changed configurations, changed implementation fingerprints, incomplete trajectories and malformed checkpoints without initiating replacement calls.
- The Python distribution wheel built successfully and included all three static UI assets. Dependency lockfiles and a CI workflow are committed.

Live provider calls were not made. OpenAI, compatible-endpoint, Anthropic and
Ollama response handling was tested with controlled responses. Server-side
configuration readiness is not a successful model preflight. No browser-control
tool was available, so rendered appearance, real-browser accessibility and
responsive visual layout were not visually verified; DOM checks do not establish
those properties. No hosted deployment or institutional multi-user rollout was
performed.

The arenas use stylized, explicit market models. Validation of the mathematical
implementation does not establish calibration to a specific real industry,
reproduction of the source paper's estimates, or regulatory certification.
