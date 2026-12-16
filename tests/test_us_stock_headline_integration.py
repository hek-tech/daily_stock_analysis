from unittest.mock import patch

from src.search_service import SearchService
from src.us_stock_news_feeds import Headline


def test_stock_intel_keeps_independent_headlines_when_search_provider_is_absent(monkeypatch):
    monkeypatch.setenv("US_STOCK_HEADLINE_FEEDS_ENABLED", "true")
    monkeypatch.delenv("SEC_EDGAR_USER_AGENT", raising=False)
    service = SearchService()
    url = "https://example.com/jensen"
    article = Headline("Jensen Huang congressional testimony", url, "Fixture publisher", "2026-12-16")
    with patch("src.search_service.fetch_us_stock_headlines", return_value=[
        ("Google News (catalysts)", False, []),
        ("Yahoo Finance", True, [article]),
    ]):
        assert not service.is_available
        assert service.stock_headline_feeds_available("NVDA")
        result = service.search_comprehensive_intel("NVDA", "Nvidia")
    assert result["headline_feed_0"].success is False
    assert result["headline_feed_1"].results[0].url == url
    context = service.format_intel_report(result, "Nvidia")
    assert "Source unavailable" in context
    assert url in context and "Fixture publisher" in context
