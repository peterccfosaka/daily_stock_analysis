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
