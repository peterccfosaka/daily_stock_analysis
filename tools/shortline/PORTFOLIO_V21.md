# V2.1 Step 11–12: daily portfolio research
This is an isolated CLI research module. It does not alter the existing live screener, Telegram, AI configuration or old signal/capital reports.

Run from repository root with the already installed V2 Python environment:
```sh
python -m unittest discover -s tools/shortline -v
python tools/shortline/shortline_portfolio_v21.py --market hk --start 2026-06-01 --end 2026-11-30 --hold 5 --stop-atr 2 --output reports/hk_portfolio_v21.json
python tools/shortline/shortline_portfolio_v21.py --market us --start 2026-06-01 --end 2026-11-30 --hold 5 --stop-atr 2 --output reports/us_portfolio_v21.json
```

Omit --stop-atr for the fixed-horizon baseline. Use --mode pullback, breakout, recovery or auto. Defaults: 100000 local currency, 10% previous-close NAV per entry (capped at cash), five concurrent positions, 15 bps fee plus 5 bps slippage each side. These are illustrative, not broker quotations. JSON includes daily holdings, cash, NAV, drawdown, trades, benchmark provenance and coverage. CSV includes daily aggregate ledger. Sharpe and Sortino annualize daily returns using 252 sessions and zero risk-free rate; undefined ratios are null. Drawdown in metrics is positive magnitude; daily drawdown is negative or zero.

Benchmark priority: Yahoo exact index, AkShare East Money exact HK index, optional user CSV, then explicitly labeled ETF proxy. CSV directory may contain HSI.csv, HSTECH.csv, GSPC.csv, IXIC.csv with Date,Open,Close. Each series must cover the full exchange-calendar interval; no filling, stitching or silent substitution. Proxy is not index data. This does not change the legacy walk-forward study, which still requires its exact primary index.

A missing entry is skipped and logged; a missing held close or invalid held stop OHLC invalidates the run. Low stock coverage prevents entries and is reported; cash-only results from insufficient data are not valid profitability evidence. No API key, LLM, news, brokerage, or live order calls. Network data availability and free service limits are not guaranteed. Historical universe selection, retrospective adjusted prices, fractional units, modeled fills and lack of independent validation remain limitations. iPad visualization and independent sample validation are separate next steps.
