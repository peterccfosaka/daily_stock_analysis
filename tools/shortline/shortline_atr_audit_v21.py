"""Read-only Step 16C.2 diagnostic for invalid ATR training records.
Re-fetches only affected symbols; never alters scanner, gates or prior reports.
A new provider download may differ from the original historical snapshot.
"""
import argparse
import json
import math
import sys
from datetime import date, timedelta
from pathlib import Path

import pandas as pd
from hk_us_pullback import _features
from shortline_signal_study import normalize


def finite_value(value):
    try:
        value = float(value)
        return value if math.isfinite(value) else None
    except (TypeError, ValueError, OverflowError):
        return None


def audit(frame, ticker, day, market):
    frame = normalize(frame)
    if frame.empty:
        return {"status": "no_data"}
    past = frame.loc[frame.index <= day].tail(90)
    if day not in past.index:
        return {"status": "missing_signal_day"}
    required = ["Close", "Adj Close", "Volume"]
    if not set(required).issubset(past.columns):
        return {"status": "missing_columns", "columns": sorted(set(required)-set(past.columns))}
    h = past[required].apply(pd.to_numeric, errors="coerce").dropna(how="all").tail(40)
    invalid = []
    for d in h.index:
        values = {k: finite_value(past.loc[d,k]) if k in past else None
                  for k in ("Open","High","Low","Close","Adj Close","Volume")}
        o, hi, lo, c = (values[k] for k in ("Open","High","Low","Close"))
        issues = []
        for k in ("High","Low","Close","Adj Close","Volume"):
            if values[k] is None or values[k] <= 0:
                issues.append("invalid_"+k)
        if "Open" in past and o is None:
            issues.append("invalid_Open")
        if None not in (hi,lo,c) and not lo <= c <= hi:
            issues.append("close_outside_range")
        if None not in (hi,lo,o) and not lo <= o <= hi:
            issues.append("open_outside_range")
        if issues:
            invalid.append({"date":str(d),"issues":issues,"values":values})
    f, reason = _features(past,ticker,market,day)
    return {"status":reason,"window_bars":len(h),"window_start":str(h.index[0]) if len(h) else None,
            "risk_status":f.get("risk_status") if f else None,
            "atr14_raw":f.get("atr14_raw") if f else None,"invalid_bars":invalid}


def cases(report):
    result = set()
    for fold in report["folds"]:
        for row in fold.get("missing_training_details",[]):
            if row.get("reason") == "invalid_atr":
                result.add((row["symbol"],date.fromisoformat(row["signal_date"])))
    return sorted(result)


def self_test():
    import unittest
    class Tests(unittest.TestCase):
        def frame(self):
            days=pd.date_range("2026-01-01",periods=40)
            return pd.DataFrame({"Open":100.,"High":102.,"Low":98.,
                                 "Close":100.,"Adj Close":100.,"Volume":10000.},index=days)
        def test_valid(self):
            f=self.frame()
            r=audit(f,"TEST",f.index[-1].date(),"us")
            self.assertEqual(r["atr14_raw"],4.)
            self.assertEqual(r["invalid_bars"],[])
        def test_bad_open(self):
            f=self.frame()
            f.iloc[3,f.columns.get_loc("Open")]=103.
            r=audit(f,"TEST",f.index[-1].date(),"us")
            self.assertIsNone(r["atr14_raw"])
            self.assertIn("open_outside_range",r["invalid_bars"][0]["issues"])
        def test_missing_high(self):
            f=self.frame()
            f.iloc[3,f.columns.get_loc("High")]=float("nan")
            r=audit(f,"TEST",f.index[-1].date(),"us")
            self.assertIsNone(r["atr14_raw"])
            self.assertIn("invalid_High",r["invalid_bars"][0]["issues"])
        def test_no_future(self):
            f=self.frame()
            f.iloc[-1,f.columns.get_loc("Open")]=103.
            r=audit(f,"TEST",f.index[-2].date(),"us")
            self.assertEqual(r["atr14_raw"],4.)
            self.assertEqual(r["invalid_bars"],[])
        def test_dedup(self):
            row={"reason":"invalid_atr","symbol":"0322.HK","signal_date":"2026-06-02"}
            self.assertEqual(len(cases({"folds":[{"missing_training_details":[row,row]}]})),1)
    result=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests))
    return 0 if result.wasSuccessful() else 1


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--self-test",action="store_true")
    p.add_argument("--input",type=Path)
    p.add_argument("--output",type=Path)
    args=p.parse_args()
    if args.self_test:
        return self_test()
    if not args.input or not args.output or args.output.exists():
        p.error("input and a new output filename required")
    report=json.loads(args.input.read_text())
    if report.get("kind")!="walkforward_cost_stress_v21" or report.get("market") not in ("hk","us"):
        p.error("expected Step 16C diagnostic report")
    targets=cases(report)
    if not targets:
        p.error("no invalid ATR records to audit")
    import yfinance as yf
    symbols=sorted({ticker for ticker,_ in targets})
    start=min(d for _,d in targets)-timedelta(days=200)
    end=max(d for _,d in targets)+timedelta(days=1)
    data=yf.download(symbols,start=str(start),end=str(end),interval="1d",auto_adjust=False,
                     group_by="ticker",threads=False,progress=False,timeout=15)
    rows=[]
    for ticker,day in targets:
        if isinstance(data.columns,pd.MultiIndex):
            frame=data[ticker] if ticker in data.columns.get_level_values(0) else pd.DataFrame()
        else:
            frame=data if len(symbols)==1 else pd.DataFrame()
        rows.append({"symbol":ticker,"signal_date":str(day),
                     **audit(frame,ticker,day,report["market"])})
    result={"kind":"atr_source_audit_v21","market":report["market"],"records":rows,
            "limitations":["fresh download may differ from original snapshot","read-only; no repairs, no gate changes"]}
    payload=json.dumps(result,indent=2,allow_nan=False)+"\n"
    args.output.parent.mkdir(parents=True,exist_ok=True)
    with args.output.open("x",encoding="utf-8") as stream:
        stream.write(payload)
    print(payload)
    return 0


if __name__=="__main__":
    sys.exit(main())
