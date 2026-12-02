"""Step 16C.6: candidate OHLC overlay and isolated ATR re-audit.
No scanner, stored prices, or live policy changes. Not point-in-time evidence.
"""
import argparse
import hashlib
import json
import sys
from datetime import date, timedelta
from pathlib import Path

from shortline_ohlc_verify_v21 import FIELDS, agrees, compare, prices, targets


def strict_valid(p):
    return all(p.get(k) is not None for k in FIELDS) and (
        p["Low"] <= min(p["Open"], p["Close"]) <= max(p["Open"], p["Close"]) <= p["High"])


def build(audit_report, verification):
    expected = targets(audit_report)
    if verification.get("kind") != "ohlc_crosscheck_v21" or verification.get("market") != "hk":
        raise ValueError("expected HK OHLC crosscheck")
    seen = set()
    patches, quarantined = [], []
    for r in verification["records"]:
        key = (r["symbol"], date.fromisoformat(r["date"]).isoformat())
        if key in seen or key not in expected:
            raise ValueError("duplicate or unexpected verification row")
        seen.add(key)
        original = expected[key]["original"]
        if not agrees(prices(r["original"]), original):
            raise ValueError("original evidence mismatch")
        base = {"symbol": key[0], "date": key[1], "signal_dates": expected[key]["signal_dates"],
                "original": original, "sources": r["sources"]}
        c = compare(original, r["sources"])
        if c["status"] == "candidate_only" and r["status"] == "candidate_only":
            if not agrees(prices(r["candidate"]), c["candidate"]):
                raise ValueError("candidate evidence mismatch")
            # Never replace close, adjusted close, volume, or any other field.
            # Do not silently widen high/low to fit the preserved close.
            replacement = {**c["candidate"], "Close": original["Close"]}
            if not strict_valid(replacement) or strict_valid(original):
                quarantined.append({**base, "reason": "strict_range_or_original_valid"})
                continue
            patches.append({**base, "replacement": replacement,
                            "valid_sources": c["valid_sources"]})
        else:
            quarantined.append({**base, "reason": c["reason"]})
    if seen != set(expected):
        raise ValueError("missing verification rows")
    return {"kind": "ohlc_research_overlay_v21", "market": "hk",
            "patches": patches, "quarantined": quarantined}


def apply_overlay(frame, ticker, signal_day, overlay):
    """Only exact ticker/date, known invalid original snapshot, and past bars."""
    out = frame.copy(deep=True)
    applied, skipped = [], []
    for p in overlay["patches"]:
        day = date.fromisoformat(p["date"])
        if p["symbol"] != ticker or day > signal_day:
            continue
        if day not in out.index or not set(FIELDS).issubset(out.columns):
            skipped.append({"date": p["date"], "reason": "missing_bar"})
            continue
        row = out.loc[day]
        if getattr(row, "ndim", 1) != 1:
            skipped.append({"date": p["date"], "reason": "duplicate_bar"})
            continue
        current = prices(row)
        if strict_valid(current):
            skipped.append({"date": p["date"], "reason": "current_bar_valid_no_change"})
            continue
        if not agrees(current, p["original"]):
            skipped.append({"date": p["date"], "reason": "snapshot_mismatch"})
            continue
        replacement = {**p["replacement"], "Close": current["Close"]}
        if not strict_valid(replacement):
            skipped.append({"date": p["date"], "reason": "replacement_invalid"})
            continue
        for k in ("Open", "High", "Low"):
            out.loc[day, k] = replacement[k]
        applied.append(p["date"])
    return out, applied, skipped


def recheck(audit_report, overlay):
    import pandas as pd
    import yfinance as yf
    from shortline_atr_audit_v21 import audit
    from shortline_signal_study import normalize
    cases = sorted({(r["symbol"], date.fromisoformat(r["signal_date"])) for r in audit_report["records"]})
    if not cases:
        return []
    symbols = sorted({s for s, _ in cases})
    raw = yf.download(symbols, start=str(min(d for _, d in cases)-timedelta(days=200)),
                      end=str(max(d for _, d in cases)+timedelta(days=1)), interval="1d",
                      auto_adjust=False, group_by="ticker", threads=False, progress=False, timeout=15)
    result = []
    for symbol, day in cases:
        if isinstance(raw.columns, pd.MultiIndex):
            frame = raw[symbol] if symbol in raw.columns.get_level_values(0) else pd.DataFrame()
        else:
            frame = raw if len(symbols) == 1 else pd.DataFrame()
        frame = normalize(frame)
        before = audit(frame, symbol, day, "hk")
        revised, applied, skipped = apply_overlay(frame, symbol, day, overlay)
        after = audit(revised, symbol, day, "hk")
        result.append({"symbol": symbol, "signal_date": str(day), "applied": applied, "skipped": skipped,
                       "before": before, "after": after,
                       "atr_recovered": bool(applied and before.get("atr14_raw") is None
                                             and after.get("atr14_raw") is not None)})
    return result


