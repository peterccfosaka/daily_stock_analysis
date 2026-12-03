import pandas as pd
import pytest
from src.services.screening.data_quality import require_complete_ohlcv


def bars():
    return pd.DataFrame({"Open": [10., 11.], "High": [12., 13.], "Low": [9., 10.],
                         "Close": [11., 12.], "Volume": [100, 200]},
                        index=pd.to_datetime(["2026-12-01", "2026-12-02"]))


def test_valid_unchanged():
    data = bars()
    before = data.copy(deep=True)
    require_complete_ohlcv(data)
    pd.testing.assert_frame_equal(data, before)


@pytest.mark.parametrize("column,value", [("Close", float("nan")), ("Open", float("nan")),
    ("High", float("inf")), ("Low", 20.), ("Close", 0.), ("Volume", -1.), ("Volume", float("nan"))])
def test_invalid_values(column, value):
    data = bars().astype(float)
    data.loc[data.index[-1], column] = value
    with pytest.raises(ValueError, match="invalid_ohlcv"):
        require_complete_ohlcv(data)


def test_duplicate_dates():
    data = bars()
    data.index = [data.index[0], data.index[0]]
    with pytest.raises(ValueError, match="invalid_ohlcv"):
        require_complete_ohlcv(data)


def test_missing_column():
    with pytest.raises(ValueError, match="invalid_ohlcv"):
        require_complete_ohlcv(bars().drop(columns="Volume"))


def test_unordered_dates():
    with pytest.raises(ValueError, match="invalid_ohlcv"):
        require_complete_ohlcv(bars().iloc[::-1])


def test_chinese_schema():
    data = bars().rename(columns={"Open": "开盘", "High": "最高", "Low": "最低", "Close": "收盘", "Volume": "成交量"})
    require_complete_ohlcv(data.rename_axis("日期").reset_index())


def test_snapshot_requires_completed_session(monkeypatch):
    from datetime import date
    from src.services.screening import snapshot_us
    data = bars()
    monkeypatch.setattr(snapshot_us, "get_trading_dates",
                        lambda *args: pd.DatetimeIndex(data.index))
    snapshot_us._require_completed_snapshot_sessions(data, date(2026, 12, 2))
    with pytest.raises(ValueError, match="stale"):
        snapshot_us._require_completed_snapshot_sessions(data.iloc[:1], date(2026, 12, 2))


def test_snapshot_rejects_session_gap(monkeypatch):
    from datetime import date
    from src.services.screening import snapshot_us
    data = bars()
    data.index = pd.to_datetime(["2026-11-30", "2026-12-02"])
    monkeypatch.setattr(snapshot_us, "get_trading_dates",
                        lambda *args: pd.date_range("2026-11-30", "2026-12-02"))
    with pytest.raises(ValueError, match="missing"):
        snapshot_us._require_completed_snapshot_sessions(data, date(2026, 12, 2))


def test_snapshot_rejects_unavailable_calendar(monkeypatch):
    from datetime import date
    from src.services.screening import snapshot_us
    monkeypatch.setattr(snapshot_us, "get_trading_dates", lambda *args: None)
    with pytest.raises(ValueError, match="missing"):
        snapshot_us._require_completed_snapshot_sessions(bars(), date(2026, 12, 2))


def test_datacedar_candidate_missing_key(monkeypatch):
    from src.services.screening.data_quality import fetch_datacedar_candidate
    monkeypatch.delenv("DATACEDAR_KEY", raising=False)
    with pytest.raises(RuntimeError, match="missing credential"):
        fetch_datacedar_candidate("AAPL", "nasdaq", "2026-12-01", "2026-12-02")


