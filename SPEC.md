# hf-papers-rss — Spec

An Atom 1.0 feed of Hugging Face's trending papers, regenerated hourly by a GitHub Action and served via GitHub Pages.

**Source:** https://huggingface.co/papers/trending
**Output URL (target):** https://<github-user>.github.io/hf-papers-rss/feed.xml

## Goals

- Subscribe in any RSS/Atom reader and see HF trending papers as they climb.
- Each entry includes enough information (title, upvotes, authors, full abstract) to triage without clicking through.
- Zero infrastructure to babysit: GitHub Actions cron + GitHub Pages, no servers.

## Non-goals

- Real-time updates (hourly is fine).
- Thumbnails, figures, comments, tags.
- arXiv mirroring or PDF caching.
- Cross-run dedup logic — RSS readers handle that via stable `<id>`.

## Architecture

```
.
├── scrape.py                 # main script: scrape → build feed → write docs/
├── test_scrape.py            # parses fixtures, asserts feed entries
├── tests/fixtures/
│   ├── trending.html         # one captured snapshot of /papers/trending
│   └── paper_detail.html     # one captured snapshot of a paper page
├── requirements.txt          # requests, beautifulsoup4, feedgen, pytest
├── docs/                     # GitHub Pages serves from here
│   ├── feed.xml              # generated, committed by the Action
│   └── index.html            # generated landing page
├── .github/workflows/update.yml
└── README.md
```

## scrape.py — behavior

1. **Fetch trending list.** `GET https://huggingface.co/papers/trending` with a normal browser User-Agent. If non-200 → exit non-zero (Action fails loudly; do **not** commit an empty feed).
2. **Parse paper cards.** For each card on the page, extract:
   - Paper page URL (e.g. `https://huggingface.co/papers/<id>`)
   - Title
   - Upvote count (int)
   - Submission date (if present in the card; otherwise fetch from detail page)
3. **Fetch each paper detail page.** Sleep 1.0s between fetches. Per-page extract:
   - Full abstract (cleaned, plain text or basic HTML)
   - Author list (names, comma-separated)
   - Submission date (authoritative)
   - On any per-paper failure: log a warning, **skip that paper for this run**, continue. Do NOT fail the whole run.
4. **Build the Atom feed** using `feedgen`:
   - Feed `<title>`: "Hugging Face Trending Papers"
   - Feed `<id>` / `<link rel="self">`: the GitHub Pages URL of `feed.xml`
   - Feed `<link rel="alternate">`: `https://huggingface.co/papers/trending`
   - Feed `<updated>`: now (UTC, ISO 8601)
   - Per entry:
     - `<title>` — `[▲ {upvotes}] {paper_title}`
     - `<id>` — HF paper page URL (stable forever — this is what readers dedupe on)
     - `<link>` — same URL
     - `<updated>` — paper submission date (UTC). If missing, fall back to "now".
     - `<author><name>` — first author
     - `<summary type="html">` — `<p>{abstract}</p><p><strong>Authors:</strong> {author_list}</p>`
5. **Write outputs:**
   - `docs/feed.xml` — pretty-printed Atom 1.0
   - `docs/index.html` — minimal landing page: project title, one-paragraph description, link to `feed.xml`, "last updated: {timestamp}" footer

## Resilience rules

- One paper detail fetch fails → skip that paper, keep building feed.
- Trending list fetch fails → exit non-zero, no commit.
- Empty trending list (parser returns 0 cards) → exit non-zero. Almost certainly means HF changed markup; better to alert than to silently publish an empty feed.
- Polite scraping: 1s between detail fetches, browser-like User-Agent, single concurrent request.

## Tests (`test_scrape.py`)

Use `pytest`. Parse the two fixture HTML files and assert:

1. `parse_trending(trending_html)` returns a list of card dicts with the expected keys, and the count matches what's actually in the fixture.
2. `parse_paper_detail(paper_html)` returns abstract, authors, date — non-empty strings / valid date.
3. `build_feed([...sample entries...])` produces well-formed Atom XML and contains the upvote-prefixed title format.

Tests run on every push (in the same workflow or a separate one — separate is cleaner).

## .github/workflows/update.yml

```yaml
name: update-feed
on:
  schedule:
    - cron: '0 * * * *'        # hourly
  workflow_dispatch: {}        # manual trigger
permissions:
  contents: write              # needed to push the regenerated feed
concurrency:                   # prevent overlapping runs
  group: update-feed
  cancel-in-progress: false
jobs:
  update:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with:
          python-version: '3.12'
          cache: pip
      - run: pip install -r requirements.txt
      - run: python scrape.py
      - name: commit + push if changed
        run: |
          if [[ -n "$(git status --porcelain docs/)" ]]; then
            git config user.name  "github-actions[bot]"
            git config user.email "41898282+github-actions[bot]@users.noreply.github.com"
            git add docs/
            git commit -m "update feed $(date -u +%Y-%m-%dT%H:%MZ)"
            git push
          else
            echo "no changes"
          fi
```

A second workflow `test.yml` runs `pytest` on push/PR — keeps the cron job clean.

## GitHub Pages setup (one-time, post-implementation)

1. Repo Settings → Pages → Source: "Deploy from branch" → Branch: `main` → Folder: `/docs` → Save.
2. Wait for the first Pages build (1–2 min).
3. Verify `https://<user>.github.io/hf-papers-rss/feed.xml` loads.
4. Subscribe in your RSS reader.

## Open items (decide before first run, not blockers for code)

- **GitHub account / repo URL.** Default plan: `Cwoodall6/hf-papers-rss` once `gh` auth is fixed. Will confirm before `gh repo create`.
- **Author display.** First-author-only in `<author>`, full list in `<summary>`. Reconsider only if a reader renders it badly.

## Definition of done

- `pytest` green locally and in CI.
- `python scrape.py` produces a valid Atom feed (validate with https://validator.w3.org/feed/ once published).
- Hourly Action ran successfully at least twice with one of those runs producing a commit (proves cron + push permissions).
- Feed loads in at least one real RSS reader and renders abstracts as expected.
