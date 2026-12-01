import unittest
from datetime import date
from types import SimpleNamespace
from src.research_quality_v21 import validate_ohlc, admit_news, news_key


class QualityTests(unittest.TestCase):
    def test_invalid_intraday(self):
        bar, status = validate_ohlc(152, 154.4, 154.4, 154.4)
        self.assertEqual(status, "inconsistent_ohlc")
        self.assertIsNone(bar["low"])
        self.assertEqual(bar["close"], 154.4)

    def test_missing_and_nonfinite(self):
        for value in (None, float("nan"), float("inf"), -1):
            self.assertEqual(validate_ohlc(152, value, 151, 154)[1], "missing_ohlc")

    def test_valid(self):
        self.assertEqual(validate_ohlc(152, 155, 151, 154)[1], "valid")

    def test_news(self):
        def check(title, published, url="https://example.com/news"):
            item = SimpleNamespace(title=title, snippet="", published_date=published, url=url)
            return admit_news(item, "HK00316", "东方海外国际", date(2026, 12, 1), 7, date.fromisoformat)
        self.assertEqual(check("China Eastern Airlines competition", "2026-12-01"), "issuer_mismatch")
        self.assertEqual(check("OOIL earnings", "2024-01-01"), "outside_window")
        self.assertEqual(check("東方海外公告", "2026-11-30"), "accepted")
        self.assertEqual(check("0316.HK update", "2026-12-02"), "outside_window")
        self.assertEqual(check("OOIL update", None), "unknown_date")
        self.assertEqual(check("OOIL update", "2026-12-01", "javascript:alert(1)"), "invalid_url")

    def test_dedup(self):
        a = SimpleNamespace(url="https://example.com/a?utm_source=x")
        b = SimpleNamespace(url="https://example.com/a?utm_source=y")
        self.assertEqual(news_key(a), news_key(b))


if __name__ == "__main__":
    unittest.main()
