# Crossword Engine That Learns — One-Page Write-Up

## Goal
Build a daily news crossword generator that learns from play logs to produce 9×9, 8-word puzzles where three fixed personas (`sports_fan`, `entertainment_fan`, `current_affairs_fan`) each solve **5 or 6 of 8 words**.

## Key Choices & What Was Rejected
- **Publisher RSS + full-text extraction**: `collect_news.py` uses BBC, The Hindu, and Ars Technica RSS feeds (Google News rejected), extracts full text with `trafilatura`, saves one file per IST date, and never overwrites existing dates.
- **Keep fewer full articles instead of cutting them**: To fit Groq's 8,000 TPM limit (`openai/gpt-oss-120b`), `select_full_articles` drops extra articles round-robin by category while keeping every chosen article intact.
- **Backtracking 9×9 solver (`grid_maker.py`)**: Places 8 connected `A–Z` words (3–9 letters) with empty boundary cells and empty perpendicular neighbors around new cells so no accidental words form. Single-seed row-4 placement was rejected after failing on 24 sample words.
- **Strict grounding (`creator_agent.py`)**: Rejects candidates not appearing as whole words in their cited article, clues containing the answer letters, or missing/mismatched URLs or dates. Strict `response_format: json_object` on `gpt-oss-120b` was rejected after returning `json_validate_failed`.
- **Fixed player + disk cache (`player_agent.py`, `llm_client.py`)**: Same `SYSTEM_PROMPT`, model (`openai/gpt-oss-120b`), and `TEMPERATURE = 0.0` with no memory between puzzles. Responses are cached by SHA-256 hash in `cache/llm/`.

## Changes Disclosed After Review
- `improve.py` now creates a new `runs/<timestamp>/` folder seeded from recovered `policy_v1.json`, supports `--resume`, and stops before updating policy if `check_puzzle.py` fails. Root `policy.json` (v6) and `improvement_log.jsonl` were kept untouched.
- `creator_agent.py` now skips articles under 800 characters, skips `iplayer`/`sounds`/`videos`/`programmes` URLs, uses each article's own `date`, and rejects date mismatches.
- `player_agent.py` now retries failed turns and stops instead of recording errors as empty guesses (`SYSTEM_PROMPT`, model, and temperature unchanged).
- **Token-limit difference**: **Rounds 1–5 ran with `MAX_COMPLETION_TOKENS = 512`**, while **the 3 final puzzles ran with `1024`** because truncated empty-JSON replies were recorded as misses. Logs show **0** truncation/429-recorded errors in Rounds 1, 2, 3, and 5; **Round 4** logged **1 empty-JSON error (`2A`) and 11 Groq `429` TPD errors** recorded as empty guesses. Replaying `final-1.json` at `1024` reused cached turns from its prior `512` run.
- Added `requirements.txt` and updated `README.md` so test commands write to untracked paths under `runs/`.
- Archived prior finals to `archive/final-{1,2,3}-old.json`, then regenerated `final-3.json` (`2026-12-31`) and `final-2.json` (`2026-12-29`) using frozen `policy.json` (v6).

## What the Creator Learned (Original 5 Rounds, `improvement_log.jsonl`)
| Round | Date | Topics (of 8) | `sports_fan` | `entertainment_fan` | `current_affairs_fan` | Policy |
|---|---|---|---|---|---|---|
| 1 | `2026-11-28` | ent 2, ca 5, other 1 | 6/8 | 3/8 | 8/8 | v1 → v2 |
| 2 | `2026-12-09` | ca 8 | 0/8 (gave up) | 3/8 | 8/8 | v2 → v3 |
| 3 | `2026-12-23` | ent 5, ca 1, sp 2 | 7/8 | 7/8 | 4/8 | v3 → v4 |
| 4 | `2026-12-26` | ca 7, ent 1 | 2/8 (gave up) | 0/8 (gave up) | 0/8 (gave up)* | v4 → v5 |
| 5 | `2026-12-27` | ca 5, ent 3 | **5/8** | **6/8** | 7/8 | v5 → v6 |

*\*Round 4 suffered 1 empty-JSON error and 11 Groq `429` TPD errors recorded as empty guesses.*

The reflector mainly shifted topic weights, clue directness, and intersection preferences based on which personas overshot or undershot `5–6/8`.

## Final Results (Frozen `policy.json` v6, `MAX_COMPLETION_TOKENS = 1024`)
All three active finals pass `check_puzzle.py` with non-empty attempts for every persona:

| File | Date | `sports_fan` | `entertainment_fan` | `current_affairs_fan` | Target (5–6/8) |
|---|---|---|---|---|---|
| `final-1.json` | `2026-12-28` | **5/8** | **6/8** | **5/8** | 3/3 on target |
| `final-2.json` | `2026-12-29` | 2/8 (gave up) | 4/8 (gave up) | 3/8 | 0/3 on target |
| `final-3.json` | `2026-12-31` | **5/8** | **6/8** | 8/8 | 2/3 on target |

*(Archived prior runs: `final-2-old.json` scored `4/5/7`; `final-3-old.json` scored `7/7/6`.)*

## Clue Fact-Check & Did It Improve?
- **Fact-check (24 clues checked against source text)**: `final-1.json` — 8/8 supported (`2D`'s clue mentions `thavil`, the answer to `1A`). `final-2.json` — 7/8 clean; `5A` (`CALLISTER`) attributes hopefulness to the minister, whereas the article quotes charity manager Karl Brew saying it. `final-3.json` — 6/8 precise; `5D` (`CARS`) and `6D` (`TRUMP`) over-generalize to "four-wheeled items" / "foreign autos" rather than specifically Chinese cars.
- **Improvement is NOT proven.** Only 5 of 9 active final persona-puzzle plays hit `5–6/8` (`final-1`: 3/3, `final-2`: 0/3, `final-3`: 2/3). Results swung sharply by day's article mix and obscurity (`2/4/3` on `2026-12-29` vs. `5/6/8` on `2026-12-31`), and `policy.json` only nudges prompts without enforcing missing topics.

## Where the Player Is Unlike a Real Person
- **LLM priors leak across topics**: Even told to use only what it read, the player solves outside-topic clues like `INFLATION`, `CREDIT`, `CARS`, `TRUMP`, and `COPPER` from general knowledge and clue phrasing.
- **No backtracking or feedback**: Each word is attempted once in order; crossing letters come blindly from prior guesses without erasing conflicts.
- **No fun/fairness signal**: Scores measure solvability only, not clue wit or ambiguity.
- **Reasoning/token artifacts**: Truncated completions at `512` tokens previously created empty misses that do not reflect human inability.
