# hf-papers-rss

An Atom feed of [Hugging Face's trending papers](https://huggingface.co/papers/trending), regenerated hourly by GitHub Actions and served via GitHub Pages.

**Subscribe:** <https://cwoodall6.github.io/hf-papers-rss/feed.xml>

## What's in each entry

- Title prefixed with the upvote count: `[▲ 42] Paper Title`
- Link to the HF paper page (which links onward to arXiv, code, etc.)
- Full abstract
- Author list

## How it works

`scrape.py` pulls `/papers/trending`, then visits each paper's page to grab the abstract and authors, and writes `docs/feed.xml` (Atom 1.0). The `update-feed` workflow runs hourly on cron, commits the file if it changed, and pushes; GitHub Pages serves the `/docs` folder.

If a single paper page fails to fetch, that entry is skipped for the cycle and retried next hour. If the trending page itself fails or returns zero cards, the run aborts non-zero so a stale (or empty) feed is never published.

## Local development

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/pytest        # parser tests against captured fixtures
.venv/bin/python scrape.py   # writes docs/feed.xml + docs/index.html
```

Override the self-link emitted into the feed (e.g. for a fork) with:

```bash
FEED_SELF_URL=https://example.com/feed.xml python scrape.py
```
