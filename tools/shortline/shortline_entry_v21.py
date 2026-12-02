"""Predeclared entry hypotheses for offline research, not live gates."""
import math

ENTRY_GATES = ("entry_atr_cap", "entry_momentum", "entry_rsi_band")


def entry_allowed(row, gate):
    def number(key):
        x = row.get(key)
        return x if type(x) in (int, float) and math.isfinite(x) else None

    if gate == "entry_atr_cap":
        atr = number("atr_pct")
        return atr is not None and 0 < atr <= 3.0
    if gate == "entry_momentum":
        histogram = number("macd_histogram_adjusted")
        return histogram is not None and histogram > 0
    if gate == "entry_rsi_band":
        rsi = number("rsi14")
        return rsi is not None and 45 <= rsi <= 65
    raise ValueError("unknown entry hypothesis")
