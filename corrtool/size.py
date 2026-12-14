"""Dimensioni di un titolo.

- Azione: capitalizzazione di mercato (Yahoo) e classe (mega/large/mid/small/micro cap).
- ETF: patrimonio del fondo (justETF, in etfinfo) e classe di dimensione; un fondo molto piccolo ha più
  rischio di chiusura e spread più larghi.
- Volume medio giornaliero (Yahoo): indica quanto è facile negoziare.
Cache in cache/size/<ticker>.json (7 giorni). Le soglie sono convenzioni di mercato, non regole.
"""
from __future__ import annotations

import json
import time

from .config import CACHE_DIR

# (limite superiore in miliardi di EUR, nome)
CAP_CLASSES = [(0.3, "micro cap"), (2, "small cap"), (10, "mid cap"), (200, "large cap"), (float("inf"), "mega cap")]
# (limite superiore in milioni di EUR, nome, nota)
FUND_CLASSES = [(100, "piccolo", "sotto 100 mln: rischio di chiusura più alto e spread spesso più larghi"),
                (500, "medio", "tra 100 e 500 mln: dimensione adeguata"),
                (float("inf"), "grande", "oltre 500 mln: molto liquido e stabile")]


def cap_class(market_cap_eur: float | None) -> str | None:
    if not market_cap_eur:
        return None
    b = market_cap_eur / 1e9
    return next(n for lim, n in CAP_CLASSES if b < lim)


def fund_class(mln: float | None) -> tuple[str, str] | None:
    if not mln:
        return None
    return next((n, note) for lim, n, note in FUND_CLASSES if mln < lim)


def fmt_money(v: float | None) -> str:
    """12.345.000.000 → «12,3 mld»; 630e6 → «630 mln»."""
    if not v:
        return "–"
    if v >= 1e9:
        return f"{v / 1e9:.1f} mld".replace(".", ",")
    return f"{v / 1e6:.0f} mln"


def get(ticker: str, refresh: bool = False, max_age_days: int = 7, fetch: bool = True) -> dict:
    p = CACHE_DIR / "size" / f"{ticker.replace('/', '_')}.json"
    cached = None
    if p.exists():
        try:
            cached = json.loads(p.read_text())
        except Exception:
            cached = None
    if cached and (not fetch or (not refresh and time.time() - cached.get("t", 0) < max_age_days * 86400)):
        return cached
    if not fetch:
        return {}
    try:
        import yfinance as yf
        i = yf.Ticker(ticker).info
        d = {"type": i.get("quoteType"), "market_cap": i.get("marketCap"), "currency": i.get("currency"),
             "avg_volume": i.get("averageVolume"), "total_assets": i.get("totalAssets"), "t": time.time()}
    except Exception:
        return cached or {}
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(d))
    return d
