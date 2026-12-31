# Crossword Engine That Learns — One-Page Write-Up

## Goal
Build a daily news crossword generator that learns from play logs to produce 9×9, 8-word puzzles where each of three fixed personas (`sports_fan`, `entertainment_fan`, `current_affairs_fan`) solves **5 or 6 of 8 words**.

## Key Choices
- **Publisher RSS + full-text extraction**: `collect_news.py` uses BBC, The Hindu, and Ars Technica RSS feeds (no Google News), extracts full article text with `trafilatura`, groups by IST date, and never overwrites an existing date file.
- **Keep fewer full articles instead of truncating**: To stay within Groq's 8,000 tokens/minute limit (`openai/gpt-oss-120b`), `select_full_articles` drops extra articles round-robin by category while keeping every selected article intact.
- **Custom backtracking grid solver**: `grid_maker.py` places 8 connected `A–Z` words (3–9 letters) with empty boundary cells and empty perpendicular neighbors around newly filled cells so no accidental words form. Seed order, direction balance, and intersection preference read from `policy.json`.
- **Strict grounding before grid placement**: `creator_agent.py` rejects any LLM candidate whose answer is not a whole-word match inside its cited article's title/text, contains the answer letters inside the clue, or lacks a valid URL/date (`published_date == news_date`).
- **Fixed, isolated player + caching**: `player_agent.py` keeps the same `SYSTEM_PROMPT`, model (`openai/gpt-oss-120b`), and `TEMPERATURE = 0.0` with no memory between puzzles. `llm_client.py` caches responses by SHA-256 hash in `cache/llm/` so reruns and resumes do not re-spend tokens.

## What Was Rejected
- **Google News RSS and truncated articles**: Excluded in favor of publishers' own feeds and complete article text.
- **Single-seed middle-row placement**: Initial grid solver failed on 24 sample words when seeding only the longest word across row 4; varying seed words, directions, and rows solved it cleanly.
- **Strict `response_format: json_object` on `gpt-oss-120b`**: Returned `json_validate_failed` with empty output; switched to fenced-JSON extraction with parse retries.
- **Swallowing API quota errors in `player_agent.py`**: In Round 4, catching Groq `429` errors recorded fake empty guesses (`current_affairs_fan=0`). Fixed before Round 5 to re-raise API/quota errors cleanly.
- **Any UI, database, auth, API server, Docker, or extra personas**: Kept strictly to Python 3.11 and plain JSON/JSONL files.

## What the Creator Learned (5 Rounds, `improvement_log.jsonl`)
| Round | Date | Topics (of 8) | `sports_fan` | `entertainment_fan` | `current_affairs_fan` | Policy |
|---|---|---|---|---|---|---|
| 1 | `2026-11-28` | ent 2, ca 5, other 1 | 6/8 | 3/8 | 8/8 | v1 → v2 |
| 2 | `2026-12-09` | ca 8 | 0/8 (gave up) | 3/8 | 8/8 | v2 → v3 |
| 3 | `2026-12-23` | ent 5, ca 1, sp 2 | 7/8 | 7/8 | 4/8 | v3 → v4 |
| 4 | `2026-12-26` | ca 7, ent 1 | 2/8 (gave up) | 0/8 (gave up) | 0/8 (gave up)* | v4 → v5 |
| 5 | `2026-12-27` | ca 5, ent 3 | **5/8** | **6/8** | 7/8 | v5 → v6 |

*\*Round 4's `current_affairs_fan` turns all hit Groq's 200,000 tokens/day (TPD) limit (`Used 198569 / 200000`) and recorded empty guesses before the error-handling fix.*

Across the 5 rounds, the reflector updated `policy.json` (`v1` → `v6`) primarily by shifting topic weights in response to whichever persona overshot or undershot 5–6/8, adjusting clue directness, and tuning intersection preference. On Round 5, two personas landed inside 5–6/8 (`5/8` and `6/8`) and the third was 1 word over (`7/8`).

## Final Unseen Results (Frozen `policy.json` v6)
All 3 final files (`final-1.json`, `final-2.json`, `final-3.json`) passed `check_puzzle.py` structurally, and none of their dates were used in development or training:

| File | Date | `sports_fan` | `entertainment_fan` | `current_affairs_fan` | Target (5–6/8) |
|---|---|---|---|---|---|
| `final-1.json` | `2026-12-28` | **5/8** | **6/8** | **5/8** | 3/3 on target |
| `final-2.json` | `2026-12-29` | 4/8 | **5/8** | 7/8 | 1/3 on target |
| `final-3.json` | `2026-12-30` | 0/8 (0 attempts) | 0/8 (0 attempts) | 0/8 (0 attempts) | Unplayed on disk |

## Did It Improve?
**Partially / inconclusive on unseen data.**
- **Evidence of improvement**: In Round 1, scores were spread across `3`–`8` (`6, 3, 8`), and Round 2 swung to `0, 3, 8` on a single-topic day. By Round 5 (`5, 6, 7`) and unseen `final-1` (`5, 6, 5`), the puzzles came much closer to the 5–6/8 balance, with `final-1` hitting the target for all three personas.
- **Limits / misses**: `final-2` missed for two personas (`4/8` and `7/8`), and `final-3` was stopped before completing plays on disk due to Groq's 200,000 TPD limit (during the earlier aborted stdout run, `sports_fan` scored `7/8` — cached in `cache/llm/` — and `entertainment_fan` solved `3A` and `4D` before halting). In addition, `policy.json` only nudges the LLM prompt; the creator cannot force a missing topic on days whose selected RSS articles lack that category (e.g., `2026-12-09` had no entertainment articles).

## Where the Player Is Unlike a Real Person
- **No prior world knowledge constraint vs. LLM priors**: Even when instructed to use only what it read, an LLM can infer well-known names, places, or vocabulary (e.g., `entertainment_fan` and `sports_fan` solving `INFLATION`, `CREDIT`, or `PARIS` from headline/clue phrasing alone).
- **No right/wrong feedback, yet deterministic passing**: Real solvers feel stuck, revisit earlier clues, and erase conflicting crossing letters. Here each word is attempted at most once in order, and crossing letters come blindly from prior guesses.
- **Token-budget artifacts**: On long-context turns, `gpt-oss-120b` occasionally consumed its completion budget in reasoning and returned empty JSON, turning a solvable word into an empty miss.
- **No genuine taste or fun signal**: The player only measures solvability (correct/wrong), not whether a clue is witty, fair, or unambiguous.
