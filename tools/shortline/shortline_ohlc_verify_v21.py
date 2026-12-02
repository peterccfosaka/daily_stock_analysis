"""Step 16C.4: compare audited HK bars against provider feeds, including opt-in DataCedar.
Evidence only; no historical data mutation, no gate changes, no trading.
"""
import argparse
import contextlib
import json
import math
import os
import time
import re
import subprocess
import sys
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from pathlib import Path

FIELDS = ("Open", "High", "Low", "Close")
PROVIDERS = ("akshare_sina", "akshare_eastmoney", "tencent_raw", "datacedar_raw")
MAX_DATACEDAR_REQUESTS = 4  # per invocation; no retries or paid fallback
TOL = 0.0001  # floating representation only, not a tick allowance


def number(value):
    try:
        v = float(value)
        return v if math.isfinite(v) and v > 0 else None
    except (ValueError, TypeError, OverflowError):
        return None


def prices(row):
    return {k: number(row.get(k)) for k in FIELDS}


def valid(row):
    if any(row.get(k) is None for k in FIELDS):
        return False
    o, h, l, c = (row[k] for k in FIELDS)
    return l <= h and l-TOL <= o <= h+TOL and l-TOL <= c <= h+TOL


def agrees(a, b, fields=FIELDS):
    return all(a.get(k) is not None and b.get(k) is not None
               and abs(a[k]-b[k]) <= TOL for k in fields)


def compare(original, sources):
    original = prices(original)
    good = {k: prices(v["prices"]) for k,v in sources.items()
            if k in PROVIDERS and v.get("status") == "ok"
            and valid(prices(v.get("prices", {})))}
    result = {"original": original, "sources": sources,
              "status": "unresolved", "candidate": None,
              "valid_sources": sorted(good), "price_basis": "unadjusted_price"}
    if len(good) < 2:
        result["reason"] = "two_valid_sources_required"
        return result
    from itertools import combinations
    if any(not agrees(a,b) for a,b in combinations(good.values(),2)):
        result["reason"] = "providers_disagree"
        return result
    a = next(iter(good.values()))
    # Never silently mix price bases or alter closing-price signal history.
    if not agrees(a,original,("Close",)):
        result["reason"] = "original_close_disagrees"
        return result
    result.update(status="candidate_only",candidate=a,
                  reason="all_valid_unadjusted_sources_agree",
                  changed_fields=[k for k in FIELDS if not agrees(a,original,(k,))])
    return result


def targets(report):
    if report.get("kind") != "atr_source_audit_v21" or report.get("market") != "hk":
        raise ValueError("expected HK ATR audit")
    result = {}
    for record in report["records"]:
        ticker = record["symbol"]
        if not re.fullmatch(r"[0-9]{4,5}\.HK", ticker):
            raise ValueError("invalid HK ticker")
        for bar in record["invalid_bars"]:
            d = date.fromisoformat(bar["date"]).isoformat()
            key = (ticker,d)
            value = prices(bar["values"])
            if key in result and result[key]["original"] != value:
                raise ValueError("conflicting original snapshots")
            item = result.setdefault(key, {"original":value,"signal_dates":[]})
            if record["signal_date"] not in item["signal_dates"]:
                item["signal_dates"].append(record["signal_date"])
    return result


def tencent_rows(payload, symbol, days):
    # The raw endpoint returns day rows: date, open, close, high, low, volume.
    # Never substitute qfqday/hfqday or another ticker.
    if not isinstance(payload, dict) or payload.get("code") != 0:
        raise ValueError("invalid Tencent response")
    data = payload.get("data")
    item = data.get(symbol) if isinstance(data, dict) else None
    rows = item.get("day") if isinstance(item, dict) else None
    if not isinstance(rows, list):
        raise ValueError("missing raw day series")
    out = {}
    for day in days:
        matches = [r for r in rows if isinstance(r,list) and r and r[0] == day]
        if len(matches) != 1:
            out[day] = {"status":"missing_or_duplicate_date"}
            continue
        row = matches[0]
        if len(row) < 6:
            out[day] = {"status":"invalid_ohlc"}
            continue
        p = prices(dict(zip(("Open","Close","High","Low"),row[1:5])))
        out[day] = {"status":"ok" if valid(p) else "invalid_ohlc","prices":p}
    return out


