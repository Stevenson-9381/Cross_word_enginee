"""Collect news articles from publishers' own RSS feeds and save one JSON file per IST date."""

from __future__ import annotations

import calendar
import json
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import feedparser
import trafilatura

IST = ZoneInfo("Asia/Kolkata")
OUTPUT_DIR = Path("data/news")
MAX_PER_CATEGORY = 2
MIN_TEXT_CHARS = 150

# Publishers' own RSS feeds (no Google News).
FEEDS: dict[str, list[str]] = {
    "sports": [
        "https://feeds.bbci.co.uk/sport/rss.xml",
        "https://www.thehindu.com/sport/feeder/default.rss",
    ],
    "entertainment": [
        "https://feeds.bbci.co.uk/news/entertainment_and_arts/rss.xml",
        "https://www.thehindu.com/entertainment/feeder/default.rss",
    ],
    "politics": [
        "https://feeds.bbci.co.uk/news/politics/rss.xml",
        "https://www.thehindu.com/news/national/feeder/default.rss",
    ],
    "business": [
        "https://feeds.bbci.co.uk/news/business/rss.xml",
        "https://www.thehindu.com/business/feeder/default.rss",
    ],
    "tech": [
        "https://feeds.bbci.co.uk/news/technology/rss.xml",
        "https://feeds.arstechnica.com/arstechnica/index",
    ],
}


def entry_date_ist(entry: feedparser.FeedParserDict) -> str | None:
    """Return the entry's publication date in IST (YYYY-MM-DD), or None if missing."""
    parsed = entry.get("published_parsed") or entry.get("updated_parsed")
    if not parsed:
        return None
    dt_utc = datetime.fromtimestamp(calendar.timegm(parsed), tz=timezone.utc)
    return dt_utc.astimezone(IST).strftime("%Y-%m-%d")


def fetch_candidates() -> dict[str, dict[str, list[dict[str, str]]]]:
    """Fetch RSS entries grouped as candidates[date_ist][category]."""
    candidates: dict[str, dict[str, list[dict[str, str]]]] = defaultdict(
        lambda: defaultdict(list)
    )
    seen_urls: set[str] = set()

    for category, urls in FEEDS.items():
        for feed_url in urls:
            feed = feedparser.parse(feed_url)
            if feed.bozo and not feed.entries:
                print(
                    f"[warn] failed to parse {category} feed {feed_url}: {feed.bozo_exception}",
                    file=sys.stderr,
                )
                continue

            for entry in feed.entries:
                url = (entry.get("link") or "").strip()
                title = (entry.get("title") or "").strip()
                date_str = entry_date_ist(entry)
                if not url or not title or not date_str or url in seen_urls:
                    continue
                seen_urls.add(url)
                candidates[date_str][category].append(
                    {"title": title, "url": url, "date": date_str, "category": category}
                )

    return candidates


def extract_article_text(url: str) -> str | None:
    """Download and extract full article text with trafilatura."""
    downloaded = trafilatura.fetch_url(url)
    if not downloaded:
        return None
    text = trafilatura.extract(
        downloaded,
        include_comments=False,
        include_tables=False,
    )
    if not text or len(text.strip()) < MIN_TEXT_CHARS:
        return None
    return text.strip()


def save_date_file(date_str: str, articles: list[dict[str, str]]) -> bool:
    """Write articles for date_str exclusively; never overwrite an existing date."""
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    out_path = OUTPUT_DIR / f"{date_str}.json"
    if out_path.exists():
        print(f"[skip] {date_str}: file already exists ({out_path})")
        return False

    try:
        with out_path.open("x", encoding="utf-8") as f:
            json.dump(articles, f, ensure_ascii=False, indent=2)
    except FileExistsError:
        print(f"[skip] {date_str}: file already exists ({out_path})")
        return False
    return True


def report_saved_dates() -> None:
    """Print each saved date file and its article count."""
    print("\nSaved news files (IST date -> article count):")
    files = sorted(OUTPUT_DIR.glob("*.json")) if OUTPUT_DIR.exists() else []
    if not files:
        print("  (none)")
        return
    for path in files:
        with path.open("r", encoding="utf-8") as f:
            articles = json.load(f)
        print(f"  {path.stem}: {len(articles)} articles")


def main() -> None:
    candidates = fetch_candidates()
    if not candidates:
        print("No RSS entries found.")
        report_saved_dates()
        return

    for date_str in sorted(candidates):
        out_path = OUTPUT_DIR / f"{date_str}.json"
        if out_path.exists():
            print(f"[skip] {date_str}: already collected")
            continue

        articles: list[dict[str, str]] = []
        for category in FEEDS:
            kept = 0
            for item in candidates[date_str].get(category, []):
                if kept >= MAX_PER_CATEGORY:
                    break
                text = extract_article_text(item["url"])
                if not text:
                    continue
                articles.append(
                    {
                        "title": item["title"],
                        "url": item["url"],
                        "date": item["date"],
                        "category": item["category"],
                        "text": text,
                    }
                )
                kept += 1

        if articles:
            if save_date_file(date_str, articles):
                print(f"[saved] {date_str}: {len(articles)} articles -> {out_path}")
        else:
            print(f"[skip] {date_str}: no full articles extracted")

    report_saved_dates()


if __name__ == "__main__":
    main()
