"""Profilo ESG dei titoli.

Fonti gratuite realmente utilizzabili (verificate il 12/12/2026):
- justETF (pagina pubblica dell'ETF): classificazione «Sostenibile» = SFDR articolo 8 o 9. Per gli ETF e
  nient'altro: è un'etichetta di prodotto, NON un punteggio ESG.
- Rating veri (MSCI ESG, Sustainalytics, Morningstar) non hanno API gratuite e Yahoo non li restituisce per
  questi titoli. Si inseriscono a mano in `esg.yaml` (chiave = ISIN) leggendoli dai siti ufficiali; l'app
  mostra i link di ricerca.

Cache in cache/esg/<ISIN>.json, rinnovata dopo `max_age_days`.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

import requests
import yaml

from . import etfinfo
from .config import DATA

ESG_FILE = DATA / "esg.yaml"
UA = "Mozilla/5.0 (StockCorr, uso personale)"


@dataclass
class Esg:
    isin: str
    sfdr: bool | None = None          # True = «Sostenibile» (art. 8/9) su justETF; None = non disponibile
    sfdr_source: str | None = None
    manual: dict | None = None        # rating inseriti a mano: msci, sustainalytics, morningstar, nota, data


def parse_justetf(html: str) -> bool | None:
    """Legge la riga «Sostenibilità: Si/No» della pagina di profilo. None se la riga non c'è."""
    text = re.sub(r"<[^>]+>", " ", html)
    m = re.search(r"Sostenibilit\S*\s+(Si|No)\b", text) or re.search(r"Sustainability\s+(Yes|No)\b", text)
    if not m:
        return None
    return m.group(1) in ("Si", "Yes")


def justetf_url(isin: str) -> str:
    return f"https://www.justetf.com/it/etf-profile.html?isin={isin}"


def links(isin: str, name: str) -> dict[str, str]:
    q = requests.utils.quote(name)
    return {
        "justETF": justetf_url(isin),
        "MSCI ESG Ratings": "https://www.msci.com/our-solutions/esg-investing/esg-ratings-climate-search-tool",
        "Morningstar": f"https://www.morningstar.it/it/search?q={isin}",
        "Sustainalytics (cerca)": f"https://www.sustainalytics.com/esg-ratings?q={q}",
    }


def load_manual(path: Path = ESG_FILE) -> dict[str, dict]:
    if not path.exists():
        return {}
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return {str(k).upper(): v for k, v in data.items() if isinstance(v, dict)}


def fetch_sfdr(isin: str, refresh: bool = False, max_age_days: int = 30, session=None) -> tuple[bool | None, str]:
    """(sfdr, url), tramite la scheda ETF in cache (corrtool.etfinfo)."""
    d = etfinfo.get(isin, refresh=refresh, max_age_days=max_age_days, session=session)
    return d.get("sfdr"), justetf_url(isin)


def get_esg(isin: str, fetch: bool = True, refresh: bool = False) -> Esg:
    manual = load_manual().get(isin.upper())
    if fetch:
        sfdr, src = fetch_sfdr(isin, refresh)
    else:   # solo cache, nessuna rete
        sfdr, src = etfinfo.get(isin, fetch=False).get("sfdr"), justetf_url(isin)
    return Esg(isin=isin, sfdr=sfdr, sfdr_source=src, manual=manual)
