# Crossword Engine That Learns

A daily news crossword engine built in Python 3.11 using plain JSON/JSONL files, `feedparser`, `trafilatura`, `python-dotenv`, and Groq (`openai/gpt-oss-120b`).

## Requirements
- Python 3.11
- Dependencies in `requirements.txt`
- A Groq API key stored in `.env` (never commit `.env`)

## Setup
```powershell
python -m pip install -r requirements.txt
Copy-Item .env.example .env
# Edit .env and set GROQ_API_KEY=your_key_here
```

## Project Files
- `collect_news.py` — collects publishers' own RSS feeds (sports, entertainment, politics, business, tech), extracts full text with `trafilatura`, and saves one file per IST date in `data/news/<YYYY-MM-DD>.json` without overwriting existing dates.
- `grid_maker.py` — backtracking 9×9 crossword solver placing exactly 8 connected words (`A–Z` only, 3–9 letters, `#` for empty cells, no accidental adjacent words, standard 1-indexed numbering matching `sample_puzzle.json`).
- `llm_client.py` — shared Groq `openai/gpt-oss-120b` client with SHA-256 disk caching (`cache/llm/`), `429` rate-limit retries, JSON parse retries, and `select_full_articles` (keeps fewer full articles rather than truncating them).
- `policy_v1.json` — recovered initial v1 policy used to seed fresh `improve.py` runs.
- `policy.json` — committed v6 policy produced by the original 5-round run (kept untouched).
- `improvement_log.jsonl` — committed log from the original 5-round run (kept untouched).
- `creator_agent.py` — takes one day's news JSON + policy JSON, skips articles under 800 chars, media URLs (`iplayer`, `sounds`, `videos`, `programmes`), and article date mismatches (`art["date"] != news_date`), validates whole-word grounding and no answer substring in the clue, and builds a 9×9 puzzle via `grid_maker.py`.
- `player_agent.py` — fixed player agent (`SYSTEM_PROMPT`, `openai/gpt-oss-120b`, `TEMPERATURE=0.0`, `MAX_COMPLETION_TOKENS=1024`, no memory between puzzles; rounds 1–5 originally ran with `512`) running `sports_fan` (miss limit 3), `entertainment_fan` (limit 4), and `current_affairs_fan` (limit 6). Retries failed turns and stops instead of recording an error as a guess.
- `improve.py` — runs 5 training rounds in a new `runs/<timestamp>/` directory starting from `policy_v1.json` (with its own `policy.json`, `improvement_log.jsonl`, and `puzzles/`). Stops before updating policy if `check_puzzle.py` fails. Supports `--resume runs/<timestamp>`.
- `check_puzzle.py` & `sample_puzzle.json` — provided validator and schema reference (unchanged).
- `archive/` — holds the earlier `final-1.json`, `final-2.json`, and `final-3.json` runs.

## Run Steps
```powershell
# 1. Collect news (one JSON file per IST date)
python collect_news.py

# 2. Test grid maker with sample words (writes to an untracked temp file)
python grid_maker.py runs/test-grid.json
python check_puzzle.py runs/test-grid.json

# 3. Smoke-test creator + player on a dev date (writes to an untracked file)
python creator_agent.py 2023-09-13 --puzzle-id test-2023-09-13 --output runs/test-2023-09-13.json
python player_agent.py runs/test-2023-09-13.json
python check_puzzle.py runs/test-2023-09-13.json

# 4. Run 5 fresh self-improvement rounds from policy_v1.json
python improve.py
# Or resume an interrupted run:
python improve.py --resume runs/<timestamp>

# 5. Run frozen creator (policy.json v6) + fixed player on the 3 final days
python creator_agent.py 2026-12-28 --puzzle-id final-1 --output final-1.json
python player_agent.py final-1.json
python creator_agent.py 2026-12-29 --puzzle-id final-2 --output final-2.json
python player_agent.py final-2.json
python creator_agent.py 2026-12-31 --puzzle-id final-3 --output final-3.json
python player_agent.py final-3.json
python check_puzzle.py final-1.json final-2.json final-3.json
```

## Notes
- Original committed `policy.json` (v6), `improvement_log.jsonl`, and `final-1.json` are kept untouched.
- improvement_log.jsonl was produced before the article filter was added, so a fresh run will not reproduce it exactly.
- The final dates (28, 29, 31 December) were not among the five training dates. final-2 and final-3 were regenerated after a code review.
- `.env` and `cache/` are listed in `.gitignore`.