def datacedar_rows(payload, sid, days):
    """Require exact instrument, HKD, daily raw bars, and complete page."""
    if not isinstance(payload, dict):
        raise ValueError("invalid response")
    meta, page, rows = payload.get("meta"), payload.get("pagination"), payload.get("data")
    if (not isinstance(meta, dict) or meta.get("sid") != sid
            or meta.get("exchange") != "hkex" or meta.get("currency") != "HKD"
            or meta.get("timezone") != "Asia/Hong_Kong"):
        raise ValueError("wrong instrument metadata")
    if (not isinstance(page, dict) or page.get("has_more") is not False
            or page.get("next_cursor") is not None or not isinstance(rows, list)):
        raise ValueError("incomplete or invalid page")
    by_day = {}
    for row in rows:
        if (not isinstance(row, dict) or row.get("sid") != sid
                or row.get("timeframe") != "1Day" or row.get("adjustment") != "raw"):
            raise ValueError("wrong instrument, timeframe or price basis")
        ts = int(row["ts_ms"])
        d = datetime.fromtimestamp(ts/1000, timezone.utc).astimezone(ZoneInfo("Asia/Hong_Kong")).date().isoformat()
        by_day.setdefault(d, []).append(row)
    out = {}
    for day in days:
        matches = by_day.get(day, [])
        if len(matches) != 1:
            out[day] = {"status":"missing_or_duplicate_date"}
            continue
        p = prices({k:matches[0].get(k.lower()) for k in FIELDS})
        out[day] = {"status":"ok" if valid(p) else "invalid_ohlc",
                    "prices":p, "attribution":str(meta.get("attribution") or "")[:500]}
    return out


def datacedar_download(ticker, days):
    key = os.environ.get("DATACEDAR_KEY", "").strip()
    if not key:
        return {d:{"status":"unavailable","reason":"free_api_key_not_configured"} for d in days}
    if not re.fullmatch(r"[0-9]{4,5}\.HK", ticker):
        raise ValueError("invalid HK ticker")
    dates = [date.fromisoformat(d) for d in days]
    if not dates or (max(dates)-min(dates)).days > 365:
        raise ValueError("request window exceeds research bound")
    import requests
    sid = "hkex:" + ticker.split(".")[0].lstrip("0").zfill(4)
    # Date-only upper bound is midnight UTC; include the following day,
    # then enforce exact local session dates in the parser.
    time.sleep(1.1)
    response = requests.get(
        "https://api.datacedar.com/v3/stocks/" + sid + "/bars",
        params={"timeframe":"1d","adjustment":"raw","start":str(min(dates)),
                "end":str(max(dates)+timedelta(days=1)),"limit":500},
        headers={"X-API-Key":key,"Accept":"application/json"},
        timeout=(5,15), allow_redirects=False)
    if response.status_code != 200:
        return {d:{"status":"unavailable","reason":"http_"+str(response.status_code)} for d in days}
    return datacedar_rows(response.json(), sid, days)


