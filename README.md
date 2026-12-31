# Crossword Engine That Learns

A daily news crossword engine built in Python 3.11 using plain JSON/JSONL files, `feedparser`, `trafilatura`, `python-dotenv`, and Groq (`openai/gpt-oss-120b`).

## Requirements
- Python 3.11
- Dependencies: `feedparser`, `trafilatura`, `python-dotenv`
- A Groq API key stored in `.env` (never commit `.env`)

## Setup
```powershell
python -m pip install feedparser trafilatura python-dotenv
Copy-Item .env.example .env
# Edit .env and set GROQ_API_KEY=your_key_here
```

## Project Files
- `collect_news.py` — collects publishers' own RSS feeds (sports, entertainment, politics, business, tech), extracts full text with `trafilatura`, and saves one file per IST date in `data/news/<YYYY-MM-DD>.json` without overwriting existing dates.
- `grid_maker.py` — backtracking 9×9 crossword solver placing exactly 8 connected words (`A–Z` only, 3–9 letters, `#` for empty cells, no accidental adjacent words, standard 1-indexed numbering matching `sample_puzzle.json`).
- `llm_client.py` — shared Groq `openai/gpt-oss-120b` client with SHA-256 disk caching (`cache/llm/`), `429` rate-limit retries, JSON parse retries, and `select_full_articles` (keeps fewer full articles rather than truncating them).
- `policy.json` — creator policy controlling word choice, clue style/difficulty, and layout preferences (evolved from `v1` to `v6` during the 5-round loop).
- `creator_agent.py` — takes one day's news JSON + `policy.json`, generates candidate entries via Groq, validates whole-word grounding in the cited article and no answer substring in the clue, and builds a 9×9 puzzle via `grid_maker.py`.
- `player_agent.py` — fixed player agent (`SYSTEM_PROMPT`, `openai/gpt-oss-120b`, `TEMPERATURE=0.0`, `MAX_COMPLETION_TOKENS=512`, no memory between puzzles) running `sports_fan` (miss limit 3), `entertainment_fan` (limit 4), and `current_affairs_fan` (limit 6).
- `improve.py` — runs 5 training rounds on distinct non-final dates, updates `policy.json` automatically after each round, writes `improvement_log.jsonl`, and supports resume via logs + disk cache.
- `check_puzzle.py` & `sample_puzzle.json` — provided validator and schema reference (unchanged).

## Run Steps
```powershell
# 1. Collect news (one JSON file per IST date)
python collect_news.py

# 2. Test grid maker with sample words
python grid_maker.py sample_generated_puzzle.json
python check_puzzle.py sample_generated_puzzle.json

# 3. Create one puzzle from a single news date
python creator_agent.py 2023-09-13
python check_puzzle.py puzzles/puzzle-2023-09-13.json

# 4. Run all three personas on a puzzle
python player_agent.py puzzles/puzzle-2023-09-13.json
python check_puzzle.py puzzles/puzzle-2023-09-13.json

# 5. Run the 5-round self-improvement loop (resumable)
python improve.py

# 6. Run frozen creator + fixed player on the 3 unseen final days
python creator_agent.py 2026-12-28 --puzzle-id final-1 --output final-1.json
python player_agent.py final-1.json
python creator_agent.py 2026-12-29 --puzzle-id final-2 --output final-2.json
python player_agent.py final-2.json
python creator_agent.py 2026-12-30 --puzzle-id final-3 --output final-3.json
python player_agent.py final-3.json
python check_puzzle.py final-1.json final-2.json final-3.json
```

## Notes
- Training dates (`2026-11-28`, `2026-12-09`, `2026-12-23`, `2026-12-26`, `2026-12-27`) and development date (`2023-09-13`) do not overlap with the 3 final unseen dates (`2026-12-28`, `2026-12-29`, `2026-12-30`).
- `.env` is listed in `.gitignore` and excluded from code/data files.
