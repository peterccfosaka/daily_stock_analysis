# V2.1 Step 13–14 research
Only the independent research CLI is changed. Existing reports, screening rules and production branches are not changed.

Benchmark resolution adds Yahoo HSTECH.HK (exact), AkShare Sina (exact HK index), and 3033.HK (explicit ETF proxy). Each source must cover all requested exchange sessions. Never stitch or fill. A user CSV is not independently verified. Provider availability is not guaranteed.

From the isolated worktree:
```sh
python -m unittest discover -s tools/shortline -v
python tools/shortline/shortline_research_v21.py --input reports/hk_portfolio_v21.json --output reports/hk_attribution_v21.json
python tools/shortline/shortline_research_v21.py --input reports/us_portfolio_v21.json --output reports/us_attribution_v21.json
python tools/shortline/shortline_research_v21.py --market hk --start 2026-06-01 --end 2026-11-30 --output reports/hk_experiments_v21.json
python tools/shortline/shortline_research_v21.py --market us --start 2026-06-01 --end 2026-11-30 --output reports/us_experiments_v21.json
```
Attribution is offline; experiments download free public data once per universe, cache original candidates and benchmark series, and replay full daily NAV for each fixed scenario. The baseline is the original portfolio algorithm and defaults (5 days, 2 ATR stop, 15+5 bps per side). Data revisions can cause differences from earlier saved reports. Top2 is a reduction of original top5, not reranking. Relative strength >0, non-defensive exact index regime and illustrative R/R >=1.5 are separate research hypotheses, not optimized thresholds or live gates. No verified exact benchmark warmup means no relative/regime scenario; user CSV and ETF proxies cannot enable these gates. Zero-cost is a diagnostic, not realistic execution. No AI or paid APIs. No guarantee of profitability; Step 15 must freeze hypotheses before new independent evaluation. Output filenames must be new.

New portfolio replays additionally record each trade's modeled entry and exit costs without changing the NAV calculation. Attribution reconciles net realized PnL and modeled costs; legacy JSON lacks per-trade costs and reports these as null. Per-strategy regime summaries use the prior signal session, never the exit date.
