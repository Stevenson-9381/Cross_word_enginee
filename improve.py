"""Self-improvement loop: 5 rounds in runs/<timestamp>/ starting from policy_v1.json."""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from collections import Counter
from datetime import datetime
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
NEWS_DIR = Path("data/news")
RUNS_DIR = Path("runs")
INITIAL_POLICY_PATH = Path("policy_v1.json")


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
    if (
        not isinstance(new_policy, dict)
        or not {"word_choice", "clue_style", "layout_preference"} <= set(new_policy)
    ):
        raise RuntimeError(f"Reflector returned invalid policy JSON: {list(resp.keys())}")
    new_policy["version"] = int(policy.get("version", 1)) + 1
    what_changed = str(resp.get("what_changed", "")).strip() or "Updated policy weights and notes."
    why = str(resp.get("why", "")).strip() or "Adjusted based on persona solve counts."
    return new_policy, what_changed, why


def prepare_run_dir(resume_dir: str | None) -> Path:
    if resume_dir:
        run_dir = Path(resume_dir)
        if not run_dir.is_dir():
            raise FileNotFoundError(f"Resume directory not found: {run_dir}")
        policy_path = run_dir / "policy.json"
        if not policy_path.exists():
            raise FileNotFoundError(f"Missing policy.json in resume directory: {policy_path}")
        (run_dir / "puzzles").mkdir(parents=True, exist_ok=True)
        print(f"Resuming run in {run_dir}", flush=True)
        return run_dir

    if not INITIAL_POLICY_PATH.exists():
        raise FileNotFoundError(f"Initial v1 policy file not found: {INITIAL_POLICY_PATH}")

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    run_dir = RUNS_DIR / stamp
    (run_dir / "puzzles").mkdir(parents=True, exist_ok=False)
    shutil.copyfile(INITIAL_POLICY_PATH, run_dir / "policy.json")
    print(f"Started new run in {run_dir} (seeded from {INITIAL_POLICY_PATH})", flush=True)
    return run_dir


def run_loop(dates: list[str], resume_dir: str | None = None) -> None:
    if len(dates) != 5 or len(set(dates)) != 5:
        raise ValueError("Provide exactly 5 distinct dates for the 5 rounds.")

    run_dir = prepare_run_dir(resume_dir)
    policy_path = run_dir / "policy.json"
    log_path = run_dir / "improvement_log.jsonl"
    puzzles_dir = run_dir / "puzzles"

    completed = load_completed_rounds(log_path)

    for idx, news_date in enumerate(dates, start=1):
        if news_date in completed:
            print(f"[resume] Round {idx} ({news_date}) already logged in {log_path}, skipping.", flush=True)
            continue

        puzzle_id = f"round-{idx}-{news_date}"
        puzzle_path = puzzles_dir / f"{puzzle_id}.json"
        print(f"\n=== ROUND {idx}/5: {news_date} ===", flush=True)

        # 1. Create (resume if puzzle already created)
        if not puzzle_path.exists():
            puzzle = create_puzzle_for_date(
                news_date=news_date,
                policy_path=policy_path,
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

        # 3. Validate puzzle — MUST stop BEFORE updating policy.json if invalid.
        errs = check_puzzle.check(puzzle)
        if errs:
            print(f"check_puzzle: FAIL {puzzle_path}", flush=True)
            for e in errs:
                print(f"  - {e}", flush=True)
            raise RuntimeError(
                f"Round {idx} ({news_date}) failed check_puzzle.py; stopping before policy update."
            )
        print(f"check_puzzle: PASS {puzzle_path}", flush=True)

        # 4. Read results, reflect, update run's policy.json
        policy_before = json.loads(policy_path.read_text(encoding="utf-8"))
        scores, topic_counts = summarize_results(puzzle)
        policy_after, what_changed, why = reflect_and_update_policy(
            policy_before, puzzle, scores, topic_counts, idx
        )
        policy_path.write_text(json.dumps(policy_after, ensure_ascii=False, indent=2), encoding="utf-8")

        entry = {
            "round": idx,
            "news_date": news_date,
            "puzzle_id": puzzle_id,
            "check_passed": True,
            "scores": scores,
            "topic_counts": topic_counts,
            "policy_version_before": int(policy_before.get("version", 1)),
            "policy_version_after": int(policy_after.get("version", 2)),
            "what_changed": what_changed,
            "why": why,
        }
        with log_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")

        print(f"Updated {policy_path} v{entry['policy_version_before']} -> v{entry['policy_version_after']}", flush=True)
        print(f"  what_changed: {what_changed}", flush=True)
        print(f"  why: {why}", flush=True)

    print(f"\nAll 5 rounds complete. Run folder: {run_dir}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the 5-round self-improvement loop.")
    parser.add_argument("--dates", nargs=5, default=DEFAULT_DATES, help="Five distinct YYYY-MM-DD dates.")
    parser.add_argument("--resume", default=None, help="Existing runs/<timestamp> directory to resume.")
    args = parser.parse_args()
    run_loop(args.dates, resume_dir=args.resume)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(1)
