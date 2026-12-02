"""Daily marked-to-market research simulation. No AI, broker, or live orders."""
import argparse
import json
import math
from datetime import date, datetime, time, timedelta
from pathlib import Path
from statistics import mean, stdev
from zoneinfo import ZoneInfo

import pandas as pd
from shortline_benchmark_sources import INDEXES, resolve
from shortline_signal_study import normalize, adjusted_price, MODES
from shortline_exit_v21 import EXIT_MODES, exit_fill, next_stop
from hk_us_pullback import POOLS, TZ, scan, symbol, completed_cutoff


def metrics(initial, navs, pnls):
    prev, peak, dd, returns = initial, initial, 0., []
    for nav in navs:
        returns.append(nav/prev-1)
        prev, peak = nav, max(peak, nav)
        dd = min(dd, nav/peak-1)
    avg = mean(returns) if returns else 0.
    sd = stdev(returns) if len(returns) > 1 else 0.
    downside = math.sqrt(mean(min(0., r)**2 for r in returns)) if returns else 0.
    losses = -sum(p for p in pnls if p < 0)
    return {"terminal_return": prev/initial-1, "max_drawdown": -dd,
            "sharpe": avg/sd*math.sqrt(252) if sd else None,
            "sortino": avg/downside*math.sqrt(252) if downside else None,
            "profit_factor": sum(p for p in pnls if p > 0)/losses if losses else None,
            "win_rate": mean(p > 0 for p in pnls) if pnls else None,
            "trades": len(pnls), "daily_observations": len(returns)}


def simulate(sessions, frames, signal_fn, capital=100000., fraction=.1,
             max_positions=5, hold=5, fee_bps=15., slippage_bps=5., stop_atr=None,
             exit_mode=None):
    days = list(sessions)
    if days != sorted(set(days)) or not days or not all(math.isfinite(x) for x in
        (capital, fraction, fee_bps, slippage_bps)) or not (capital > 0 and 0 < fraction <= 1
        and 1 <= max_positions <= 20 and 1 <= hold <= 20
        and 0 <= fee_bps <= 1000 and 0 <= slippage_bps <= 1000):
        raise ValueError("invalid calendar or parameters")
    if stop_atr is not None and (not math.isfinite(stop_atr) or not .5 <= stop_atr <= 5):
        raise ValueError("invalid stop ATR")
    if exit_mode is not None and (exit_mode not in EXIT_MODES or stop_atr != 2):
        raise ValueError("exit research requires fixed 2 ATR baseline stop")
    fee, slip = fee_bps/10000, slippage_bps/10000
    cash, active, pending, ledger, trades, skips = capital, {}, [], [], [], {}
    realized = costs = 0.
    def skip(reason):
        skips[reason] = skips.get(reason, 0)+1
    def get(ticker, day, field):
        return adjusted_price(frames[ticker], day, field)
    for i, day in enumerate(days):
        # Allocate from previous close NAV; never use today's close to size an open.
        prior_nav = ledger[-1]["nav"] if ledger else capital
        for row in pending:
            ticker = row["symbol"]
            if ticker in active:
                skip("duplicate_open_symbol")
                continue
            if len(active) >= max_positions:
                skip("position_limit")
                continue
            op = get(ticker, day, "Open")
            if op is None:
                skip("missing_entry")
                continue
            amount = min(prior_nav*fraction, cash)
            if amount <= 0:
                skip("insufficient_cash")
                continue
            stop = None
            if stop_atr is not None:
                atr = row.get("atr_adjusted")
                if atr is None or not math.isfinite(atr) or atr <= 0 or op-stop_atr*atr <= 0:
                    skip("invalid_stop_input")
                    continue
                stop = op-stop_atr*atr
            fill = op*(1+slip)
            units = amount/(fill*(1+fee))
            entry_cost = units*(fill-op+fill*fee)
            costs += entry_cost
            cash -= amount
            active[ticker] = {"units": units, "cost": amount, "entry_date": str(day),
                              "strategy": row["strategy"], "exit_i": i+hold-1, "stop": stop,
                              "entry_cost": entry_cost, "entry_price": op,
                              "atr": row.get("atr_adjusted"),
                              "target": op+2*atr if exit_mode == "take_profit_2atr" else None}
        holdings = []
        for ticker, pos in list(active.items()):
            mark = get(ticker, day, "Close")
            if mark is None:
                # Do not hide missing held prices or select trades by future availability.
                raise ValueError(f"missing held close {ticker} {day}; backtest invalid")
            units = pos["units"]
            exit_price, reason = mark, "time_exit" if i == pos["exit_i"] else None
            if pos["stop"] is not None:
                op, hi, lo = (get(ticker, day, k) for k in ("Open", "High", "Low"))
                if any(v is None for v in (op, hi, lo)) or not lo <= min(op, mark) <= max(op, mark) <= hi:
                    raise ValueError(f"invalid held OHLC {ticker} {day}; backtest invalid")
                price, exit_reason = exit_fill(op, hi, lo, pos["stop"], pos["target"])
                if exit_reason is not None:
                    exit_price, reason = price, exit_reason
                elif exit_mode is not None and reason is None:
                    pos["stop"] = next_stop(exit_mode, pos["stop"], pos["entry_price"], pos["atr"], mark)
            if reason is not None:
                fill = exit_price*(1-slip)
                proceeds = units*fill*(1-fee)
                exit_cost = units*(exit_price-fill+fill*fee)
                costs += exit_cost
                pnl = proceeds-pos["cost"]
                cash += proceeds
                realized += pnl
                trades.append({"symbol": ticker, "strategy": pos["strategy"],
                    "entry_date": pos["entry_date"], "exit_date": str(day),
                    "allocated": pos["cost"], "realized_pnl": pnl, "exit_reason": reason,
                    "modeled_cost": pos["entry_cost"]+exit_cost})
                del active[ticker]
            else:
                holdings.append({"symbol": ticker, "market_value": units*mark,
                    "cost_basis": pos["cost"], "adjusted_close": mark,
                    "unrealized_pnl": units*mark-pos["cost"]})
        mv = sum(p["market_value"] for p in holdings)
        nav = cash+mv
        if not math.isfinite(nav) or nav <= 0:
            raise ValueError("invalid NAV")
        ledger.append({"date": str(day), "cash": cash, "market_value": mv, "nav": nav,
                       "daily_pnl": nav-prior_nav, "realized_pnl": realized,
                       "unrealized_pnl": sum(p["unrealized_pnl"] for p in holdings),
                       "holdings": holdings})
        # Signal at close, enter next session. Last eligible signal must allow full hold.
        pending = signal_fn(day) if i+hold < len(days) else []
    if active:
        raise AssertionError("unclosed positions")
    peak = capital
    for row in ledger:
        peak = max(peak, row["nav"])
        row["drawdown"] = row["nav"]/peak-1
    return {"metrics": metrics(capital, [r["nav"] for r in ledger],
                                [r["realized_pnl"] for r in trades]),
            "daily": ledger, "trades": trades, "skipped": skips, "modeled_costs": costs}


