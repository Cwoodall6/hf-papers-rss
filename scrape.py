"""Scrape Hugging Face trending papers and emit an Atom feed."""
from __future__ import annotations

import logging
import os
import re
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

import requests
from bs4 import BeautifulSoup, Tag
from feedgen.feed import FeedGenerator

TRENDING_URL = "https://huggingface.co/papers/trending"
HF_BASE = "https://huggingface.co"
USER_AGENT = (
    "Mozilla/5.0 (compatible; hf-papers-rss/1.0; "
    "+https://github.com/Cwoodall6/hf-papers-rss)"
)
DETAIL_SLEEP_SECONDS = 1.0
REQUEST_TIMEOUT = 30

FEED_SELF_URL = os.environ.get(
    "FEED_SELF_URL",
    "https://cwoodall6.github.io/hf-papers-rss/feed.xml",
)
FEED_HTML_URL = os.environ.get(
    "FEED_HTML_URL",
    "https://cwoodall6.github.io/hf-papers-rss/",
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    stream=sys.stderr,
)
log = logging.getLogger("hf-papers-rss")


@dataclass
class TrendingCard:
    paper_url: str
    title: str
    upvotes: int
    preview_authors: list[str]


@dataclass
class PaperDetail:
    abstract: str
    authors: list[str]
    published: datetime | None


@dataclass
class Entry:
    paper_url: str
    title: str
    upvotes: int
    abstract: str
    authors: list[str]
    published: datetime


# ---------- parsing ----------

def parse_trending(html: str) -> list[TrendingCard]:
    """Parse the /papers/trending page into one TrendingCard per article."""
    soup = BeautifulSoup(html, "html.parser")
    cards: list[TrendingCard] = []
    for art in soup.find_all("article"):
        link = art.select_one("h3 a[href^='/papers/']")
        if not link:
            continue
        href = link.get("href", "")
        title = link.get_text(strip=True)
        if not href or not title:
            continue
        upvote_el = art.select_one("div.text-orange-500")
        try:
            upvotes = int(upvote_el.get_text(strip=True)) if upvote_el else 0
        except ValueError:
            upvotes = 0
        authors = _dedupe_preserve_order(
            li.get("title", "").strip()
            for li in art.select("li[title]")
            if li.get("title")
        )
        cards.append(
            TrendingCard(
                paper_url=HF_BASE + href,
                title=title,
                upvotes=upvotes,
                preview_authors=authors,
            )
        )
    return cards


def parse_paper_detail(html: str) -> PaperDetail:
    """Parse a /papers/<id> page into abstract / authors / published date."""
    soup = BeautifulSoup(html, "html.parser")

    abstract = ""
    abstract_p = soup.select_one("p.text-gray-600")
    if abstract_p:
        abstract = abstract_p.get_text(" ", strip=True)
    if not abstract:
        # Fallback: any <p> after an "Abstract" heading
        for h in soup.find_all(["h2", "h3"]):
            if h.get_text(strip=True).lower().startswith("abstract"):
                p = h.find_next("p")
                if p:
                    abstract = p.get_text(" ", strip=True)
                break

    # Authors are listed in the page text near "Authors:" plus avatar tooltips
    authors = _dedupe_preserve_order(
        li.get("title", "").strip()
        for li in soup.select("li[title]")
        if li.get("title")
    )

    page_text = soup.get_text(" ", strip=True)
    published = _parse_published(page_text)

    return PaperDetail(abstract=abstract, authors=authors, published=published)


def _parse_published(page_text: str, today: datetime | None = None) -> datetime | None:
    """Parse 'Published on Mon DD, YYYY' (older papers) or 'Published on Mon DD' (recent).

    For the no-year form, assume the current year — but if that puts the date in the
    future relative to today, roll back one year (e.g. a Dec date scraped in Jan).
    """
    today = today or datetime.now(timezone.utc)
    m = re.search(
        r"Published on ([A-Z][a-z]{2,8})\s+(\d{1,2})(?:,\s*(\d{4}))?", page_text
    )
    if not m:
        return None
    month_str, day_str, year_str = m.group(1), m.group(2), m.group(3)
    try:
        if year_str:
            return datetime.strptime(
                f"{month_str} {day_str}, {year_str}", "%b %d, %Y"
            ).replace(tzinfo=timezone.utc)
        candidate = datetime.strptime(
            f"{month_str} {day_str}, {today.year}", "%b %d, %Y"
        ).replace(tzinfo=timezone.utc)
        if candidate > today:
            candidate = candidate.replace(year=today.year - 1)
        return candidate
    except ValueError:
        return None


