"""Tests for scrape.py against captured HF fixtures."""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import pytest

from scrape import (
    Entry,
    _parse_published,
    build_feed,
    collect_entries,
    parse_paper_detail,
    parse_trending,
)

FIXTURES = Path(__file__).parent / "tests" / "fixtures"
TRENDING_HTML = (FIXTURES / "trending.html").read_text()
PAPER_HTML = (FIXTURES / "paper_detail.html").read_text()


def test_parse_trending_returns_many_cards():
    cards = parse_trending(TRENDING_HTML)
    assert len(cards) >= 20, f"trending page should have many cards, got {len(cards)}"


def test_trending_card_shape():
    cards = parse_trending(TRENDING_HTML)
    c = cards[0]
    assert c.paper_url.startswith("https://huggingface.co/papers/")
    assert c.title and len(c.title) > 5
    assert isinstance(c.upvotes, int)
    assert c.upvotes >= 0
    assert isinstance(c.preview_authors, list)


def test_trending_cards_are_unique_by_url():
    cards = parse_trending(TRENDING_HTML)
    urls = [c.paper_url for c in cards]
    assert len(urls) == len(set(urls)), "duplicate paper URLs in trending parse"


def test_parse_paper_detail_abstract():
    detail = parse_paper_detail(PAPER_HTML)
    assert detail.abstract, "abstract should be non-empty"
    assert len(detail.abstract) > 100
    # The fixture is the TradingAgents paper
    assert "TradingAgents" in detail.abstract or "trading" in detail.abstract.lower()


def test_parse_paper_detail_authors():
    detail = parse_paper_detail(PAPER_HTML)
    assert detail.authors, "should extract at least one author"


def test_parse_paper_detail_published():
    detail = parse_paper_detail(PAPER_HTML)
    assert detail.published is not None
    assert detail.published.tzinfo is not None


def test_build_feed_well_formed():
    entry = Entry(
        paper_url="https://huggingface.co/papers/2412.20138",
        title="TradingAgents: Multi-Agents LLM Financial Trading Framework",
        upvotes=55,
        abstract="An abstract describing the paper & its <results>.",
        authors=["Wei Wang", "Di Luo"],
        published=datetime(2024, 12, 28, tzinfo=timezone.utc),
    )
    xml = build_feed([entry], now=datetime(2026, 5, 2, 12, 0, tzinfo=timezone.utc))
    text = xml.decode("utf-8")
    # Atom shape
    assert text.startswith("<?xml")
    assert "<feed" in text and "</feed>" in text
    # Title formatted with upvote prefix
    assert "[▲ 55]" in text
    # Entry ID is the paper URL (so readers dedupe correctly)
    assert "<id>https://huggingface.co/papers/2412.20138</id>" in text
    # Abstract escaped, not raw (no literal '&' or '<results>')
    assert "&amp;" in text
    assert "<results>" not in text


def test_parse_published_with_year():
    assert _parse_published("Published on Dec 28, 2024") == datetime(
        2024, 12, 28, tzinfo=timezone.utc
    )


def test_parse_published_no_year_uses_current():
    today = datetime(2026, 5, 2, tzinfo=timezone.utc)
    assert _parse_published("Published on Apr 28", today=today) == datetime(
        2026, 4, 28, tzinfo=timezone.utc
    )


def test_parse_published_no_year_rolls_back_for_future_dates():
    # Scraped Jan 5, 2026; sees "Published on Dec 20" — that's Dec 20 of last year.
    today = datetime(2026, 1, 5, tzinfo=timezone.utc)
    assert _parse_published("Published on Dec 20", today=today) == datetime(
        2025, 12, 20, tzinfo=timezone.utc
    )


def test_parse_published_missing():
    assert _parse_published("nothing useful here") is None


def test_collect_entries_skips_failing_papers():
    cards = parse_trending(TRENDING_HTML)[:3]

    def fake_fetch(url: str) -> str:
        if "fail" in url or url == cards[1].paper_url:
            raise RuntimeError("boom")
        return PAPER_HTML

    entries = collect_entries(cards, fetch_fn=fake_fetch, sleep_seconds=0)
    # One card was forced to fail; the other two should still produce entries
    assert len(entries) == 2
    failed_urls = {cards[1].paper_url}
    assert all(e.paper_url not in failed_urls for e in entries)
