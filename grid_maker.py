"""9x9 crossword grid maker using a backtracking solver (standard library only)."""

from __future__ import annotations

import argparse
import json
import re
import time
from pathlib import Path
from typing import Any

SIZE = 9
TARGET_WORDS = 8
PERSONAS = ("sports_fan", "entertainment_fan", "current_affairs_fan")
VALID_TOPICS = {"sports", "entertainment", "current_affairs", "other"}


def normalize_candidates(raw_items: list[dict[str, Any]], news_date: str) -> list[dict[str, Any]]:
    """Keep unique A-Z words of length 3..9."""
    seen: set[str] = set()
    cleaned: list[dict[str, Any]] = []
    for item in raw_items:
        answer = str(item.get("answer", "")).strip().upper()
        if not re.fullmatch(r"[A-Z]+", answer):
            continue
        if not (3 <= len(answer) <= SIZE):
            continue
        if answer in seen:
            continue
        seen.add(answer)
        topic = item.get("topic", "other")
        if topic not in VALID_TOPICS:
            topic = "other"
        source = item.get("source") or {}
        cleaned.append(
            {
                "answer": answer,
                "clue": str(item.get("clue", "")).strip(),
                "topic": topic,
                "source": {
                    "title": str(source.get("title", "")),
                    "url": str(source.get("url", "")),
                    "published_date": str(source.get("published_date", news_date)),
                },
            }
        )
    return cleaned


def _in_bounds(r: int, c: int) -> bool:
    return 0 <= r < SIZE and 0 <= c < SIZE


def _can_place(
    board: list[list[str]],
    word: str,
    row: int,
    col: int,
    direction: str,
    require_cross: bool,
) -> tuple[bool, int]:
    """Check whether word fits without creating accidental adjacent words."""
    dr, dc = (0, 1) if direction == "across" else (1, 0)
    pr, pc = (1, 0) if direction == "across" else (0, 1)

    end_r = row + dr * (len(word) - 1)
    end_c = col + dc * (len(word) - 1)
    if not (_in_bounds(row, col) and _in_bounds(end_r, end_c)):
        return False, 0

    # Cells immediately before and after the word must be empty.
    br, bc = row - dr, col - dc
    ar, ac = end_r + dr, end_c + dc
    if _in_bounds(br, bc) and board[br][bc] != "#":
        return False, 0
    if _in_bounds(ar, ac) and board[ar][ac] != "#":
        return False, 0

    intersections = 0
    for i, ch in enumerate(word):
        r = row + dr * i
        c = col + dc * i
        cur = board[r][c]
        if cur == ch:
            intersections += 1
        elif cur != "#":
            return False, 0
        else:
            # Empty cell: perpendicular neighbors must be empty to avoid accidental words.
            for nr, nc in ((r - pr, c - pc), (r + pr, c + pc)):
                if _in_bounds(nr, nc) and board[nr][nc] != "#":
                    return False, 0

    if require_cross and intersections == 0:
        return False, 0
    return True, intersections


def _apply_word(
    board: list[list[str]], word: str, row: int, col: int, direction: str
) -> list[tuple[int, int]]:
    """Place word onto board and return the cells that were newly filled."""
    dr, dc = (0, 1) if direction == "across" else (1, 0)
    changed: list[tuple[int, int]] = []
    for i, ch in enumerate(word):
        r = row + dr * i
        c = col + dc * i
        if board[r][c] == "#":
            board[r][c] = ch
            changed.append((r, c))
    return changed


def _undo_cells(board: list[list[str]], changed: list[tuple[int, int]]) -> None:
    for r, c in changed:
        board[r][c] = "#"


def _is_connected(board: list[list[str]]) -> bool:
    cells = {(r, c) for r in range(SIZE) for c in range(SIZE) if board[r][c] != "#"}
    if not cells:
        return False
    seen: set[tuple[int, int]] = set()
    stack = [next(iter(cells))]
    while stack:
        r, c = stack.pop()
        if (r, c) in seen or (r, c) not in cells:
            continue
        seen.add((r, c))
        stack.extend(((r + 1, c), (r - 1, c), (r, c + 1), (r, c - 1)))
    return seen == cells


