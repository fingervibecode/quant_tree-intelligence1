# Known issues and limitations

This document is deliberately candid. Nothing here is hidden behind a "LIVE" label in the UI.

## Data
- **Equity quotes come from Yahoo's unofficial chart endpoint.** The endpoint is undocumented, prices are delayed,
  and it can change or rate-limit without notice. It is labeled `DELAYED` everywhere and can be disabled with
  `QTI_ENABLE_YAHOO=false`. Finnhub (with a key) is the fallback.
- **No consensus forecasts.** Economic-calendar "expected" values and analyst EPS estimates need licensed data.
  They are shown as unavailable rather than invented. Forward P/E is unavailable for the same reason.
- **Fundamentals come from SEC XBRL filings.** Q4 is sometimes derived (annual minus Q1–Q3) and is flagged. TTM is
  refused when quarters are not contiguous. Foreign filers (20-F) and ETFs often have no data.
- **Order-book features are not model inputs.** Free providers offer no historical depth, so book snapshots are
  recorded live and shown alongside predictions, but are not used in training yet.
- **Correlations align on common trading days.** Crypto weekend returns are dropped, not merged, when paired
  with equities.
- **News relies on public RSS/Atom feeds only.** Paywalled content is not fetched. Publisher timestamps can lag.
  Some feeds (e.g. Nasdaq, Stooq) block automated clients and are excluded.

## Models
- **The crypto research target is narrow.** The target is whether the asset closes the current UTC hour above
  the hour's open. Out-of-sample skill mostly comes from the distance-to-reference feature, which the
  statistical baseline also uses. Compare against `brier_skill_vs_statistical_baseline` before reading
  anything into the headline Brier or AUC.
- **Stock ensemble weights are chosen on the same out-of-sample predictions they are evaluated on**, so the
  ensemble metric is mildly optimistic (stated in the UI). Per-model metrics are unbiased.
- **Backtests use modeled prices.** No historical quotes exist for the hourly research contracts, so the market
  price is modeled (fair value plus spread). Results are labeled HYPOTHETICAL and measure information beyond
  the baseline, not achievable profit.
- **The first model version of a family is activated automatically.** This gives the system a model at all. Every
  later version is a candidate until promoted explicitly through the shared-holdout rules (or forced, which is logged).

## Operations
- **Rate limiting is in memory, per process.** Use proxy or CDN limits with several replicas.
- **The scheduler runs inside the API process.** On hosts that sleep idle services, data collection pauses
  (see DEPLOYMENT.md).
- **Server-side fallbacks are not enabled for the optional Claude summaries.** If the model is unavailable, the
  app falls back to its rule-based analysis and records the error. The model id is configurable
  (`QTI_ANTHROPIC_MODEL`).
- **Tests do not use live data.** The pytest suite uses synthetic data and fakes. Live provider contract tests
  exist (`pytest -m network`) but are not part of the default run, so an upstream API change is caught only
  when you run them or by the runtime health monitoring.
- **Playwright e2e tests run with the backend stubbed or offline.** They verify that the UI renders, navigates and
  degrades honestly, not that end-to-end data is correct.
- **No authentication.** The app is single-user. Do not expose a deployment publicly with sensitive settings.
  Paper-trading endpoints are open to anyone who can reach the API. Put it behind your host's access controls
  or an auth proxy if needed.
