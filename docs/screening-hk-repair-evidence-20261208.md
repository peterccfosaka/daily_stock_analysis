# HK repair reference evidence — 2026-12-08

Research evidence only. This is not an OHLC correction or a frozen backtest report.
Neither instrument is promoted to strategy eligibility.

## 0762.HK — 2026-10-22

HKEX daily quotation (indexed row):
https://www.hkex.com.hk/chi/stat/smstat/dayquot/d261022c.htm
HKD day high 5.36, low 5.245, close 5.265, traded shares 24,404,701.
The previous close is not the session opening price. The page could not be fully
retrieved in this session; the indexed exchange row corroborates HLCV only.
Yahoo reported opening 5.370 (above the day high). The prior repair proposed 5.36.
A third-party rounded quotation is not proof of the exact opening or adjustment basis.
Opening, adjustment basis and session equivalence remain unverified.

## 0316.HK — 2026-10-26

FT historical quotation:
https://markets.ft.markitdigital.com/data/equities/tearsheet/historical?s=316%3AHKG
Indexed row: Open 151.10, High 153.70, Low 150.60, Close 153.10, Volume 476368.
Also corroborated to displayed precision by Investing.com:
https://pl.investing.com/equities/ooil-historical-data
These are third-party quotes; underlying feeds may overlap. Prior Yahoo repair
proposed different openings (151.10 and 151.40 in different runs); the latter does
not match the FT opening. No independently verified adjustment/session equivalence.
Official HKEX report URL located but target row was not retrieved:
https://www.hkex.com.hk/chi/stat/smstat/dayquot/d261026c.htm

## Decision

Both cases remain provisional, strategy_eligible=false. No raw or adjusted
series is overwritten. Do not use the first Automatch Direct sale as an
official daily opening. Obtain independently verified raw OHLCV and equivalent
adjustment/session definitions before changing eligibility.

Previous DataCedar acceptance run lacked a configured reference credential.
Current credential presence and account allowance remain unknown.