def self_test():
    import unittest
    import pandas as pd
    class Tests(unittest.TestCase):
        def setUp(self):
            self.day = date(2026, 4, 30)
            self.bad = dict(Open=12.67, High=12.65, Low=12., Close=12.05)
            self.good = {**self.bad, "High": 12.67}
            self.a = {"kind":"atr_source_audit_v21","market":"hk","records":[
                {"symbol":"0322.HK","signal_date":"2026-06-02","invalid_bars":[{"date":str(self.day),"values":self.bad}]}]}
            src = {p:{"status":"ok","prices":self.good} for p in ("akshare_sina","tencent_raw")}
            self.v = {"kind":"ohlc_crosscheck_v21","market":"hk","records":[
                {"symbol":"0322.HK","date":str(self.day),**compare(self.bad,src)}]}
        def overlay(self):
            return build(self.a,self.v)
        def frame(self):
            return pd.DataFrame([{**self.bad,"Adj Close":11.,"Volume":100}],index=[self.day])
        def test_patch(self):
            self.assertEqual(len(self.overlay()["patches"]),1)
        def test_unresolved(self):
            self.v["records"][0]["sources"].pop("tencent_raw")
            self.assertEqual(len(self.overlay()["quarantined"]),1)
        def test_candidate_mismatch(self):
            self.v["records"][0]["candidate"]["High"]=13.
            with self.assertRaises(ValueError):
                self.overlay()
        def test_missing(self):
            self.v["records"]=[]
            with self.assertRaises(ValueError):
                self.overlay()
        def test_duplicate(self):
            self.v["records"]*=2
            with self.assertRaises(ValueError):
                self.overlay()
        def test_copy_preserves_fields(self):
            f=self.frame()
            out,applied,_=apply_overlay(f,"0322.HK",self.day,self.overlay())
            self.assertEqual(applied,[str(self.day)])
            self.assertEqual(out.loc[self.day,"High"],12.67)
            self.assertEqual(f.loc[self.day,"High"],12.65)
            for k in ("Close","Adj Close","Volume"):
                self.assertEqual(out.loc[self.day,k],f.loc[self.day,k])
        def test_snapshot_mismatch(self):
            f=self.frame()
            f.loc[self.day,"Open"]=12.68
            _,applied,skipped=apply_overlay(f,"0322.HK",self.day,self.overlay())
            self.assertFalse(applied)
            self.assertEqual(skipped[0]["reason"],"snapshot_mismatch")
        def test_future_and_other_symbol(self):
            for symbol,day in (("0322.HK",self.day-timedelta(days=1)),("0168.HK",self.day)):
                _,applied,_=apply_overlay(self.frame(),symbol,day,self.overlay())
                self.assertFalse(applied)
        def test_valid_current_untouched(self):
            f=self.frame()
            f.loc[self.day,"High"]=13.
            out,applied,_=apply_overlay(f,"0322.HK",self.day,self.overlay())
            self.assertFalse(applied)
            self.assertTrue(out.equals(f))
    return 0 if unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests)).wasSuccessful() else 1


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--audit",type=Path)
    p.add_argument("--verification",type=Path)
    p.add_argument("--output",type=Path)
    p.add_argument("--recheck",action="store_true")
    p.add_argument("--self-test",action="store_true")
    a=p.parse_args()
    if a.self_test:
        return self_test()
    if not a.audit or not a.verification or not a.output or a.output.exists():
        p.error("audit, verification and new output filename required")
    raw_a,raw_v=a.audit.read_bytes(),a.verification.read_bytes()
    audit_report=json.loads(raw_a)
    result=build(audit_report,json.loads(raw_v))
    result["input_sha256"]={"audit":hashlib.sha256(raw_a).hexdigest(),"verification":hashlib.sha256(raw_v).hexdigest()}
    result["limitations"]=["candidate research only; no source files or live policy altered",
                           "provider agreement is not official exchange confirmation",
                           "new downloads may differ from original snapshot",
                           "not independent point-in-time validation"]
    if a.recheck:
        result["atr_recheck"]=recheck(audit_report,result)
    payload=json.dumps(result,indent=2,allow_nan=False)+"\n"
    a.output.parent.mkdir(parents=True,exist_ok=True)
    with a.output.open("x",encoding="utf-8") as f:
        f.write(payload)
    print(json.dumps({"patch_count":len(result["patches"]),"quarantined_count":len(result["quarantined"]),
                      "atr_recheck":[{k:r[k] for k in ("symbol","signal_date","applied","skipped","atr_recovered")}
                                     for r in result.get("atr_recheck",[])],"output":str(a.output)},indent=2))
    return 0


if __name__=="__main__":
    sys.exit(main())
