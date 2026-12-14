"""Candidati esterni a Portfolio Performance per «Interventi»: ETF verificati a mano che non sono (ancora) in PP.

Regole di ammissione (tutte obbligatorie, controllate a ogni caricamento sulla pagina justETF e su Yahoo):
- SFDR art. 8/9 («Sostenibile» su justETF): senza, il candidato è scartato. Il criterio ESG non si allenta.
- quotazione in EUR su Yahoo (o USD, convertita in EUR con EURUSD=X) con almeno `MIN_WEEKS` settimane di storia (più severo delle 52 dei titoli in PP);
- quotazione su Borsa Italiana (ETFplus): ticker Yahoo «.MI» (disattivabile in Interventi);
- niente leva, inversi, ETN; niente azioni singole.
Gli ISIN/ticker sotto sono stati verificati il 14/12/2026 (justETF + Yahoo). Altri si aggiungono in `candidati.yaml`
(stessa struttura: isin, ticker, name, klass, tema), nella cartella dei dati; il codice li ricontrolla comunque.
"""
from __future__ import annotations

from dataclasses import dataclass

import pandas as pd
import yaml

from . import etfinfo
from .config import DATA
from .prices import to_eur, yahoo_prices

MIN_WEEKS = 104
SMALL_FUND_MLN = 50.0          # sotto questa soglia: avviso (rischio di chiusura, spread larghi)
FILE = DATA / "candidati.yaml"

BUILTIN = [
    {"isin": "IE00BKVL7778", "ticker": "MVEW.DE", "name": "iShares Edge MSCI World Min Vol ESG", "klass": "azioni", "tema": "Bassa volatilità"},
    {"isin": "IE0008YN0OY8", "ticker": "XWEB.DE", "name": "Xtrackers MSCI World Min Vol ESG (SRI)", "klass": "azioni", "tema": "Bassa volatilità"},
    {"isin": "IE0006FM6MI8", "ticker": "WELS.DE", "name": "Amundi S&P Global Health Care ESG", "klass": "azioni", "tema": "Salute"},
    {"isin": "IE000L4EH2K5", "ticker": "WDHE.MI", "name": "Invesco S&P World Health Care ESG", "klass": "azioni", "tema": "Salute"},
]


@dataclass
class Ext:
    isin: str
    ticker: str
    name: str
    klass: str
    tema: str
    prices: pd.Series
    srri: float | None
    ter: float | None
    size_mln: float | None
    note: str = ""


def definitions(path=FILE) -> list[dict]:
    out = {d["isin"]: d for d in BUILTIN}
    if path.exists():
        for d in yaml.safe_load(path.read_text()) or []:
            if isinstance(d, dict) and d.get("isin") and d.get("ticker"):
                out[d["isin"].upper()] = {"klass": "azioni", "tema": "", "name": d["isin"], **d}
    return list(out.values())


def load(defs: list[dict] | None = None, fetch: bool = True, weeks: int = MIN_WEEKS, etfplus: bool = True) -> tuple[list[Ext], list[str]]:
    """(candidati ammessi, motivi degli scarti). Con fetch=False usa solo le cache."""
    ok, why = [], []
    for d in defs if defs is not None else definitions():
        if etfplus and not str(d["ticker"]).upper().endswith(".MI"):
            why.append(f"{d['name']}: non quotato su Borsa Italiana (ETFplus): ticker {d['ticker']}, serve un ticker «.MI» (aggiungilo in candidati.yaml)")
            continue
        info = etfinfo.get(d["isin"], fetch=fetch)
        if info.get("sfdr") is not True:
            why.append(f"{d['name']}: non risulta SFDR art. 8/9 su justETF")
            continue
        try:
            px = to_eur(yahoo_prices(d["ticker"]), d.get("currency", "EUR"))   # quotazioni in USD: convertite in EUR con EURUSD
        except Exception as e:
            why.append(f"{d['name']}: prezzi non disponibili ({e})")
            continue
        if len(px.resample("W-FRI").last().dropna()) < weeks + 1:
            why.append(f"{d['name']}: storia troppo corta (< {weeks} settimane)")
            continue
        size = info.get("patrimonio_mln")
        note = f"fondo piccolo ({size:.0f} mln €)" if size is not None and size < SMALL_FUND_MLN else ""
        ok.append(Ext(d["isin"], d["ticker"], d["name"], d.get("klass", "azioni"), d.get("tema", ""), px,
                      info.get("srri"), info.get("ter"), size, note))
    return ok, why


def user_candidates(path=FILE) -> list[dict]:
    """Candidati aggiunti dall'utente (dal pulsante in «Valuta un titolo» o a mano in candidati.yaml)."""
    if not path.exists():
        return []
    return [d for d in (yaml.safe_load(path.read_text()) or []) if isinstance(d, dict) and d.get("isin") and d.get("ticker")]


def stamp(path=FILE) -> float:
    """Data di modifica di candidati.yaml: serve da chiave di cache per l'universo di «Interventi»."""
    return path.stat().st_mtime if path.exists() else 0.0


def add_candidate(d: dict, path=FILE) -> bool:
    """Aggiunge (o aggiorna) un candidato. False se era già presente e identico."""
    cur = {c["isin"].upper(): c for c in user_candidates(path)}
    d = {**d, "isin": d["isin"].upper()}
    if cur.get(d["isin"]) == d:
        return False
    cur[d["isin"]] = d
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("# Candidati per «Interventi» (aggiunti dall'app o a mano): isin, ticker Yahoo (EUR), name, klass, tema\n"
                    + yaml.safe_dump(list(cur.values()), allow_unicode=True, sort_keys=False), encoding="utf-8")
    return True


def remove_candidate(isin: str, path=FILE) -> None:
    cur = [c for c in user_candidates(path) if c["isin"].upper() != isin.upper()]
    path.write_text("# Candidati per «Interventi» (aggiunti dall'app o a mano): isin, ticker Yahoo (EUR), name, klass, tema\n"
                    + yaml.safe_dump(cur, allow_unicode=True, sort_keys=False), encoding="utf-8")
