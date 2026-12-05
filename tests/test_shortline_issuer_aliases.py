from src.shortline_issuer_aliases import ISSUERS
from tools.shortline.hk_us_pullback import POOLS, symbol


def test_aliases_cover_exact_frozen_pool():
    expected = {symbol(code, market) for market, codes in POOLS.items() for code in codes}
    assert len(expected) == 120
    assert set(ISSUERS) == expected


def test_aliases_are_not_bare_tickers():
    for ticker, aliases in ISSUERS.items():
        assert isinstance(aliases, tuple) and 1 <= len(aliases) <= 8
        assert len(set(aliases)) == len(aliases)
        assert all(4 <= len(a.strip()) <= 100 and a.upper() != ticker for a in aliases)


def test_ambiguous_names_expanded():
    assert ISSUERS["AAPL"] == ("Apple Inc.",)
    assert ISSUERS["TGT"] == ("Target Corporation",)
    assert ISSUERS["AMD"] == ("Advanced Micro Devices",)
    assert ISSUERS["KLAC"] == ("KLA Corporation",)
