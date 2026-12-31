"""Self-improvement loop: 5 rounds (create -> play -> analyze -> update policy.json) with resume."""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

import check_puzzle
from creator_agent import create_puzzle_for_date
from llm_client import call_groq_cached
from player_agent import play_puzzle

DEFAULT_DATES = [
    "2026-11-28",
    "2026-12-09",
    "2026-12-23",
    "2026-12-26",
    "2026-12-27",
]
LOG_PATH = Path("improvement_log.jsonl")
POLICY_PATH = Path("policy.json")
NEWS_DIR = Path("data/news")
PUZZLES_DIR = Path("puzzles")


def load_completed_rounds(log_path: Path) -> set[str]:
    if not log_path.exists():
        return set()
    done: set[str] = set()
    for line in log_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        entry = json.loads(line)
        done.add(entry["news_date"])
    return done


def summarize_results(puzzle: dict[str, Any]) -> tuple[dict[str, Any], dict[str, int]]:
    scores: dict[str, Any] = {}
    for play in puzzle["plays"]:
        scores[play["persona"]] = {
            "words_solved": play["words_solved"],
            "gave_up": play["gave_up"],
            "attempts": len(play["attempts"]),
        }
    topic_counts = dict(Counter(w["topic"] for w in puzzle["words"]))
    return scores, topic_counts


def reflect_and_update_policy(
    policy: dict[str, Any],
    puzzle: dict[str, Any],
    scores: dict[str, Any],
    topic_counts: dict[str, int],
    round_num: int,
) -> tuple[dict[str, Any], str, str]:
    """Use Groq to analyze round results and produce the next policy.json."""
    system = (
        "You are tuning a crossword creator policy so that each of three personas "
        "(sports_fan, entertainment_fan, current_affairs_fan) solves 5 or 6 of 8 words. "
        "Respond strictly with valid JSON."
    )
    clue_summary = [
        {"id": w["id"], "topic": w["topic"], "answer": w["answer"], "clue": w["clue"]}
        for w in puzzle["words"]
    ]
    user = (
        f"ROUND {round_num} ({puzzle['news_date']})\n"
        f"GOAL: Each persona solves 5 or 6 of 8 words.\n\n"
        f"CURRENT POLICY:\n{json.dumps(policy, indent=2)}\n\n"
        f"PUZZLE TOPIC COUNTS: {json.dumps(topic_counts)}\n"
        f"PUZZLE WORDS & CLUES:\n{json.dumps(clue_summary, indent=2)}\n\n"
        f"PERSONA SCORES:\n{json.dumps(scores, indent=2)}\n\n"
        "Analyze why each persona scored above or below 5-6/8.\n"
        "Return JSON with exactly these keys:\n"
        "{\n"
        '  "new_policy": { ... full updated policy with word_choice, clue_style, layout_preference ... },\n'
        '  "what_changed": "short concrete summary of policy edits",\n'
        '  "why": "short explanation grounded in the scores and clues above"\n'
        "}"
    )

    resp = call_groq_cached(
        system=system,
        user=user,
        temperature=0.2,
        max_completion_tokens=1536,
        reasoning_effort="low",
    )
    new_policy = resp.get("new_policy")
    if not isinstance(new_policy, dict) or not {"word_choice", "clue_style", "layout_preference"} <= set(new_policy):
        raise RuntimeError(f"Reflector returned invalid policy JSON: {list(resp.keys())}")
    new_policy["version"] = int(policy.get("version", 1)) + 1
    what_changed = str(resp.get("what_changed", "")).strip() or "Updated policy weights and notes."
    why = str(resp.get("why", "")).strip() or "Adjusted based on persona solve counts."
    return new_policy, what_changed, why


def run_loop(dates: list[str]) -> None:
    if len(dates) != 5 or len(set(dates)) != 5:
        raise ValueError("Provide exactly 5 distinct dates for the 5 rounds.")

    PUZZLES_DIR.mkdir(parents=True, exist_ok=True)
    completed = load_completed_rounds(LOG_PATH)

    for idx, news_date in enumerate(dates, start=1):
        if news_date in completed:
            print(f"[resume] Round {idx} ({news_date}) already logged in {LOG_PATH}, skipping.", flush=True)
            continue

        puzzle_id = f"round-{idx}-{news_date}"
        puzzle_path = PUZZLES_DIR / f"{puzzle_id}.json"
        print(f"\n=== ROUND {idx}/5: {news_date} ===", flush=True)

        # 1. Create (resume if puzzle already created)
        if not puzzle_path.exists():
            puzzle = create_puzzle_for_date(
                news_date=news_date,
                policy_path=POLICY_PATH,
                news_dir=NEWS_DIR,
                puzzle_id=puzzle_id,
            )
            puzzle_path.write_text(json.dumps(puzzle, ensure_ascii=False, indent=2), encoding="utf-8")
            print(f"Created {puzzle_path}", flush=True)
        else:
            puzzle = json.loads(puzzle_path.read_text(encoding="utf-8"))
            print(f"[resume] Reusing existing {puzzle_path}", flush=True)

        # 2. Play (resume if all 3 personas already have attempts)
        already_played = (
            len(puzzle.get("plays", [])) == 3
            and all(isinstance(p.get("attempts"), list) and len(p["attempts"]) > 0 for p in puzzle["plays"])
        )
        if not already_played:
            puzzle = play_puzzle(puzzle_path, NEWS_DIR)
        else:
            print(f"[resume] Reusing existing plays in {puzzle_path}", flush=True)

        # 3. Validate puzzle
        errs = check_puzzle.check(puzzle)
        check_passed = len(errs) == 0
        print(f"check_puzzle: {'PASS' if check_passed else 'FAIL'} {puzzle_path}", flush=True)
        if errs:
            for e in errs:
                print(f"  - {e}", flush=True)

        # 4. Read results, reflect, update policy.json
        policy_before = json.loads(POLICY_PATH.read_text(encoding="utf-8"))
        scores, topic_counts = summarize_results(puzzle)
        policy_after, what_changed, why = reflect_and_update_policy(
            policy_before, puzzle, scores, topic_counts, idx
        )
        POLICY_PATH.write_text(json.dumps(policy_after, ensure_ascii=False, indent=2), encoding="utf-8")

        entry = {
            "round": idx,
            "news_date": news_date,
            "puzzle_id": puzzle_id,
            "check_passed": check_passed,
            "scores": scores,
            "topic_counts": topic_counts,
            "policy_version_before": int(policy_before.get("version", 1)),
            "policy_version_after": int(policy_after.get("version", 2)),
            "what_changed": what_changed,
            "why": why,
        }
        with LOG_PATH.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")

        print(f"Updated policy.json v{entry['policy_version_before']} -> v{entry['policy_version_after']}", flush=True)
        print(f"  what_changed: {what_changed}", flush=True)
        print(f"  why: {why}", flush=True)

    print(f"\nAll 5 rounds complete. Log saved to {LOG_PATH}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the 5-round self-improvement loop.")
    parser.add_argument("--dates", nargs=5, default=DEFAULT_DATES, help="Five distinct YYYY-MM-DD dates.")
    args = parser.parse_args()
    run_loop(args.dates)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(1)
