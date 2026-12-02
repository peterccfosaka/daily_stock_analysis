"""Fixed offline exit hypotheses; daily OHLC cannot establish intraday ordering."""
EXIT_MODES = ("take_profit_2atr", "trail_close_2atr", "breakeven_1atr")


def exit_fill(op, hi, lo, stop, target):
    """Known open first; if both intraday barriers touch, assume stop first."""
    if op <= stop:
        return op, "gap_stop"
    if target is not None and op >= target:
        return target, "gap_target"  # conservative: no favorable gap improvement
    if lo <= stop:
        return stop, "intraday_stop"
    if target is not None and hi >= target:
        return target, "intraday_target"
    return None, None


def next_stop(mode, stop, entry, atr, close):
    """Update after close, effective next session only; never loosen stop."""
    if mode == "trail_close_2atr":
        return max(stop, close-2*atr)
    if mode == "breakeven_1atr" and close >= entry+atr:
        return max(stop, entry)  # gross entry price, not net break-even
    return stop