@pytest.mark.parametrize("timestamp_kind", ["integer", "string", "fraction", "seconds", "missing", "overflow"])
def test_datacedar_candidate_fetch_is_adjusted_and_reference_only(monkeypatch, timestamp_kind):
    from types import SimpleNamespace
    import requests
    from src.services.screening import data_quality
    monkeypatch.setenv("DATACEDAR_KEY", "dummy-test-key")
    timestamp = int(pd.Timestamp("2026-12-02T14:00:00Z").timestamp()*1000)
    timestamp = {"integer": timestamp, "string": str(timestamp),
                 "fraction": str(timestamp) + ".5", "seconds": timestamp // 1000,
                 "missing": None, "overflow": "99999999999999999999"}[timestamp_kind]
    def get(url, **kwargs):
        assert url.endswith("/nasdaq:AAPL/bars")
        assert kwargs["params"]["adjustment"] == "all"
        assert kwargs["allow_redirects"] is False
        assert kwargs["headers"]["Authorization"] == "Bearer dummy-test-key"
        return SimpleNamespace(status_code=200, json=lambda: {
            "meta": {"sid": "nasdaq:AAPL", "currency": "USD",
                     "timezone": "America/New_York", "daily_mode": "session"},
            "data": [{"ts_ms": timestamp,
                      "open": 10, "high": 12, "low": 9, "close": 11, "volume": 100}]})
    monkeypatch.setattr(requests, "get", get)
    if timestamp_kind not in {"integer", "string"}:
        with pytest.raises(ValueError, match="invalid candidate response"):
            data_quality.fetch_datacedar_candidate("AAPL", "nasdaq", "2026-12-01", "2026-12-02")
        return
    result = data_quality.fetch_datacedar_candidate("AAPL", "nasdaq", "2026-12-01", "2026-12-02")
    assert result.iloc[0]["date"] == "2026-12-02"
    assert result.attrs["strategy_eligible"] is False


@pytest.mark.parametrize("expected,status", [("2026-12-02", "Provisional"), ("2026-12-03", "Stale")])
def test_datacedar_candidate_never_promotes(monkeypatch, expected, status):
    from src.core import trading_calendar
    from src.services.screening.data_quality import assess_datacedar_candidate
    data = bars().rename(columns=str.lower).rename_axis("date").reset_index()
    data["date"] = data["date"].dt.strftime("%Y-%m-%d")
    monkeypatch.setattr(trading_calendar, "get_trading_dates",
                        lambda *args: pd.date_range("2026-12-01", "2026-12-02"))
    result = assess_datacedar_candidate(data, expected)
    assert result["status"] == status
    assert result["strategy_eligible"] is False


def test_datacedar_rejects_unknown_exchange(monkeypatch):
    from src.services.screening.data_quality import fetch_datacedar_candidate
    with pytest.raises(ValueError, match="instrument identity"):
        fetch_datacedar_candidate("AAPL", "unknown", "2026-12-01", "2026-12-02")


def _intraday_bars(close_hour=16):
    opened = pd.Timestamp("2026-11-27 09:30", tz="America/New_York")
    closed = opened.normalize() + pd.Timedelta(hours=close_hour)
    index = pd.date_range(opened, closed, freq="5min", inclusive="left")
    frame = pd.DataFrame({"Open": 10., "High": 12., "Low": 9.,
                          "Close": 11., "Volume": 100}, index=index)
    return frame, opened, closed


@pytest.mark.parametrize("hour,count", [(16, 78), (13, 42)])
def test_intraday_reference_normal_and_short_sessions(hour, count):
    from src.services.screening.data_quality import intraday_reference
    data, opened, closed = _intraday_bars(hour)
    result = intraday_reference(data, opened, closed, now=closed)
    assert result["bars"] == count
    assert result["reference_price"] == 11
    assert result["status"] == "Provisional"
    assert result["strategy_eligible"] is False
    assert "volume" not in result


@pytest.mark.parametrize("kind", ["gap", "duplicate", "missing", "infinite", "preclose", "naive"])
def test_intraday_reference_rejects_bad_data(kind):
    from src.services.screening.data_quality import intraday_reference
    data, opened, closed = _intraday_bars()
    now = closed
    if kind == "gap":
        data = data.drop(data.index[5])
    elif kind == "duplicate":
        data = pd.concat([data, data.iloc[-1:]])
    elif kind == "missing":
        data.iloc[-1, data.columns.get_loc("Close")] = float("nan")
    elif kind == "infinite":
        data.iloc[-1, data.columns.get_loc("High")] = float("inf")
    elif kind == "preclose":
        now = closed - pd.Timedelta(seconds=1)
    elif kind == "naive":
        data.index = data.index.tz_localize(None)
    with pytest.raises(ValueError, match="intraday"):
        intraday_reference(data, opened, closed, now=now)