def _find_placements(
    board: list[list[str]],
    word: str,
    across_count: int,
    down_count: int,
    layout_pref: dict[str, Any] | None = None,
) -> list[tuple[int, int, str, int]]:
    """Return valid crossing placements sorted by heuristic score (best first)."""
    pref = layout_pref or {}
    prefer_balanced = bool(pref.get("prefer_balanced_directions", True))
    prefer_more_crosses = bool(pref.get("prefer_more_intersections", False))

    letter_positions: dict[str, list[tuple[int, int]]] = {}
    for r in range(SIZE):
        for c in range(SIZE):
            ch = board[r][c]
            if ch != "#":
                letter_positions.setdefault(ch, []).append((r, c))

    candidates: list[tuple[tuple[int, int, int], int, int, str, int]] = []
    seen_pos: set[tuple[int, int, str]] = set()
    center = (SIZE - 1) / 2.0

    for i, ch in enumerate(word):
        for r, c in letter_positions.get(ch, ()):
            for direction, dr, dc in (("across", 0, 1), ("down", 1, 0)):
                sr = r - dr * i
                sc = c - dc * i
                key = (sr, sc, direction)
                if key in seen_pos:
                    continue
                seen_pos.add(key)
                ok, crosses = _can_place(board, word, sr, sc, direction, require_cross=True)
                if not ok:
                    continue
                mid_r = sr + dr * (len(word) - 1) / 2.0
                mid_c = sc + dc * (len(word) - 1) / 2.0
                dist = int(abs(mid_r - center) + abs(mid_c - center))
                dir_balance = (
                    (down_count - across_count)
                    if direction == "across"
                    else (across_count - down_count)
                ) if prefer_balanced else 0
                cross_score = crosses if prefer_more_crosses else 0
                score = (cross_score, dir_balance, -dist)
                candidates.append((score, sr, sc, direction, crosses))

    candidates.sort(key=lambda x: x[0], reverse=True)
    return [(sr, sc, direction, crosses) for _, sr, sc, direction, crosses in candidates]


