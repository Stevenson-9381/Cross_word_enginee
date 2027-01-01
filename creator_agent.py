"""Creator agent: turn one day's news JSON + policy.json into a verified 9x9 crossword puzzle."""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

from grid_maker import TARGET_WORDS, number_grid, solve_grid
from llm_client import GROQ_MODEL, GROQ_URL, call_groq_cached, select_full_articles

load_dotenv()

PERSONAS = ("sports_fan", "entertainment_fan", "current_affairs_fan")
VALID_TOPICS = {"sports", "entertainment", "current_affairs", "other"}
MAX_CREATOR_ARTICLE_CHARS = 18000
MIN_ARTICLE_CHARS = 800
SKIP_URL_SUBSTRINGS = ("iplayer", "sounds", "videos", "programmes")


def filter_articles(articles: list[dict[str, Any]], news_date: str) -> list[dict[str, Any]]:
    """Keep only full articles (>= 800 chars), non-media URLs, and matching article date."""
    kept: list[dict[str, Any]] = []
    for art in articles:
        text = str(art.get("text", "")).strip()
        url = str(art.get("url", "")).strip()
        art_date = str(art.get("date", "")).strip()
        if len(text) < MIN_ARTICLE_CHARS:
            continue
        url_lower = url.lower()
        if any(token in url_lower for token in SKIP_URL_SUBSTRINGS):
            continue
        if not url.startswith("http"):
            continue
        if art_date != news_date:
            continue
        kept.append(art)
    return kept


def map_category_to_topic(category: str) -> str:
    cat = category.strip().lower()
    if cat == "sports":
        return "sports"
    if cat == "entertainment":
        return "entertainment"
    if cat in {"politics", "business", "tech", "current_affairs"}:
        return "current_affairs"
    return "other"


def call_groq_json(prompt: str, system: str) -> dict[str, Any]:
    """Call Groq openai/gpt-oss-120b with cache and rate-limit retry."""
    return call_groq_cached(
        system=system,
        user=prompt,
        temperature=0.4,
        max_completion_tokens=3072,
        reasoning_effort="low",
    )


def build_prompt(articles: list[dict[str, Any]], policy: dict[str, Any], news_date: str) -> str:
    word_pref = policy.get("word_choice", {})
    clue_pref = policy.get("clue_style", {})

    lines = [
        f"News date: {news_date}",
        "",
        "POLICY (follow strictly):",
        f"- Word choice topic weights: {json.dumps(word_pref.get('topic_weights', {}))}",
        f"- Preferred word length: {json.dumps(word_pref.get('preferred_length', {'min': 4, 'max': 8}))}",
        f"- Word choice notes: {word_pref.get('notes', '')}",
        f"- Clue difficulty: {clue_pref.get('difficulty', 'medium')}",
        f"- Clue style: {clue_pref.get('style', 'witty, crisp')}",
        f"- Clue notes: {clue_pref.get('notes', '')}",
        "",
        "TASK:",
        "Generate 24 to 28 candidate crossword entries strictly from the articles below.",
        "Return JSON with shape: {\"candidates\": [{\"answer\": \"...\", \"clue\": \"...\", \"topic\": \"...\", \"article_index\": 0}, ...]}",
        "",
        "HARD RULES:",
        "1. answer: uppercase A-Z ONLY, 3 to 9 letters, NO spaces/hyphens/digits.",
        "2. answer MUST appear verbatim (as a whole word, case-insensitive) inside the title or text of the article at article_index.",
        "3. clue: fun, crisp, grounded in that article, with ONE clear answer.",
        "4. clue MUST NOT contain the answer letters consecutively (ignoring spaces/punctuation/case).",
        "5. topic: one of sports, entertainment, current_affairs, other.",
        "6. Spread candidates across the articles so the 9x9 grid solver can intersect them cleanly.",
        "7. Do not invent facts or words outside the given articles.",
        "",
        "ARTICLES:",
    ]
    for idx, art in enumerate(articles):
        topic = map_category_to_topic(art.get("category", "other"))
        lines.append(
            f"\n--- ARTICLE {idx} [category={art.get('category', '')}, topic={topic}] ---\n"
            f"TITLE: {art.get('title', '')}\n"
            f"TEXT:\n{art.get('text', '')}"
        )
    return "\n".join(lines)


