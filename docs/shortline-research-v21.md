# V2.1 iPad research dashboard (Step 17A–E)

The HK/US screening page now includes a read-only research panel. Enable the existing screening feature, open Stock Screening and choose HK or US in the Research Dashboard. Tap Load saved reports. No new provider, dependency, paid service, scheduled run, trading action or strategy promotion is introduced. Existing screening and AI analysis actions are unchanged.

GET /api/v1/screening/pilot/research?market=hk (or us) uses the existing screening enablement and API authentication configuration. Keep the Codespaces forwarded port private. The server must run from the V2.1 checkout containing its own reports directory; reports are not copied from another checkout or pushed to GitHub. Report names are fixed and the API only projects selected fields. Missing/invalid files and partial source coverage remain explicit. No API key is returned. Files are never changed, and there is no upload or arbitrary path parameter.

Report filenames are {hk,us}_portfolio_v21.json, _attribution_v21.json, _diagnosis_v21.json, _experiments_v21.json, _entry_v21.json, _exit_v21.json, _regime_v21.json, _walkforward2_v21.json, _cost_stress_v21.json, _cost_diagnostic_v21.json; HK additionally uses hk_ohlc_verify4_v21.json and hk_ohlc_overlay_v21.json. Legacy diagnosis files do not contain market metadata; their market is assigned only by fixed local filename. Reports are separate saved snapshots, not a guarantee of a common data version. Legacy per-trade costs remain null. Indices are gross price benchmarks, not portfolio total returns. Zero-trade cash outcomes are not evidence of profitability.

NAV, cash, daily marked positions, drawdown, benchmark source/status, risk ratios, attribution, fixed scenarios, and quality results are displayed as saved. The prospective protocol is read from shortline_holdout_v21.py and never altered. After the protocol's earliest UTC assessment date, a locally saved {hk,us}_holdout_v21.json with matching protocol can be read and assessed without running the strategy. This is not proof of point-in-time provenance or authorization to trade. There is no live promotion.

Verification in the isolated checkout:
- python -m unittest discover -s tests -p test_shortline_research_view.py -v
- python -m unittest discover -s tools/shortline -v
- cd apps/dsa-web && npm test -- ShortlineResearch.test.tsx && npm run build
- Start the existing V2.1 backend and web app using the existing local configuration. With private port forwarding, verify both markets, missing report behaviour, data source statuses and that refresh makes only a GET request. Test iPad Safari portrait and landscape, horizontal table scrolling, large touch targets and existing screening. No production merge or screenshots committed.