def download(provider, ticker, days):
    if provider == "datacedar_raw":
        return datacedar_download(ticker, days)
    if provider == "tencent_raw":
        import requests
        if not re.fullmatch(r"[0-9]{4,5}\.HK", ticker):
            raise ValueError("invalid HK ticker")
        symbol = "hk" + ticker.split(".")[0].zfill(5)
        days = [date.fromisoformat(d).isoformat() for d in days]
        response = requests.get(
            "https://web.ifzq.gtimg.cn/appstock/app/kline/kline",
            params={"param": f"{symbol},day,{min(days)},{max(days)},320"},
            headers={"Accept":"application/json,text/plain,*/*"}, timeout=(5,15))
        response.raise_for_status()
        return tencent_rows(response.json(),symbol,days)
    import akshare as ak
    import pandas as pd
    code = ticker.split(".")[0].zfill(5)
    if provider == "akshare_eastmoney":
        func = getattr(ak,"stock_hk_hist_em",None) or ak.stock_hk_hist
        df = func(symbol=code,period="daily",start_date=min(days).replace("-",""),
                  end_date=max(days).replace("-",""),adjust="")
    elif provider == "akshare_sina":
        # Legacy names are present in the installed AKShare versions.
        func = getattr(ak,"stock_hk_daily",None) or getattr(ak,"stock_hk_daily_sina",None)
        if func is not None:
            df = func(symbol=code,adjust="")
        else:
            df = ak.stock_hk_hist_sina(symbol=code,adjust="")
    else:
        raise ValueError("unknown provider")
    df = df.rename(columns={"日期":"date","开盘":"Open","最高":"High","最低":"Low","收盘":"Close",
                            "open":"Open","high":"High","low":"Low","close":"Close"})
    dates = pd.to_datetime(df["date"] if "date" in df.columns else df.index,errors="coerce")
    df = df.copy()
    df.index = pd.DatetimeIndex(dates).strftime("%Y-%m-%d")
    out = {}
    for day in days:
        matches = df.loc[df.index == day]
        if len(matches) != 1:
            out[day] = {"status":"missing_or_duplicate_date"}
            continue
        p = prices(matches.iloc[0])
        out[day] = {"status":"ok" if valid(p) else "invalid_ohlc","prices":p}
    return out


def bounded_fetch(provider,ticker,days):
    try:
        result = subprocess.run([sys.executable,str(Path(__file__).resolve()),
                                 "--provider",provider,"--ticker",ticker,"--dates",*days],
                                capture_output=True,text=True,timeout=30,check=True)
        out = json.loads(result.stdout)
        return {d:out.get(d,{"status":"missing_date"}) for d in days}
    except (subprocess.SubprocessError, OSError, ValueError) as exc:
        return {d:{"status":"unavailable","reason":type(exc).__name__} for d in days}


def build(report,fetch=bounded_fetch):
    entries=targets(report)
    batches={}
    for i, ticker in enumerate(sorted({k[0] for k in entries})):
        days=sorted(d for t,d in entries if t==ticker)
        batches[ticker]={}
        for p in PROVIDERS:
            if p == "datacedar_raw" and i >= MAX_DATACEDAR_REQUESTS:
                batches[ticker][p]={d:{"status":"unavailable","reason":"request_budget_exhausted"} for d in days}
            else:
                batches[ticker][p]=fetch(p,ticker,days)
    records=[]
    for (ticker,day),v in sorted(entries.items()):
        sources={p:batches[ticker][p].get(day,{"status":"missing_date"}) for p in PROVIDERS}
        records.append({"symbol":ticker,"date":day,"signal_dates":v["signal_dates"],
                        **compare(v["original"],sources)})
    return {"kind":"ohlc_crosscheck_v21","market":"hk","records":records,
            "candidate_count":sum(r["status"]=="candidate_only" for r in records),
            "unresolved_count":sum(r["status"]=="unresolved" for r in records),
            "providers":list(PROVIDERS),
            "limitations":["current downloads not original point-in-time snapshots",
                           "provider consensus is evidence, not official exchange verification",
                           "providers may share upstream data; no assumption of statistical independence",
                           "Tencent raw day endpoint is undocumented and may be unavailable",
                           "DataCedar is optional; requires a user-selected free key, no paid fallback",
                           "DataCedar request cap is four per invocation; providers may share upstream data",
                           "all available valid sources must agree; unresolved bars remain quarantined",
                           "candidate only; no changes to original prices, ATR or policy"]}