def validate_candidates(
    raw_candidates: list[dict[str, Any]],
    articles: list[dict[str, Any]],
    news_date: str,
) -> list[dict[str, Any]]:
    """Keep only candidates grounded in their source article and compliant with check_puzzle rules."""
    seen: set[str] = set()
    valid: list[dict[str, Any]] = []
    for item in raw_candidates:
        answer = str(item.get("answer", "")).strip().upper()
        clue = str(item.get("clue", "")).strip()
        if not re.fullmatch(r"[A-Z]{3,9}", answer):
            continue
        if not clue or answer in seen:
            continue

        # Must not contain the answer in clue (exact rule from check_puzzle.py).
        if answer.lower() in re.sub(r"[^a-z]", "", clue.lower()):
            continue

        try:
            idx = int(item["article_index"])
        except (KeyError, TypeError, ValueError):
            continue
        if not (0 <= idx < len(articles)):
            continue

        art = articles[idx]
        art_date = str(art.get("date", "")).strip()
        if art_date != news_date:
            continue
        haystack = f"{art.get('title', '')}\n{art.get('text', '')}"
        if not re.search(rf"(?<![A-Za-z]){re.escape(answer)}(?![A-Za-z])", haystack, re.IGNORECASE):
            continue

        topic = str(item.get("topic", "")).strip()
        if topic not in VALID_TOPICS:
            topic = map_category_to_topic(art.get("category", "other"))

        url = str(art.get("url", "")).strip()
        if not url.startswith("http"):
            continue

        seen.add(answer)
        valid.append(
            {
                "answer": answer,
                "clue": clue,
                "topic": topic,
                "source": {
                    "title": str(art.get("title", "")).strip(),
                    "url": url,
                    "published_date": art_date,
                },
            }
        )
    return valid


def create_puzzle_for_date(
    news_date: str,
    policy_path: Path,
    news_dir: Path,
    puzzle_id: str,
) -> dict[str, Any]:
    news_path = news_dir / f"{news_date}.json"
    if not news_path.exists():
        raise FileNotFoundError(f"News file not found: {news_path}")

    all_articles = json.loads(news_path.read_text(encoding="utf-8"))
    if not all_articles:
        raise RuntimeError(f"No articles found in {news_path}")

    eligible_articles = filter_articles(all_articles, news_date)
    if len(eligible_articles) < len(all_articles):
        print(
            f"Filtered {len(all_articles) - len(eligible_articles)} article(s) "
            f"(<{MIN_ARTICLE_CHARS} chars, media URL, or date mismatch)."
        )
    if not eligible_articles:
        raise RuntimeError(f"No eligible articles remain for {news_date} after filtering.")

    # Keep fewer FULL articles (never cut short) so prompt fits under TPM limits.
    articles = select_full_articles(eligible_articles, max_chars=MAX_CREATOR_ARTICLE_CHARS)
    if len(articles) < len(eligible_articles):
        print(
            f"Selected {len(articles)}/{len(eligible_articles)} full articles for "
            f"{news_date} to fit token budget."
        )

    policy = json.loads(policy_path.read_text(encoding="utf-8"))

    system = (
        "You are an expert crossword puzzle editor. "
        "Respond strictly with valid JSON matching the requested schema."
    )
    prompt = build_prompt(articles, policy, news_date)
    data = call_groq_json(prompt, system)
    raw = data.get("candidates", [])
    candidates = validate_candidates(raw, articles, news_date)
    print(f"LLM returned {len(raw)} candidates; {len(candidates)} passed strict grounding checks.")

    if len(candidates) < TARGET_WORDS:
        raise RuntimeError(
            f"Only {len(candidates)} valid candidates survived validation (need at least {TARGET_WORDS})."
        )

    grid, placed = solve_grid(
        candidates,
        target_count=TARGET_WORDS,
        layout_pref=policy.get("layout_preference"),
    )
    words = number_grid(grid, placed)
    plays = [
        {"persona": p, "attempts": [], "gave_up": False, "words_solved": 0}
        for p in PERSONAS
    ]
    return {
        "puzzle_id": puzzle_id,
        "news_date": news_date,
        "grid": grid,
        "words": words,
        "plays": plays,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Create a daily crossword puzzle from news JSON.")
    parser.add_argument("news_date", help="IST news date (YYYY-MM-DD) in data/news/.")
    parser.add_argument("--policy", default="policy.json", help="Path to policy.json.")
    parser.add_argument("--news-dir", default="data/news", help="Directory containing date JSON files.")
    parser.add_argument("--puzzle-id", default=None, help="Output puzzle_id (defaults to puzzle-<date>).")
    parser.add_argument("--output", default=None, help="Output JSON path (defaults to puzzles/<puzzle_id>.json).")
    args = parser.parse_args()

    puzzle_id = args.puzzle_id or f"puzzle-{args.news_date}"
    out_path = Path(args.output) if args.output else Path("puzzles") / f"{puzzle_id}.json"

    puzzle = create_puzzle_for_date(
        news_date=args.news_date,
        policy_path=Path(args.policy),
        news_dir=Path(args.news_dir),
        puzzle_id=puzzle_id,
    )
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(puzzle, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"Wrote {out_path}")
    print("\nGrid:")
    for row in puzzle["grid"]:
        print("  " + row)
    print("\nClues:")
    for w in puzzle["words"]:
        print(f"  {w['id']} [{w['topic']}] ({w['answer']}): {w['clue']}")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(1)
