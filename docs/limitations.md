# Known limitations and roadmap

## Limitations

- **CDC NWSS live sync is untested against the real API.** The connector targets the verified
  dataset `2ew6-ywp6` on `data.cdc.gov`, but that host was not reachable from the build
  environment, so only the file import path (same columns) and mocked responses are tested.
- **Other sources are file importers.** WOAH WAHIS, WHO GLASS, NCBI Pathogen Detection and IDSP have
  importers for files you download yourself; there is no live API connector for them yet.
- **LLM narrative runs offline by default.** Gemini and OpenRouter providers are implemented but
  were not exercised here because no keys were available.
- **Assay sensitivity and specificity in sampling are assumed defaults**, not measured values.
- **The research benchmark is synthetic.** No real-world validation has been done.
- **No graph neural networks or PyMC models.** Optional research dependencies are listed in
  `backend/requirements-research.txt` but are not used by the running system.
- **Playwright tests run in CI only**; they were written but could not be run in the build
  environment because no browser could be downloaded there.

## Roadmap

1. Run the CDC connector against the live API and pin its schema in tests.
2. Live connectors for WAHIS and NCBI where official APIs allow it.
3. Refresh tokens, SSO, and a Redis-backed rate limiter.
4. Larger benchmark runs and validation on historical data with confirmed events.
5. Hierarchical Bayesian models (PyMC) and spatial models as optional research modules.
