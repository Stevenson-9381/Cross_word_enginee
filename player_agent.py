"""Player agent: three fixed personas play a crossword puzzle without learning or memory."""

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

load_dotenv()

from llm_client import call_groq_cached, select_full_articles

TEMPERATURE = 0.0
MAX_COMPLETION_TOKENS = 1024
SIZE = 9
MAX_READING_CHARS = 18000

PERSONA_SPECS: dict[str, dict[str, Any]] = {
    "sports_fan": {
        "limit": 3,
        "categories": {"sports"},
        "description": "You are a sports fan. You read full sports articles, and only headlines for other topics.",
    },
    "entertainment_fan": {
        "limit": 4,
        "categories": {"entertainment"},
        "description": "You are an entertainment fan. You read full film, music, and celebrity articles, and only headlines for other topics.",
    },
    "current_affairs_fan": {
        "limit": 6,
        "categories": {"politics", "business", "tech", "current_affairs"},
        "description": "You are a current affairs fan. You read full politics, business, and tech articles, and only headlines for other topics.",
    },
}

SYSTEM_PROMPT = (
    "You are playing a daily news crossword puzzle. "
    "Use ONLY what your persona read in the provided articles and headlines. "
    "Do not use outside knowledge. "
    "You must pick exactly ONE unattempted word per turn and make ONE guess (or empty string \"\" if you cannot tell from what you read). "
    "You are never told whether previous guesses were right or wrong. "
    "Respond strictly with a JSON object: {\"word\": \"<ID>\", \"guess\": \"<LETTERS_OR_EMPTY>\"}"
)


def call_groq_turn(user_prompt: str) -> dict[str, Any]:
    """Call Groq openai/gpt-oss-120b with fixed model, prompt, temperature, and cache."""
    return call_groq_cached(
        system=SYSTEM_PROMPT,
        user=user_prompt,
        temperature=TEMPERATURE,
        max_completion_tokens=MAX_COMPLETION_TOKENS,
        reasoning_effort="low",
    )


def build_persona_reading(persona: str, articles: list[dict[str, Any]]) -> str:
    """Full articles for persona's categories; headlines only for all other categories."""
    allowed = PERSONA_SPECS[persona]["categories"]
    in_topic = [a for a in articles if str(a.get("category", "")).strip().lower() in allowed]
    in_topic_kept = select_full_articles(in_topic, max_chars=MAX_READING_CHARS)
    kept_urls = {a.get("url", "") for a in in_topic_kept}

    parts: list[str] = []
    for art in articles:
        cat = str(art.get("category", "")).strip().lower()
        title = str(art.get("title", "")).strip()
        if cat in allowed and art.get("url", "") in kept_urls:
            text = str(art.get("text", "")).strip()
            parts.append(f"[FULL ARTICLE | {cat}] {title}\n{text}")
        else:
            parts.append(f"[HEADLINE ONLY | {cat}] {title}")
    return "\n\n".join(parts)


def word_cells(word: dict[str, Any]) -> list[tuple[int, int]]:
    r0 = int(word["row"]) - 1
    c0 = int(word["col"]) - 1
    dr, dc = (0, 1) if word["direction"] == "across" else (1, 0)
    return [(r0 + dr * i, c0 + dc * i) for i in range(len(word["answer"]))]


def word_pattern(word: dict[str, Any], guess_board: list[list[str]]) -> str:
    return "".join(guess_board[r][c] for r, c in word_cells(word))