def calendar(market, start, end):
    import exchange_calendars as xc
    cal = xc.get_calendar({"hk": "XHKG", "us": "XNYS"}[market])
    return [d.date() for d in cal.sessions_in_range(str(start), str(end))]


def study(market, frames, sessions, mode="auto", limit=5, csv_dir=None,
          scanner=scan, resolver=resolve, **settings):
    frames = {symbol(k, market): normalize(v) for k,v in frames.items()}
    if not 1 <= len(frames) <= 60 or mode not in MODES or not 1 <= limit <= 20:
        raise ValueError("invalid universe or strategy")
    coverage = []
    def signals(day):
        past = {k: f.loc[f.index <= day].tail(90) if day in f.index else pd.DataFrame()
                for k,f in frames.items()}
        def download(batch, **kwargs):
            return pd.concat({k: past[k] for k in batch}, axis=1)
        now = datetime.combine(day, time(17), tzinfo=ZoneInfo(TZ[market]))
        result = scanner(market, list(frames), limit, now, download,
                         adaptive=mode=="auto", strategy=MODES[mode])
        ratio = result["valid_data_count"]/len(frames)
        coverage.append({"date": str(day), "coverage": ratio})
        if ratio < .8:
            return []
        rows = []
        for r in result["candidates"]:
            if r["bar_date"] != str(day) or r.get("signal") != "qualified":
                continue
            row = dict(r)
            if settings.get("stop_atr") is not None:
                try:
                    f = past[row["symbol"]]
                    adj = adjusted_price(f, day, "Close")
                    raw = float(f.loc[day, "Close"])
                    row["atr_adjusted"] = float(row["atr14_raw"])*adj/raw
                except (TypeError, ValueError, KeyError, OverflowError, ZeroDivisionError):
                    row["atr_adjusted"] = None
            rows.append(row)
        return rows
    result = simulate(sessions, frames, signals, **settings)
    initial = settings.get("capital", 100000.)
    benchmarks = {}
    for index in INDEXES[market]:
        f, meta = resolver(market, index, sessions, csv_dir)
        if f is not None:
            base = float(f.loc[sessions[0], "Close"])
            series = [initial*float(f.loc[d, "Close"])/base for d in sessions]
            meta["daily"] = [{"date": str(d), "nav": v} for d,v in zip(sessions, series)]
            meta["metrics"] = metrics(initial, series, [])
            meta["excess_terminal_return"] = result["metrics"]["terminal_return"]-meta["metrics"]["terminal_return"]
        benchmarks[index] = meta
    good = sum(r["coverage"] >= .8 for r in coverage)
    status = ("no_eligible_sessions" if not coverage else "insufficient_coverage" if not good else
              "partial_data" if good != len(coverage) or result["skipped"].get("missing_entry") or
              any(m["status"] == "unavailable" for m in benchmarks.values()) else "complete")
    return {"kind": "daily_portfolio_research_v21", "market": market, "mode": mode,
            "status": status, "settings": settings, "limit": limit, "coverage": coverage,
            "benchmarks": benchmarks, **result,
            "limitations": ["current curated universe; survivorship bias",
                "adjusted fractional units, not actual shares or board lots; dividends/splits implicit",
                "fixed holding period; optional entry-based ATR stop, gaps at open; no same-day proceeds reuse",
                "fees and slippage are illustrative per side, no market impact or cash interest",
                "Sharpe/Sortino use zero risk-free rate and 252 sessions; no-loss profit factor is null",
                "benchmark is gross unadjusted price return; ETF proxy is not its index",
                "historical research, not independent holdout or profitability evidence"]}


