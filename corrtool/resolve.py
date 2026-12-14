"""Da ISIN a ticker Yahoo.

La ricerca di Yahoo per ISIN è poco affidabile: a volte non trova nulla, a volte restituisce solo una
pseudo-quotazione di Stoccarda (es. IE00BJ5JNZ06.SG) senza storico. Strategia:
1. ISIN già noto (config.yaml -> known_isins, oppure isin_map.yaml) -> quel ticker;
2. ricerca per ISIN; se i risultati sono solo pseudo-quotazioni, nuova ricerca per nome;
3. si ordinano le quotazioni preferendo borse europee in EUR, poi si sceglie quella con lo storico più lungo.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

import requests

SEARCH_URL = "https://query2.finance.yahoo.com/v1/finance/search"
HEADERS = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0) correlazioni-portafoglio"}
ISIN_RE = re.compile(r"^[A-Z]{2}[A-Z0-9]{9}[0-9]$")

# preferenza per borsa (codici "exchange" di Yahoo): Milano, Xetra, Parigi, Amsterdam, Francoforte, SIX, Londra
EXCHANGE_RANK = {"MIL": 0, "GER": 1, "PAR": 2, "AMS": 3, "FRA": 4, "EBS": 5, "LSE": 6}
NAME_NOISE = {"UCITS", "ETF", "ETC", "ACC", "DIST", "INC", "EUR", "USD", "PLC", "SICAV", "-", "S"}


def _clean_name(name: str) -> str:
    name = re.sub(r"\(.*?\)", " ", name)
    words = [w for w in re.split(r"\s+", name) if w and w.upper().strip(".") not in NAME_NOISE]
    return " ".join(words[:6])


@dataclass
class Candidate:
    symbol: str
    name: str
    exchange: str
    quote_type: str

    @property
    def rank(self) -> tuple:
        return (EXCHANGE_RANK.get(self.exchange, 9), 0 if self.quote_type in ("ETF", "EQUITY") else 1)


def is_isin(text: str) -> bool:
    return bool(ISIN_RE.match(text.strip().upper()))


def _search(q: str, n: int = 20) -> list[dict]:
    r = requests.get(SEARCH_URL, params={"q": q, "quotesCount": n, "newsCount": 0}, headers=HEADERS, timeout=15)
    r.raise_for_status()
    return r.json().get("quotes", []) or []


def _to_candidates(quotes: list[dict], isin: str | None = None) -> list[Candidate]:
    out = []
    for q in quotes:
        sym = q.get("symbol", "")
        if not sym or (isin and sym.upper().startswith(isin.upper())):
            continue  # pseudo-quotazione "ISIN.SG": di solito senza storico
        out.append(Candidate(sym, q.get("longname") or q.get("shortname") or sym,
                             q.get("exchange", ""), q.get("quoteType", "")))
    return out


def search_candidates(isin: str, search=None) -> list[Candidate]:
    """Quotazioni possibili per un ISIN, dalla più promettente."""
    search = search or _search
    isin = isin.strip().upper()
    quotes = search(isin)
    cands = _to_candidates(quotes, isin)
    if not cands and quotes:
        # solo pseudo-quotazioni: cerco per nome
        name = _clean_name(quotes[0].get("longname") or quotes[0].get("shortname") or "")
        if name:
            cands = _to_candidates(search(name), isin)
    seen, uniq = set(), []
    for c in sorted(cands, key=lambda c: c.rank):
        if c.symbol not in seen:
            seen.add(c.symbol)
            uniq.append(c)
    return uniq


def pick_best(cands: list[Candidate], fetch, top: int = 5) -> str | None:
    """Tra i primi `top` candidati sceglie la quotazione in EUR con lo storico più lungo.

    `fetch(symbol)` deve restituire (serie_prezzi, valuta) oppure sollevare un'eccezione.
    """
    best, best_key = None, None
    for c in cands[:top]:
        try:
            s, cur = fetch(c.symbol)
        except Exception:
            continue
        if s is None or len(s) == 0:
            continue
        key = (cur == "EUR", len(s), -c.rank[0])
        if best_key is None or key > best_key:
            best, best_key = c.symbol, key
    return best


def resolve(text: str, known: dict[str, str], search=None) -> tuple[str | None, list[Candidate]]:
    """Restituisce (ticker scelto o None, elenco candidati).

    `text` può essere un ISIN oppure direttamente un ticker Yahoo (es. CBUF.DE).
    """
    t = text.strip()
    if not is_isin(t.upper()):
        return t, []  # è già un ticker
    isin = t.upper()
    if isin in known:
        return known[isin], []
    cands = search_candidates(isin, search)
    return (cands[0].symbol if cands else None), cands