def play_persona(
    persona: str,
    puzzle: dict[str, Any],
    articles: list[dict[str, Any]],
) -> dict[str, Any]:
    """Run one persona on one puzzle with zero memory from prior puzzles."""
    spec = PERSONA_SPECS[persona]
    limit = spec["limit"]
    reading = build_persona_reading(persona, articles)

    words_by_id = {w["id"]: w for w in puzzle["words"]}
    remaining_ids = [w["id"] for w in puzzle["words"]]
    guess_board = [["_" for _ in range(SIZE)] for _ in range(SIZE)]

    attempts: list[dict[str, str]] = []
    solved: set[str] = set()
    streak = 0

    print(f"\n[{persona}] limit={limit}, words={len(remaining_ids)}", flush=True)

    while remaining_ids and streak < limit:
        clues_block = []
        for wid in remaining_ids:
            w = words_by_id[wid]
            pattern = word_pattern(w, guess_board)
            clues_block.append(
                f"- {wid} ({w['direction']}, length {len(w['answer'])}, pattern {pattern}): {w['clue']}"
            )

        user_prompt = (
            f"{spec['description']}\n"
            f"Use ONLY what you read below to solve the puzzle.\n\n"
            f"WHAT YOU READ:\n{reading}\n\n"
            f"UNATTEMPTED WORDS (pattern uses '_' for unknown letters, letters from your OWN earlier guesses):\n"
            + "\n".join(clues_block)
            + "\n\nPick ONE unattempted word id and make ONE guess (uppercase A-Z matching its exact length, or \"\" to pass).\n"
            "Return JSON: {\"word\": \"<ID>\", \"guess\": \"<GUESS>\"}"
        )

        resp = None
        last_exc: Exception | None = None
        for turn_try in range(3):
            try:
                resp = call_groq_turn(user_prompt)
                break
            except Exception as exc:
                last_exc = exc
                if "GROQ_API_KEY" in str(exc) or "Groq API error 429" in str(exc):
                    raise
                if turn_try < 2:
                    print(
                        f"  [turn retry {turn_try + 1}/2] {exc}; retrying {remaining_ids[0]}...",
                        flush=True,
                    )
                    time.sleep(2.0)
                    continue
                raise
        if resp is None:
            raise RuntimeError(f"Player turn failed after retries: {last_exc}")

        chosen_id = str(resp.get("word", "")).strip().upper()
        if chosen_id not in remaining_ids:
            chosen_id = remaining_ids[0]

        raw_guess = str(resp.get("guess", "")).strip().upper()
        guess = re.sub(r"[^A-Z]", "", raw_guess)

        remaining_ids.remove(chosen_id)
        attempts.append({"word": chosen_id, "guess": guess})

        word = words_by_id[chosen_id]
        # Update persona's own board with its own guess (never reveal truth).
        if guess and len(guess) == len(word["answer"]):
            for (r, c), ch in zip(word_cells(word), guess):
                guess_board[r][c] = ch

        # Simulator-only scoring (never fed back to the LLM).
        if guess == word["answer"]:
            solved.add(chosen_id)
            streak = 0
            status = "correct"
        else:
            streak += 1
            status = f"miss ({streak}/{limit})"

        print(f"  turn {len(attempts)}: {chosen_id} -> {guess!r} [{status}]", flush=True)

    gave_up = streak >= limit
    print(f"[{persona}] done: words_solved={len(solved)}, gave_up={gave_up}", flush=True)
    return {
        "persona": persona,
        "attempts": attempts,
        "gave_up": gave_up,
        "words_solved": len(solved),
    }


def play_puzzle(puzzle_path: Path, news_dir: Path) -> dict[str, Any]:
    puzzle = json.loads(puzzle_path.read_text(encoding="utf-8"))
    news_path = news_dir / f"{puzzle['news_date']}.json"
    if not news_path.exists():
        raise FileNotFoundError(f"News file not found: {news_path}")
    articles = json.loads(news_path.read_text(encoding="utf-8"))

    plays = [
        play_persona(persona, puzzle, articles)
        for persona in ("sports_fan", "entertainment_fan", "current_affairs_fan")
    ]
    puzzle["plays"] = plays
    puzzle_path.write_text(json.dumps(puzzle, ensure_ascii=False, indent=2), encoding="utf-8")
    return puzzle


def main() -> None:
    parser = argparse.ArgumentParser(description="Run all three player personas on a puzzle JSON.")
    parser.add_argument("puzzle", help="Path to puzzle JSON file to play and update.")
    parser.add_argument("--news-dir", default="data/news", help="Directory containing date JSON files.")
    args = parser.parse_args()

    puzzle_path = Path(args.puzzle)
    play_puzzle(puzzle_path, Path(args.news_dir))
    print(f"\nUpdated {puzzle_path} with all three plays.")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(1)