def test_fetch_intraday_reference_uses_calendar_and_raw_prices(monkeypatch):
    import sys
    from types import SimpleNamespace
    from src.core import trading_calendar
    from src.services.screening.data_quality import fetch_intraday_reference
    data, opened, closed = _intraday_bars(13)
    monkeypatch.setattr(trading_calendar, "build_market_phase_context", lambda **kwargs:
        SimpleNamespace(phase=trading_calendar.MarketPhase.POSTMARKET, warnings=[],
                        effective_daily_bar_date=opened.date(), market_local_time=closed))
    monkeypatch.setattr(trading_calendar, "_session_open_close_for_today",
                        lambda *args: (opened, closed))
    def history(**kwargs):
        assert kwargs["interval"] == "5m"
        assert kwargs["auto_adjust"] is False
        assert kwargs["prepost"] is False
        assert kwargs["start"] == "2026-11-27"
        assert kwargs["end"] == "2026-11-28"
        return data
    monkeypatch.setitem(sys.modules, "yfinance", SimpleNamespace(
        Ticker=lambda symbol: SimpleNamespace(history=history)))
    result = fetch_intraday_reference("AAPL", now=closed)
    assert result["bars"] == 42
    assert result["strategy_eligible"] is False


def _pilot_report():
    return {"status": "complete", "universe_size": 2, "valid_data_count": 2,
            "bar_date_counts": {"2026-12-02": 2}, "run_id": "old",
            "candidates": [{"symbol": "AAPL", "bar_date": "2026-12-02", "score": 90}],
            "watchlist": []}


def test_pilot_verified_current_only():
    from src.shortline_data_guard import finalize_report, verified
    report = _pilot_report()
    assert not verified(report, "2026-12-02")
    good = finalize_report(report, "2026-12-02")
    assert verified(good, "2026-12-02")
    assert not verified(good, "2026-12-03")
    assert not verified(good, None)


def test_pilot_partial_uses_read_only_history():
    from src.shortline_data_guard import finalize_report, verified
    old = finalize_report(_pilot_report(), "2026-12-02")
    bad = _pilot_report()
    bad["status"] = "partial_data"
    result = finalize_report(bad, "2026-12-03", old)
    assert result["data_quality_status"] == "Stale"
    assert result["candidates"] == []
    assert result["strategy_eligible"] is False
    assert result["last_verified_analysis"]["candidates"][0]["score"] == 90
    assert result["last_verified_analysis"]["strategy_eligible"] is False
    assert verified(old, "2026-12-02")


def test_pilot_no_valid_history():
    from src.shortline_data_guard import finalize_report
    result = finalize_report(_pilot_report(), "2026-12-03")
    assert result["data_quality_status"] == "Invalid"
    assert result["candidates"] == []
    assert "last_verified_analysis" not in result


def test_pilot_guarded_download_rejects_missing_adjusted(monkeypatch):
    from src.shortline_data_guard import guarded_download
    from datetime import date
    data = bars()
    data["Adj Close"] = float("nan")
    fetch = guarded_download("us", date(2026, 12, 2), lambda *a, **kw: data)
    assert fetch(["AAPL"]).empty

@pytest.mark.parametrize("market", ["hk", "us"])
def test_pilot_retry_only_for_hk(monkeypatch, market):
    from src import shortline_data_guard as guard
    from unittest.mock import Mock
    frame = pd.DataFrame({"Open": 10., "High": 12., "Low": 9.,
                          "Close": 11., "Adj Close": 11., "Volume": 100},
                         index=pd.bdate_range("2026-10-01", periods=40))
    monkeypatch.setattr(guard, "get_trading_dates", lambda *a: frame.index)
    retry = Mock(return_value=frame)
    audit = []
    result = guard.guarded_download(market, frame.index[-1].date(),
        lambda *a, **kw: pd.DataFrame(), individual=retry, audit=audit)(["0017.HK"])
    assert result.empty == (market == "us")
    assert retry.call_count == (1 if market == "hk" else 0)
    if market == "hk":
        assert audit[0]["reason"] == "individual_retry"


def test_hk_repaired_candidate_never_enters_scanner(monkeypatch):
    from src import shortline_data_guard as guard
    frame = pd.DataFrame({"Open": 10., "High": 12., "Low": 9.,
                          "Close": 11., "Adj Close": 11., "Volume": 100,
                          "Repaired?": True},
                         index=pd.bdate_range("2026-10-01", periods=40))
    monkeypatch.setattr(guard, "get_trading_dates", lambda *a: frame.index)
    audit = []
    bad = frame.assign(Open=20.)
    result = guard.guarded_download("hk", frame.index[-1].date(),
        lambda *a, **kw: bad, individual=lambda _: bad,
        repair=lambda _: frame, audit=audit)(["0316.HK"])
    assert result.empty
    assert audit[0]["status"] == "Provisional"
    assert audit[0]["strategy_eligible"] is False