def download_frames(market, start, end):
    import yfinance as yf
    frames = {}
    codes = [symbol(t, market) for t in POOLS[market]]
    for i in range(0, len(codes), 10):
        batch = codes[i:i+10]
        try:
            data = yf.download(batch, start=str(start-timedelta(days=180)),
                end=str(end+timedelta(days=1)), interval="1d", auto_adjust=False,
                group_by="ticker", threads=False, progress=False, timeout=15)
        except Exception:
            data = pd.DataFrame()
        for ticker in batch:
            frames[ticker] = data[ticker] if isinstance(data.columns, pd.MultiIndex) and ticker in data.columns.get_level_values(0) else pd.DataFrame()
    return frames


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--market", choices=POOLS, required=True)
    p.add_argument("--mode", choices=MODES, default="auto")
    p.add_argument("--start", type=date.fromisoformat, required=True)
    p.add_argument("--end", type=date.fromisoformat, required=True)
    p.add_argument("--hold", type=int, default=5)
    p.add_argument("--capital", type=float, default=100000.)
    p.add_argument("--fraction", type=float, default=.1)
    p.add_argument("--max-positions", type=int, default=5)
    p.add_argument("--fee-bps", type=float, default=15.)
    p.add_argument("--slippage-bps", type=float, default=5.)
    p.add_argument("--stop-atr", type=float, help="Optional fixed entry-based ATR stop, e.g. 2")
    p.add_argument("--benchmark-csv-dir")
    p.add_argument("--output", required=True)
    a = p.parse_args()
    if not 0 <= (a.end-a.start).days <= 366 or a.end > completed_cutoff(a.market):
        p.error("use a completed interval no longer than 366 days")
    frames = download_frames(a.market, a.start, a.end)
    out = study(a.market, frames, calendar(a.market, a.start, a.end), a.mode,
                csv_dir=a.benchmark_csv_dir, capital=a.capital, fraction=a.fraction,
                max_positions=a.max_positions, hold=a.hold, fee_bps=a.fee_bps,
                slippage_bps=a.slippage_bps, stop_atr=a.stop_atr)
    path = Path(a.output)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(out, indent=2, allow_nan=False)+"\n", encoding="utf-8")
    pd.DataFrame([{k:v for k,v in r.items() if k!="holdings"} for r in out["daily"]]).to_csv(path.with_suffix(".csv"), index=False)
    print(json.dumps({"status": out["status"], "metrics": out["metrics"], "skipped": out["skipped"],
        "modeled_costs": out["modeled_costs"],
        "benchmarks": {k:{x:y for x,y in v.items() if x!="daily"} for k,v in out["benchmarks"].items()},
        "coverage_days_below_80pct": sum(r["coverage"]<.8 for r in out["coverage"])}, indent=2))


if __name__ == "__main__":
    main()
