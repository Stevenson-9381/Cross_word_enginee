"""Shared Groq client with disk caching and 429 rate-limit retries."""

from __future__ import annotations

import hashlib
import json
import os
import re
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

load_dotenv()

GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"
GROQ_MODEL = "openai/gpt-oss-120b"
CACHE_DIR = Path("cache/llm")


def extract_json_object(text: str) -> dict[str, Any]:
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start != -1 and end != -1 and end > start:
            return json.loads(cleaned[start : end + 1])
        raise


def _cache_path(
    model: str,
    temperature: float,
    system: str,
    user: str,
) -> Path:
    digest = hashlib.sha256(
        json.dumps(
            {"model": model, "temperature": temperature, "system": system, "user": user},
            sort_keys=True,
        ).encode("utf-8")
    ).hexdigest()
    return CACHE_DIR / f"{digest}.json"


def select_full_articles(articles: list[dict[str, Any]], max_chars: int = 20000) -> list[dict[str, Any]]:
    """Keep fewer FULL articles (never cut short) prioritizing category diversity."""
    if sum(len(a.get("text", "")) for a in articles) <= max_chars:
        return articles

    by_cat: dict[str, list[dict[str, Any]]] = {}
    for art in articles:
        cat = str(art.get("category", "other")).strip().lower()
        by_cat.setdefault(cat, []).append(art)

    # Sort each category shortest-first so we can fit one full article per category cleanly.
    for cat in by_cat:
        by_cat[cat].sort(key=lambda a: len(a.get("text", "")))

    selected: list[dict[str, Any]] = []
    used_urls: set[str] = set()
    total = 0

    # Round-robin across categories.
    cats = sorted(by_cat.keys())
    depth = 0
    added = True
    while added:
        added = False
        for cat in cats:
            if depth < len(by_cat[cat]):
                art = by_cat[cat][depth]
                url = art.get("url", "")
                length = len(art.get("text", ""))
                if url not in used_urls and (total + length <= max_chars or not selected):
                    selected.append(art)
                    used_urls.add(url)
                    total += length
                    added = True
        depth += 1

    return selected


def call_groq_cached(
    system: str,
    user: str,
    temperature: float = 0.4,
    max_completion_tokens: int = 2048,
    reasoning_effort: str = "low",
    use_cache: bool = True,
) -> dict[str, Any]:
    """Call Groq openai/gpt-oss-120b with persistent SHA-256 disk cache and 429 retry."""
    cpath = _cache_path(GROQ_MODEL, temperature, system, user)
    if use_cache and cpath.exists():
        cached = json.loads(cpath.read_text(encoding="utf-8"))
        return cached["response"]

    api_key = os.environ.get("GROQ_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError(
            "GROQ_API_KEY environment variable is not set. Set it in .env or environment."
        )

    payload = {
        "model": GROQ_MODEL,
        "temperature": temperature,
        "max_completion_tokens": max_completion_tokens,
        "reasoning_effort": reasoning_effort,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
    }
    data_bytes = json.dumps(payload).encode("utf-8")

    for attempt in range(5):
        req = urllib.request.Request(
            GROQ_URL,
            data=data_bytes,
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
                "User-Agent": "crossword-engine/1.0",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=90) as resp:
                body = json.loads(resp.read().decode("utf-8"))
            content = body["choices"][0]["message"]["content"]
            try:
                parsed = extract_json_object(content)
            except (json.JSONDecodeError, ValueError) as exc:
                if attempt < 2:
                    print(f"    [json retry] invalid JSON from model ({exc}), retrying...", flush=True)
                    time.sleep(2.0)
                    continue
                raise
            if use_cache:
                CACHE_DIR.mkdir(parents=True, exist_ok=True)
                cpath.write_text(
                    json.dumps({"model": GROQ_MODEL, "response": parsed}, ensure_ascii=False),
                    encoding="utf-8",
                )
            return parsed
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")
            if exc.code == 429 and attempt < 4:
                m = re.search(r"try again in ([0-9.]+)s", detail)
                wait_s = min(float(m.group(1)) + 2.0, 65.0) if m else 25.0
                print(f"    [rate limit] waiting {wait_s:.1f}s...", flush=True)
                time.sleep(wait_s)
                continue
            raise RuntimeError(f"Groq API error {exc.code}: {detail}") from exc
    raise RuntimeError("Groq API call failed after retries.")