def test_hk_recovery_budget(monkeypatch):
    from src import shortline_data_guard as guard
    from unittest.mock import Mock
    retry = Mock(return_value=pd.DataFrame())
    repair = Mock(return_value=pd.DataFrame())
    fetch = guard.guarded_download("hk", pd.Timestamp("2026-12-02").date(),
        lambda *a, **kw: pd.DataFrame(), individual=retry, repair=repair)
    assert fetch([str(i) for i in range(10)]).empty
    assert fetch(["extra"]).empty
    assert retry.call_count + repair.call_count == 6


@pytest.mark.parametrize("providers,open_price,expected", [
    (["LSEG","Stock Analysis"], 10., "raw_match_basis_unverified"),
    (["LSEG","Yahoo Finance"], 10., "raw_match_source_overlap"),
    (["LSEG","Stock Analysis"], 10.5, "reference_mismatch"),
])
def test_hk_reference_corroboration_never_promotes(monkeypatch, providers, open_price, expected):
    import requests
    from types import SimpleNamespace
    from src.services.screening import data_quality as dq
    monkeypatch.setenv("DATACEDAR_KEY", "test")
    monkeypatch.setattr(dq, "_datacedar_last_call", 0.)
    candidate = bars().iloc[:1].assign(**{"Repaired?": True})
    def get(url, **kwargs):
        assert url.endswith("/hkex:0316/bars")
        assert kwargs["params"]["adjustment"] == "raw"
        assert kwargs["allow_redirects"] is False
        return SimpleNamespace(status_code=200, json=lambda: {
            "meta": {"sid":"hkex:0316", "currency":"HKD", "timezone":"Asia/Hong_Kong", "daily_mode":"session"},
            "data": [{"exchange_date":"2026-12-01","adjustment":"raw","providers":providers,
                      "open":open_price,"high":12.,"low":9.,"close":11.,"volume":100}]})
    monkeypatch.setattr(requests,"get",get)
    result = dq.compare_hk_repair_reference("0316.HK",candidate)
    assert result["status"] == expected
    assert result["strategy_eligible"] is False


def test_hk_reference_429_stops_additional_calls(monkeypatch):
    from src import shortline_data_guard as guard
    from unittest.mock import Mock
    frame = pd.DataFrame({"Open":10., "High":12., "Low":9., "Close":11.,
                         "Adj Close":11., "Volume":100, "Repaired?":True},
                         index=pd.bdate_range("2026-10-01",periods=40))
    monkeypatch.setattr(guard,"get_trading_dates",lambda *a:frame.index)
    crosscheck = Mock(return_value={"status":"rate_limited"})
    audit=[]
    result=guard.guarded_download("hk",frame.index[-1].date(),
        lambda *a,**kw:pd.DataFrame(), individual=lambda _:pd.DataFrame(),
        repair=lambda _:frame, audit=audit, crosscheck=crosscheck)(["0316.HK","0762.HK"])
    assert result.empty
    assert crosscheck.call_count == 1
    assert all(not row["strategy_eligible"] for row in audit)


@pytest.mark.parametrize("symbol,status", [
    ("0017.HK", "Confirmed Suspension"),
    ("0762.HK", "Unverified Zero Volume"),
    ("0316.HK", "Unverified Zero Volume"),
])
def test_suspension_never_promotes(monkeypatch, symbol, status):
    from src import shortline_data_guard as guard
    from unittest.mock import Mock
    frame = pd.DataFrame({"Open":4.87,"High":4.87,"Low":4.87,
                          "Close":4.87,"Adj Close":4.87,"Volume":100},
                         index=pd.bdate_range("2026-10-09",periods=40))
    frame.loc["2026-11-13","Volume"] = 0
    original = frame.copy(deep=True)
    monkeypatch.setattr(guard,"get_trading_dates",lambda *a:frame.index)
    retry = Mock()
    audit = []
    result = guard.guarded_download("hk",frame.index[-1].date(),
        lambda *a,**kw:frame,individual=retry,audit=audit)([symbol])
    assert result.empty
    assert audit[0]["status"] == status
    assert audit[0]["strategy_eligible"] is False
    assert audit[0]["dates"] == ["2026-11-13"]
    assert audit[0]["data_integrity"] is (symbol == "0017.HK")
    retry.assert_not_called()
    pd.testing.assert_frame_equal(frame,original)


def test_suspension_evidence_exact_date_and_symbol():
    from src.shortline_data_guard import zero_volume_record
    frame = pd.DataFrame({"Volume":[0,0]},
        index=pd.to_datetime(["2026-11-13","2026-11-16"]))
    result = zero_volume_record("0017.HK",frame)
    assert result["status"] == "Unverified Zero Volume"
    assert result["data_integrity"] is False
    assert result["strategy_eligible"] is False
