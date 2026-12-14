"""Scheda di un ETF dalla pagina pubblica di justETF (uso personale, con cache).

Estrae: etichetta SFDR (art. 8/9), TER, numero di titoli, prime 10 partecipazioni, prime voci per paese e
per settore (justETF ne mostra 5 senza JavaScript) e data di riferimento. Cache in cache/esg/<ISIN>.json.
Non c'è un'API ufficiale: se la pagina cambia, il parser restituisce campi vuoti invece di errori.
"""
from __future__ import annotations

import html as _html
import json
import re
import time
from pathlib import Path

import requests

from .config import CACHE_DIR

UA = "Mozilla/5.0 (StockCorr, uso personale)"


def url(isin: str) -> str:
    return f"https://www.justetf.com/it/etf-profile.html?isin={isin}"


def _txt(s: str) -> str:
    return _html.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", s)).strip())


def _num(s: str) -> float | None:
    m = re.search(r"(\d+(?:[.]\d{3})*(?:,\d+)?)\s*%", s)
    return float(m.group(1).replace(".", "").replace(",", ".")) if m else None


def _rows(html: str, key: str) -> list[dict]:
    i = html.find(f"etf-holdings_{key}_container")
    if i < 0:
        return []
    seg = html[i:i + 12000]
    pat = rf'data-testid="etf-holdings_{key}_row"(.*?)(?=data-testid="etf-holdings_{key}_row"|load-more|</table>)'
    out = []
    for r in re.findall(pat, seg, re.S):
        t = _txt(r).lstrip("> ").strip()
        w = _num(t)
        if w is not None:
            out.append({"nome": re.sub(r"\s*[\d.,]+\s*%.*$", "", t).strip(), "peso": w})
    return out


def parse(html: str) -> dict:
    text = _txt(html)
    sfdr = None
    m = re.search(r"Sostenibilit\S*\s+(Si|No)\b", text) or re.search(r"Sustainability\s+(Yes|No)\b", text)
    if m:
        sfdr = m.group(1) in ("Si", "Yes")
    ter = re.search(r"\bTER\s+(\d+(?:,\d+)?)\s*%\s*p\.a", text)
    n = re.search(r"su\s+(\d+(?:\.\d{3})*)\s+([\d,]+)\s*%", text[text.find("Prime 10 partecipazioni"):][:400]) \
        if "Prime 10 partecipazioni" in text else None
    ref = re.search(r"Al (\d{2}/\d{2}/\d{4})", text[text.find("Prime 10 partecipazioni"):][:6000]) \
        if "Prime 10 partecipazioni" in text else None
    fs = re.search(r"Dimensione del fondo\s+EUR\s+([\d.,]+)\s*(mln|mld)", text)
    size_mln = None
    if fs:
        v = float(fs.group(1).replace(".", "").replace(",", "."))
        size_mln = v * 1000 if fs.group(2) == "mld" else v
    lc = re.search(r"Data di lancio\s+(\d{1,2} \w+ \d{4})", text)
    rc = re.search(r'risk-class-indicator__active"[^>]*>\s*<span>(\d)</span>', html)
    return {
        "srri": int(rc.group(1)) if rc else None,      # indicatore di rischio del KID (1-7)
        "patrimonio_mln": size_mln,
        "lancio": lc.group(1) if lc else None,
        "sfdr": sfdr,
        "ter": float(ter.group(1).replace(",", ".")) if ter else None,
        "n_titoli": int(n.group(1).replace(".", "")) if n else None,
        "peso_top10": float(n.group(2).replace(",", ".")) if n else None,
        "data": ref.group(1) if ref else None,
        "top": _rows(html, "top-holdings"),
        "paesi": _rows(html, "countries"),
        "settori": _rows(html, "sectors"),
    }


def _cache(isin: str) -> Path:
    return CACHE_DIR / "esg" / f"{isin.upper()}.json"


_FAILED: dict[str, float] = {}   # ISIN -> istante dell'ultimo errore di rete: non si riprova per 10 minuti


def get(isin: str, refresh: bool = False, max_age_days: int = 30, fetch: bool = True, session=None) -> dict:
    """Scheda dell'ETF ({} se non disponibile). Con fetch=False legge solo la cache."""
    p = _cache(isin)
    cached = None
    if p.exists():
        try:
            cached = json.loads(p.read_text())
        except Exception:
            cached = None
    fresh = cached and time.time() - cached.get("t", 0) < max_age_days * 86400 and "patrimonio_mln" in cached and "srri" in cached
    if not fetch or (fresh and not refresh):
        return cached or {}
    if time.time() - _FAILED.get(isin.upper(), 0) < 600 and not refresh:
        return cached or {}
    try:
        r = (session or requests).get(url(isin), headers={"User-Agent": UA}, timeout=20)
        if r.status_code == 404:   # non è un ETF di justETF (azione, BTP...): lo si ricorda, niente richieste a ogni clic
            data = {"patrimonio_mln": None, "srri": None, "sfdr": None, "top": [], "paesi": [], "settori": [], "t": time.time()}
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(json.dumps(data))
            return data
        if r.status_code != 200:
            raise RuntimeError(r.status_code)
        data = parse(r.text)
    except Exception:
        _FAILED[isin.upper()] = time.time()
        return cached or {}
    data["t"] = time.time()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data))
    return data
