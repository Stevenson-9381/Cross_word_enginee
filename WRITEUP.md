# Crossword Engine That Learns — Write-Up

## Key Choices and Rejections
- **News**: Publishers' own RSS feeds (BBC, The Hindu, Ars Technica) with full `trafilatura` text, one JSON file per IST date, never overwriting existing dates. Google News and article truncation were rejected; `select_full_articles` keeps fewer full articles to fit Groq's 8,000 TPM limit (`openai/gpt-oss-120b`).
- **Grid**: Backtracking 9×9 solver placing 8 connected `A–Z` words (3–9 letters) with empty borders and perpendicular buffers so no accidental words form. Single-seed row-4 placement failed on 24 sample words and was rejected.
- **Creator & Player**: Strict whole-word grounding, no answer substring in clues, and matching article dates. Strict `response_format: json_object` on `gpt-oss-120b` failed and was replaced by fenced-JSON extraction with retries. The player uses a fixed prompt, model (`openai/gpt-oss-120b`), temperature (`0.0`), and no memory across puzzles, with SHA-256 disk caching.

## What the Creator Learned
Rounds 1–5 ran with `MAX_COMPLETION_TOKENS = 512`; **Round 4** logged 1 empty-JSON error (`2A`) and 11 Groq `429` TPD errors recorded as empty guesses. Rounds 1–3 and 5 had no such errors.

| Round | Date | `sports_fan` | `entertainment_fan` | `current_affairs_fan` | Policy |
|---|---|---:|---:|---:|---|
| 1 | 2026-11-28 | 6/8 | 3/8 | 8/8 | v1 → v2 |
| 2 | 2026-12-09 | 0/8 (gave up) | 3/8 | 8/8 | v2 → v3 |
| 3 | 2026-12-23 | 7/8 | 7/8 | 4/8 | v3 → v4 |
| 4 | 2026-12-26 | 2/8 (gave up) | 0/8 (gave up) | 0/8 (gave up)* | v4 → v5 |
| 5 | 2026-12-27 | **5/8** | **6/8** | 7/8 | v5 → v6 |

The reflector mostly shifted topic weights, clue directness, and intersection preferences toward the 5–6/8 target.

## Final Unseen Results (Frozen `policy.json` v6)
After review, `final-2.json` (`2026-12-29`) and `final-3.json` (`2026-12-31`) were regenerated with filtered articles (old versions archived). All three finals ran with `MAX_COMPLETION_TOKENS = 1024` (previous `512` runs truncated replies into empty misses; `final-1` replayed cached turns). All three pass `check_puzzle.py`.

| File | Date | `sports_fan` | `entertainment_fan` | `current_affairs_fan` | Target |
|---|---|---:|---:|---:|---|
| `final-1.json` | 2026-12-28 | **5/8** | **6/8** | **5/8** | 3/3 |
| `final-2.json` | 2026-12-29 | 2/8 (gave up) | 4/8 (gave up) | 3/8 | **0/3** |
| `final-3.json` | 2026-12-31 | **5/8** | **6/8** | 8/8 | 2/3 |

**Known clue faults**: `final-1` `HANDSONIC` clue reveals `thavil` (`1A`); `final-2` `CALLISTER` clue misattributes Karl Brew's quote to the minister; `final-3` `CARS` and `TRUMP` clues drop that the ban targets **Chinese** cars.

## Did It Improve?
**Improvement is not proven.** Only **5/9** active final plays hit 5–6/8, and `final-2` scored **0/3**. Scores swung widely by the day's article mix because `policy.json` only nudges prompts rather than enforcing missing topics.

## Where the Player Differs from a Person
- **Knowledge leaks**: LLM priors solve outside-topic words (`INFLATION`, `CREDIT`, `CARS`, `TRUMP`, `COPPER`) from phrasing alone.
- **No backtracking or taste**: One guess per word in order with blind crossing letters, and no measure of clue wit or fairness.
- **Token artifacts**: Truncated `512`-token replies previously produced artificial misses.