def solve_grid(
    candidates: list[dict[str, Any]],
    target_count: int = TARGET_WORDS,
    time_limit: float = 15.0,
    layout_pref: dict[str, Any] | None = None,
) -> tuple[list[str], dict[tuple[str, int, int], dict[str, Any]]]:
    """Backtracking solver that places exactly target_count connected words on a 9x9 grid."""
    if len(candidates) < target_count:
        raise ValueError(f"Need at least {target_count} valid candidates, got {len(candidates)}.")

    pref = layout_pref or {}
    preferred_seed_len = int(pref.get("preferred_seed_length", 6))

    # Prefer medium-to-long words that share more letters with the pool.
    letter_freq: dict[str, int] = {}
    for item in candidates:
        for ch in set(item["answer"]):
            letter_freq[ch] = letter_freq.get(ch, 0) + 1

    ordered = sorted(
        candidates,
        key=lambda item: (
            sum(letter_freq[ch] for ch in set(item["answer"])),
            -abs(len(item["answer"]) - preferred_seed_len),
        ),
        reverse=True,
    )

    deadline = time.monotonic() + time_limit

    seed_configs = [
        (seed_idx, row, direction)
        for seed_idx in range(min(len(ordered), 12))
        for direction in ("across", "down")
        for row in (SIZE // 2, 2, 6, 3, 5)
    ]

    for seed_idx, seed_pos, seed_dir in seed_configs:
        if time.monotonic() > deadline:
            break
        seed = ordered[seed_idx]
        seed_word = seed["answer"]
        board = [["#"] * SIZE for _ in range(SIZE)]
        if seed_dir == "across":
            sr0, sc0 = seed_pos, (SIZE - len(seed_word)) // 2
        else:
            sr0, sc0 = (SIZE - len(seed_word)) // 2, seed_pos
        changed = _apply_word(board, seed_word, sr0, sc0, seed_dir)
        placed: dict[tuple[str, int, int], dict[str, Any]] = {
            (seed_dir, sr0 + 1, sc0 + 1): seed
        }
        used = {seed_idx}
        nodes = 0
        max_nodes_per_seed = 2500

        def backtrack(across_count: int, down_count: int) -> bool:
            nonlocal nodes
            if len(placed) == target_count:
                return _is_connected(board)
            nodes += 1
            if nodes > max_nodes_per_seed or time.monotonic() > deadline:
                return False

            remaining_needed = target_count - len(placed)
            if len(ordered) - len(used) < remaining_needed:
                return False

            options: list[tuple[int, list[tuple[int, int, str, int]]]] = []
            for idx, item in enumerate(ordered):
                if idx in used:
                    continue
                pl = _find_placements(
                    board, item["answer"], across_count, down_count, layout_pref=pref
                )
                if pl:
                    options.append((idx, pl))

            if len(options) < remaining_needed:
                return False

            # Prefer words with more valid placements and balanced lengths.
            options.sort(
                key=lambda pair: (
                    len(pair[1]),
                    -abs(len(ordered[pair[0]]["answer"]) - preferred_seed_len),
                ),
                reverse=True,
            )

            for idx, pl in options[:10]:
                item = ordered[idx]
                word = item["answer"]
                for sr, sc, direction, _ in pl[:10]:
                    new_cells = _apply_word(board, word, sr, sc, direction)
                    key = (direction, sr + 1, sc + 1)
                    placed[key] = item
                    used.add(idx)
                    na = across_count + (1 if direction == "across" else 0)
                    nd = down_count + (1 if direction == "down" else 0)
                    if backtrack(na, nd):
                        return True
                    used.remove(idx)
                    del placed[key]
                    _undo_cells(board, new_cells)
            return False

        init_a = 1 if seed_dir == "across" else 0
        init_d = 1 if seed_dir == "down" else 0
        if backtrack(init_a, init_d):
            return ["".join(row) for row in board], placed
        _undo_cells(board, changed)

    raise RuntimeError("Could not build a connected 9x9 grid with 8 words from these candidates.")


def number_grid(
    grid: list[str],
    placed: dict[tuple[str, int, int], dict[str, Any]],
) -> list[dict[str, Any]]:
    """Apply standard crossword numbering (1A, 2D, ...), 1-indexed row/col."""
    at = lambda r, c: grid[r][c] if _in_bounds(r, c) else "#"
    words: list[dict[str, Any]] = []
    num = 0
    for r in range(SIZE):
        for c in range(SIZE):
            if at(r, c) == "#":
                continue
            starts: list[tuple[str, str]] = []
            for direction, dr, dc in (("across", 0, 1), ("down", 1, 0)):
                if at(r - dr, c - dc) == "#" and at(r + dr, c + dc) != "#":
                    w = ""
                    y, x = r, c
                    while at(y, x) != "#":
                        w += at(y, x)
                        y += dr
                        x += dc
                    starts.append((direction, w))
            if starts:
                num += 1
                for direction, answer in starts:
                    key = (direction, r + 1, c + 1)
                    meta = placed.get(key)
                    if meta is None or meta["answer"] != answer:
                        raise RuntimeError(
                            f"Grid mismatch at {num}{direction[0].upper()} ({key}): "
                            f"grid has {answer!r}, placed has {meta['answer'] if meta else None!r}"
                        )
                    words.append(
                        {
                            "id": f"{num}{direction[0].upper()}",
                            "direction": direction,
                            "row": r + 1,
                            "col": c + 1,
                            "answer": answer,
                            "clue": meta["clue"],
                            "topic": meta["topic"],
                            "source": meta["source"],
                        }
                    )
    if len(words) != TARGET_WORDS:
        raise RuntimeError(f"Expected {TARGET_WORDS} numbered words, got {len(words)}.")
    return words


def build_puzzle(
    raw_candidates: list[dict[str, Any]],
    puzzle_id: str,
    news_date: str,
    plays: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Build a complete puzzle JSON object matching sample_puzzle.json."""
    candidates = normalize_candidates(raw_candidates, news_date)
    if not (20 <= len(candidates) <= 30):
        print(f"[warn] received {len(candidates)} valid candidates (expected 20-30).")
    grid, placed = solve_grid(candidates, target_count=TARGET_WORDS)
    words = number_grid(grid, placed)
    if plays is None:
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


def sample_candidates(news_date: str) -> list[dict[str, Any]]:
    """24 sample words for verifying the Phase 2 grid maker against check_puzzle.py."""
    items = [
        ("TRAILER", "Two-minute film preview released ahead of premiere", "entertainment"),
        ("WICKET", "It fell on the final delivery to decide the match", "sports"),
        ("ALBUM", "New full-length studio record dropped at midnight", "entertainment"),
        ("BUDGET", "Annual government spending and tax plan", "current_affairs"),
        ("MEDAL", "Podium prize awarded to the top finisher", "sports"),
        ("MERGER", "Agreement combining two rival corporations", "current_affairs"),
        ("ACTOR", "Screen performer taking on a lead role", "entertainment"),
        ("SINGER", "Vocalist touring stadiums this season", "entertainment"),
        ("STRIKER", "Forward charged with scoring goals", "sports"),
        ("CAPTAIN", "Team leader who calls the coin toss", "sports"),
        ("TARIFF", "Tax imposed on imported goods", "current_affairs"),
        ("SUMMIT", "High-level meeting between world leaders", "current_affairs"),
        ("CONCERT", "Live musical show in an arena", "entertainment"),
        ("DERBY", "Heated local match between rival clubs", "sports"),
        ("ELECTION", "Public vote to choose representatives", "current_affairs"),
        ("SERIES", "Multi-episode show streaming weekly", "entertainment"),
        ("STADIUM", "Large venue hosting major matches", "sports"),
        ("MARKET", "Place where shares and commodities trade", "current_affairs"),
        ("REVENUE", "Total income earned before expenses", "current_affairs"),
        ("DRAMA", "Genre focused on emotional conflict", "entertainment"),
        ("TENNIS", "Racket sport played on grass or clay", "sports"),
        ("SENATE", "Upper legislative chamber debating a bill", "current_affairs"),
        ("STUDIO", "Company producing films and television", "entertainment"),
        ("PLAYER", "Athlete taking part in a match", "sports"),
    ]
    return [
        {
            "answer": ans,
            "clue": clue,
            "topic": topic,
            "source": {
                "title": f"Sample headline for {ans.lower()}",
                "url": f"https://example.com/sample/{ans.lower()}",
                "published_date": news_date,
            },
        }
        for ans, clue, topic in items
    ]


def main() -> None:
    parser = argparse.ArgumentParser(description="Build a 9x9 crossword grid with 8 words.")
    parser.add_argument("output", nargs="?", default="sample_generated_puzzle.json")
    parser.add_argument("--input", help="Optional JSON file containing candidate word objects.")
    parser.add_argument("--puzzle-id", default="grid-test-1")
    parser.add_argument("--news-date", default="2026-12-30")
    args = parser.parse_args()

    if args.input:
        with Path(args.input).open("r", encoding="utf-8") as f:
            raw = json.load(f)
    else:
        raw = sample_candidates(args.news_date)

    puzzle = build_puzzle(raw, puzzle_id=args.puzzle_id, news_date=args.news_date)
    out_path = Path(args.output)
    out_path.write_text(json.dumps(puzzle, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"Wrote {out_path}")
    print("\nGrid:")
    for row in puzzle["grid"]:
        print("  " + row)
    print("\nWords:")
    for w in puzzle["words"]:
        print(f"  {w['id']} ({w['direction']} r{w['row']} c{w['col']}): {w['answer']}")


if __name__ == "__main__":
    main()