def self_test():
    import unittest
    class Tests(unittest.TestCase):
        def setUp(self):
            self.original={"Open":12.67,"High":12.65,"Low":12.,"Close":12.05}
            self.good={**self.original,"High":12.67}
        def sources(self,a,b):
            return {p:{"status":"ok","prices":r} for p,r in zip(PROVIDERS,(a,b))}
        def test_agree(self):
            r=compare(self.original,self.sources(self.good,self.good))
            self.assertEqual(r["status"],"candidate_only")
            self.assertEqual(r["changed_fields"],["High"])
        def test_disagree(self):
            b={**self.good,"High":12.70}
            self.assertEqual(compare(self.original,self.sources(self.good,b))["reason"],"providers_disagree")
        def test_bad_range(self):
            self.assertIsNone(compare(self.original,self.sources(self.original,self.good))["candidate"])
        def test_close_changed(self):
            b={**self.good,"Close":12.10}
            self.assertEqual(compare(self.original,self.sources(b,b))["reason"],"original_close_disagrees")
        def test_missing(self):
            self.assertIsNone(compare(self.original,{PROVIDERS[0]:{"status":"ok","prices":self.good}})["candidate"])
        def test_nan(self):
            b={**self.good,"Low":float("nan")}
            self.assertFalse(valid(prices(b)))
        def test_dedup(self):
            row={"symbol":"0322.HK","signal_date":"2026-06-02","invalid_bars":[{"date":"2026-04-30","values":self.original}]}
            report={"kind":"atr_source_audit_v21","market":"hk","records":[row,{**row,"signal_date":"2026-06-03"}]}
            calls=[]
            def fetch(p,t,d):
                calls.append((p,t,d))
                return {x:{"status":"ok","prices":self.good} for x in d}
            r=build(report,fetch)
            self.assertEqual(len(calls),len(PROVIDERS))
            self.assertEqual(r["candidate_count"],1)
            self.assertEqual(len(r["records"][0]["signal_dates"]),2)
        def test_two_of_three(self):
            sources=self.sources(self.good,self.good)
            sources[PROVIDERS[1]]={"status":"unavailable"}
            sources[PROVIDERS[2]]={"status":"ok","prices":self.good}
            self.assertEqual(compare(self.original,sources)["status"],"candidate_only")
        def test_three_conflict(self):
            sources=self.sources(self.good,self.good)
            sources[PROVIDERS[2]]={"status":"ok","prices":{**self.good,"High":12.70}}
            self.assertEqual(compare(self.original,sources)["reason"],"providers_disagree")
        def test_tencent_raw_mapping(self):
            day="2026-04-30"
            payload={"code":0,"data":{"hk00322":{"day":[[day,"12.65","12.05","12.65","12","100"]]}}}
            out=tencent_rows(payload,"hk00322",[day,"2026-05-01"])
            self.assertEqual(out[day]["prices"],{"Open":12.65,"High":12.65,"Low":12.0,"Close":12.05})
            self.assertEqual(out[day]["status"],"ok")
            self.assertEqual(out["2026-05-01"]["status"],"missing_or_duplicate_date")
        def test_tencent_reject_adjusted(self):
            with self.assertRaises(ValueError):
                tencent_rows({"code":0,"data":{"hk00322":{"qfqday":[]}}},"hk00322",["2026-04-30"])
        def test_tencent_duplicate_and_bad_range(self):
            day="2026-04-30"
            row=[day,"12.67","12.05","12.65","12","100"]
            payload={"code":0,"data":{"hk00322":{"day":[row]}}}
            self.assertEqual(tencent_rows(payload,"hk00322",[day])[day]["status"],"invalid_ohlc")
            payload["data"]["hk00322"]["day"].append(row)
            self.assertEqual(tencent_rows(payload,"hk00322",[day])[day]["status"],"missing_or_duplicate_date")
        def cedar_payload(self):
            sid="hkex:0322"
            ts=int(datetime(2026,4,30,9,30,tzinfo=ZoneInfo("Asia/Hong_Kong")).timestamp()*1000)
            return {"meta":{"sid":sid,"exchange":"hkex","currency":"HKD","timezone":"Asia/Hong_Kong"},
                    "pagination":{"has_more":False,"next_cursor":None},
                    "data":[{"sid":sid,"timeframe":"1Day","ts_ms":str(ts),"adjustment":"raw",
                             **{k.lower():v for k,v in self.good.items()}}]}
        def test_cedar_raw(self):
            out=datacedar_rows(self.cedar_payload(),"hkex:0322",["2026-04-30","2026-05-01"])
            self.assertEqual(out["2026-04-30"]["prices"],self.good)
            self.assertEqual(out["2026-05-01"]["status"],"missing_or_duplicate_date")
        def test_cedar_wrong_basis_or_symbol(self):
            for k,v in (("adjustment","all"),("sid","hkex:0168"),("timeframe","1Min")):
                payload=self.cedar_payload()
                payload["data"][0][k]=v
                with self.assertRaises(ValueError):
                    datacedar_rows(payload,"hkex:0322",["2026-04-30"])
        def test_cedar_wrong_currency(self):
            payload=self.cedar_payload()
            payload["meta"]["currency"]="USD"
            with self.assertRaises(ValueError):
                datacedar_rows(payload,"hkex:0322",["2026-04-30"])
        def test_cedar_incomplete_page(self):
            payload=self.cedar_payload()
            payload["pagination"]["has_more"]=True
            with self.assertRaises(ValueError):
                datacedar_rows(payload,"hkex:0322",["2026-04-30"])
        def test_cedar_duplicate_date(self):
            payload=self.cedar_payload()
            payload["data"]*=2
            self.assertEqual(datacedar_rows(payload,"hkex:0322",["2026-04-30"])["2026-04-30"]["status"],"missing_or_duplicate_date")
        def test_cedar_no_key(self):
            from unittest.mock import patch
            with patch.dict(os.environ,{"DATACEDAR_KEY":""}):
                self.assertEqual(datacedar_download("0322.HK",["2026-04-30"])["2026-04-30"]["reason"],"free_api_key_not_configured")
        def test_cedar_consensus(self):
            sources={"tencent_raw":{"status":"ok","prices":self.good},
                     "datacedar_raw":{"status":"ok","prices":self.good}}
            self.assertEqual(compare(self.original,sources)["status"],"candidate_only")
            sources["datacedar_raw"]["prices"]={**self.good,"High":12.70}
            self.assertEqual(compare(self.original,sources)["reason"],"providers_disagree")
    return 0 if unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests)).wasSuccessful() else 1


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--input",type=Path)
    p.add_argument("--output",type=Path)
    p.add_argument("--self-test",action="store_true")
    p.add_argument("--provider",choices=PROVIDERS)
    p.add_argument("--ticker")
    p.add_argument("--dates",nargs="+")
    a=p.parse_args()
    if a.self_test:
        return self_test()
    if a.provider:
        if not a.ticker or not a.dates:
            p.error("ticker and dates required")
        try:
            with contextlib.redirect_stdout(sys.stderr):
                result=download(a.provider,a.ticker,a.dates)
        except Exception as exc:
            result={d:{"status":"unavailable","reason":type(exc).__name__} for d in a.dates}
        print(json.dumps(result,allow_nan=False))
        return 0
    if not a.input or not a.output or a.output.exists():
        p.error("input and new output filename required")
    result=build(json.loads(a.input.read_text()))
    payload=json.dumps(result,indent=2,allow_nan=False)+"\n"
    a.output.parent.mkdir(parents=True,exist_ok=True)
    with a.output.open("x",encoding="utf-8") as f:
        f.write(payload)
    print(payload)
    return 0


if __name__=="__main__":
    sys.exit(main())
