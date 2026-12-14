"""Ultimi titoli valutati in «Valuta un titolo» (history.json nella cartella del progetto)."""
from __future__ import annotations

import json
import time
from pathlib import Path

from .config import DATA

HISTORY_FILE = DATA / "history.json"
MAX_ITEMS = 20


def load(path: Path = HISTORY_FILE) -> list[dict]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return [d for d in data if isinstance(d, dict) and d.get("query")][:MAX_ITEMS]
    except Exception:
        return []


def record(query: str, ticker: str, name: str, path: Path = HISTORY_FILE, now: float | None = None) -> list[dict]:
    """Mette in cima il titolo (senza duplicati, per ticker) e tiene solo gli ultimi MAX_ITEMS."""
    old = load(path)
    items = [d for d in old if d.get("ticker") != ticker]
    items.insert(0, {"query": query, "ticker": ticker, "name": name, "t": now if now is not None else time.time()})
    items = items[:MAX_ITEMS]
    key = lambda L: [(d["query"], d["ticker"], d.get("name")) for d in L]
    if key(items) != key(old):
        path.write_text(json.dumps(items, ensure_ascii=False, indent=1), encoding="utf-8")
    return items


def remove(ticker: str, path: Path = HISTORY_FILE) -> list[dict]:
    """Toglie un titolo dalla cronologia (per ticker)."""
    items = [d for d in load(path) if d.get("ticker") != ticker]
    path.write_text(json.dumps(items, ensure_ascii=False, indent=1), encoding="utf-8")
    return items


def clear(path: Path = HISTORY_FILE) -> None:
    path.write_text("[]", encoding="utf-8")