def _dedupe_preserve_order(items: Iterable[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for x in items:
        if x and x not in seen:
            seen.add(x)
            out.append(x)
    return out


# ---------- network ----------

def fetch(url: str) -> str:
    r = requests.get(
        url,
        headers={"User-Agent": USER_AGENT, "Accept": "text/html"},
        timeout=REQUEST_TIMEOUT,
    )
    r.raise_for_status()
    return r.text


# ---------- feed ----------

def build_feed(entries: list[Entry], now: datetime | None = None) -> bytes:
    now = now or datetime.now(timezone.utc)
    fg = FeedGenerator()
    fg.id(FEED_SELF_URL)
    fg.title("Hugging Face Trending Papers")
    fg.subtitle("Hourly snapshot of huggingface.co/papers/trending")
    fg.link(href=FEED_SELF_URL, rel="self")
    fg.link(href="https://huggingface.co/papers/trending", rel="alternate")
    fg.language("en")
    fg.updated(now)
    fg.author({"name": "hf-papers-rss"})

    for e in entries:
        fe = fg.add_entry()
        fe.id(e.paper_url)
        fe.title(f"[▲ {e.upvotes}] {e.title}")
        fe.link(href=e.paper_url, rel="alternate")
        fe.updated(e.published)
        fe.published(e.published)
        if e.authors:
            fe.author({"name": e.authors[0]})
        authors_html = ", ".join(e.authors) if e.authors else ""
        summary_html = (
            f"<p>{_escape(e.abstract)}</p>"
            f"<p><strong>Authors:</strong> {_escape(authors_html)}</p>"
            f"<p><strong>Upvotes:</strong> {e.upvotes}</p>"
        )
        fe.summary(summary=summary_html, type="html")

    return fg.atom_str(pretty=True)


def _escape(s: str) -> str:
    return (
        s.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )


def render_index_html(entry_count: int, now: datetime) -> str:
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>HF Papers RSS</title>
<style>
  body {{ font: 16px/1.5 system-ui, sans-serif; max-width: 42rem; margin: 4rem auto; padding: 0 1rem; color: #222; }}
  a {{ color: #0a66c2; }}
  code {{ background: #f4f4f4; padding: 0.1em 0.35em; border-radius: 3px; }}
  footer {{ margin-top: 3rem; color: #888; font-size: 0.875rem; }}
</style>
</head>
<body>
<h1>Hugging Face Trending Papers — RSS</h1>
<p>An Atom feed of <a href="https://huggingface.co/papers/trending">huggingface.co/papers/trending</a>, regenerated hourly.</p>
<p>Subscribe in your reader: <a href="feed.xml"><code>feed.xml</code></a></p>
<p>Source: <a href="https://github.com/Cwoodall6/hf-papers-rss">github.com/Cwoodall6/hf-papers-rss</a></p>
<footer>Last updated {now.strftime('%Y-%m-%d %H:%M UTC')} · {entry_count} entries</footer>
</body>
</html>
"""


# ---------- orchestration ----------

def collect_entries(
    cards: list[TrendingCard],
    fetch_fn=fetch,
    sleep_seconds: float = DETAIL_SLEEP_SECONDS,
) -> list[Entry]:
    entries: list[Entry] = []
    for i, card in enumerate(cards):
        try:
            if i > 0:
                time.sleep(sleep_seconds)
            html = fetch_fn(card.paper_url)
            detail = parse_paper_detail(html)
        except Exception as exc:  # noqa: BLE001 — per-paper isolation is the point
            log.warning("skip %s: %s", card.paper_url, exc)
            continue
        published = detail.published or datetime.now(timezone.utc)
        # Trending cards have real author names; detail-page avatar tooltips are
        # HF submitter handles. Prefer the cards.
        authors = card.preview_authors or detail.authors
        entries.append(
            Entry(
                paper_url=card.paper_url,
                title=card.title,
                upvotes=card.upvotes,
                abstract=detail.abstract,
                authors=authors,
                published=published,
            )
        )
    return entries


def main() -> int:
    log.info("fetching %s", TRENDING_URL)
    try:
        trending_html = fetch(TRENDING_URL)
    except Exception as exc:  # noqa: BLE001
        log.error("trending fetch failed: %s", exc)
        return 1

    cards = parse_trending(trending_html)
    log.info("parsed %d cards", len(cards))
    if not cards:
        log.error("zero cards parsed — markup likely changed; aborting")
        return 2

    entries = collect_entries(cards)
    log.info("built %d entries (%d skipped)", len(entries), len(cards) - len(entries))
    if not entries:
        log.error("zero entries built; aborting")
        return 3

    now = datetime.now(timezone.utc)
    feed_bytes = build_feed(entries, now=now)
    docs = Path("docs")
    docs.mkdir(exist_ok=True)
    (docs / "feed.xml").write_bytes(feed_bytes)
    (docs / "index.html").write_text(render_index_html(len(entries), now))
    log.info("wrote docs/feed.xml (%d bytes) and docs/index.html", len(feed_bytes))
    return 0


if __name__ == "__main__":
    sys.exit(main())
