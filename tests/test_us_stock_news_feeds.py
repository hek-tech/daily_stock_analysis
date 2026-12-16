import json
import unittest
from datetime import date
from xml.sax.saxutils import escape

from src.us_stock_news_feeds import ISSUERS, fetch_sec_filings, fetch_us_stock_headlines

TODAY = date(2026, 12, 16)
STAMP = "Wed, 16 Dec 2026 09:00:00 +0000"


def feed(*stories):
    items = "".join(
        f"<item><title>{escape(title)}</title><link>{escape(link)}</link>"
        f"<pubDate>{stamp}</pubDate><source>Fixture publisher</source></item>"
        for title, link, stamp in stories
    )
    return f"<rss><channel>{items}</channel></rss>".encode()


class HeadlineFeedTest(unittest.TestCase):
    def test_all_five_tickers_fall_back_after_rate_limit(self):
        for code, (aliases, _) in ISSUERS.items():
            with self.subTest(code=code):
                def fetch(url):
                    if "news.google.com" in url:
                        raise OSError("429")
                    return feed((f"{aliases[0]} news", "https://example.com/story", STAMP))
                first, second = fetch_us_stock_headlines(code, days=3, today=TODAY, fetch=fetch)
                self.assertFalse(first[1])
                self.assertTrue(second[1])
                self.assertEqual(second[2][0].published, "2026-12-16")

    def test_jensen_returns_news_but_skips_old_and_unrelated_stories(self):
        rss = feed(
            ("Jensen Huang congressional testimony draws scrutiny", "https://example.com/jensen", STAMP),
            ("NVIDIA Senate hearing", "https://example.com/old", "Thu, 03 Dec 2026 09:00:00 +0000"),
            ("Tesla earnings report", "https://example.com/other", STAMP),
            ("NVDA missing date", "https://example.com/unknown", ""),
            ("NVIDIA invalid link", "http://example.com/no", STAMP),
        )
        first, second = fetch_us_stock_headlines("NVDA", days=3, today=TODAY, fetch=lambda _: rss)
        self.assertEqual([i.url for i in first[2]], ["https://example.com/jensen"])
        self.assertTrue(second[1])
        self.assertEqual(second[2], [])

    def test_failure_is_different_from_a_valid_empty_feed(self):
        def fetch(url):
            return b"<html>blocked</html>" if "news.google.com" in url else feed()
        first, second = fetch_us_stock_headlines("CEG", days=3, today=TODAY, fetch=fetch)
        self.assertEqual((first[1], second[1]), (False, True))

    def test_blocks_entities_and_returns_two_failures(self):
        payload = b'<!DOCTYPE rss [<!ENTITY x "unsafe">]><rss><channel/></rss>'
        result = fetch_us_stock_headlines("STRL", days=3, today=TODAY, fetch=lambda _: payload)
        self.assertEqual([row[1] for row in result], [False, False])

    def test_non_watchlist_ticker_does_not_make_requests(self):
        self.assertEqual(fetch_us_stock_headlines("AAPL", days=3, fetch=self.fail), [])

    def test_sec_official_route_for_each_issuer_requires_contact(self):
        payload = json.dumps({"filings": {"recent": {
            "form": ["8-K", "4", "8-K"],
            "filingDate": ["2026-12-16", "2026-12-16", "2026-12-07"],
            "accessionNumber": ["0001045810-26-000101"] * 3,
        }}}).encode()
        for code in ISSUERS:
            with self.subTest(code=code):
                self.assertIsNone(fetch_sec_filings(code, days=3, user_agent="", fetch=self.fail))
                def fetch(url, *, user_agent):
                    self.assertTrue(url.startswith("https://data.sec.gov/submissions/CIK"))
                    self.assertIn("qa@example.com", user_agent)
                    return payload
                _, ok, results = fetch_sec_filings(
                    code, days=3, today=TODAY, user_agent="QA qa@example.com", fetch=fetch,
                )
                self.assertTrue(ok)
                self.assertEqual(len(results), 1)
                self.assertTrue(results[0].url.startswith("https://www.sec.gov/Archives/"))
