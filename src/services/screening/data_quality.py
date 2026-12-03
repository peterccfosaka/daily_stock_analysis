"""Strict, non-mutating OHLCV checks for US screening data."""
from __future__ import annotations

import numpy as np
import pandas as pd

_COLUMNS = {
    "Open": "open", "High": "high", "Low": "low", "Close": "close", "Volume": "volume",
    "开盘": "open", "最高": "high", "最低": "low", "收盘": "close", "成交量": "volume",
    "日期": "date", "Date": "date", "trade_date": "date",
}


def require_complete_ohlcv(frame: pd.DataFrame) -> None:
    """Reject malformed bars before normalization; never fill or drop a bar."""
    if frame.empty:
        raise ValueError("invalid_ohlcv: empty history")
    data = frame.rename(columns=_COLUMNS)
    cols = ["open", "high", "low", "close", "volume"]
    if data.columns.has_duplicates or not set(cols).issubset(data.columns):
        raise ValueError("invalid_ohlcv: missing or duplicate columns")
    values = data[cols].apply(pd.to_numeric, errors="coerce")
    if not np.isfinite(values.to_numpy(dtype=float, na_value=np.nan)).all():
        raise ValueError("invalid_ohlcv: missing or nonfinite values")
    o, h, l, c, v = (values[col] for col in cols)
    if ((o <= 0) | (h <= 0) | (l <= 0) | (c <= 0) | (v < 0) |
            (h < o) | (h < c) | (l > o) | (l > c) | (h < l)).any():
        raise ValueError("invalid_ohlcv: inconsistent price or volume")
    dates = data["date"] if "date" in data else data.index
    labels = pd.to_datetime(pd.Index(dates).astype(str).str[:10], errors="coerce", format="mixed")
    if labels.isna().any() or labels.has_duplicates or not labels.is_monotonic_increasing:
        raise ValueError("invalid_ohlcv: invalid, duplicate or unordered session dates")
