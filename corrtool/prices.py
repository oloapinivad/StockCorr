"""Serie di prezzi: Yahoo Finance (con cache su disco) e file XML di Portfolio Performance."""
from __future__ import annotations

import time
import xml.etree.ElementTree as ET
from functools import lru_cache
from pathlib import Path

import pandas as pd

from .config import CACHE_DIR, Config, Instrument

PP_SCALE = 1e8  # Portfolio Performance salva i prezzi moltiplicati per 10^8


# ---------------------------------------------------------------- Yahoo

def _cache_file(ticker: str) -> Path:
    safe = ticker.replace("/", "_").replace("^", "_")
    return CACHE_DIR / "prices" / f"{safe}.csv"


def yahoo_prices(ticker: str, max_age_hours: float = 20, refresh: bool = False) -> pd.Series:
    """Chiusure giornaliere rettificate (dividendi inclusi), indice di date senza fuso orario."""
    f = _cache_file(ticker)
    if f.exists() and not refresh and (time.time() - f.stat().st_mtime) < max_age_hours * 3600:
        s = pd.read_csv(f, index_col=0, parse_dates=True).iloc[:, 0]
        s.name = ticker
        return s
    import yfinance as yf  # import qui: i test non ne hanno bisogno

    h = yf.Ticker(ticker).history(period="max", auto_adjust=True)
    if h is None or h.empty or "Close" not in h:
        raise ValueError(f"Nessun prezzo su Yahoo per {ticker}")
    s = h["Close"].dropna()
    s.index = pd.DatetimeIndex(s.index).tz_localize(None).normalize()
    s = s[~s.index.duplicated(keep="last")].astype(float)
    s = s[s > 0]
    s.name = ticker
    f.parent.mkdir(parents=True, exist_ok=True)
    s.to_csv(f)
    return s


FX_CURRENCIES = ("USD", "GBP", "CHF")


def to_eur(s: pd.Series, currency: str | None) -> pd.Series:
    """Serie di prezzi in EUR. EUR (o valuta ignota) resta com'è; USD, GBP (anche in penny, «GBp») e CHF si convertono con il cambio
    EUR{valuta}=X di Yahoo (unità di valuta per un euro), usando l'ultimo cambio noto nei giorni senza quotazione. Altre valute: ValueError."""
    raw = (currency or "EUR")
    cur = raw.upper()
    if cur == "EUR":
        return s
    pence = raw in ("GBp", "GBX") or cur == "GBX"
    if pence:
        cur, s = "GBP", s / 100.0
    if cur not in FX_CURRENCIES:
        raise ValueError(f"Valuta {cur} non supportata: servono quotazioni in EUR, USD, GBP o CHF")
    fx = yahoo_prices(f"EUR{cur}=X")
    rate = fx.reindex(fx.index.union(s.index)).ffill().bfill().reindex(s.index)
    out = s / rate
    out.name = s.name
    return out


def usd_in_eur() -> pd.Series:
    """Valore di un dollaro in euro (1 / EURUSD=X): sale quando il dollaro si rafforza. È il fattore cambio dei beta:
    un titolo in USD non coperto, visto in EUR, ha beta ~1 verso questa serie; uno coperto ~0."""
    fx = yahoo_prices("EURUSD=X")
    out = 1.0 / fx
    out.name = "USD/EUR"
    return out


def yahoo_info(ticker: str) -> dict:
    """Nome, valuta e borsa del ticker (dalla metadata di Yahoo)."""
    import yfinance as yf

    try:
        md = yf.Ticker(ticker).history_metadata or {}
    except Exception:
        md = {}
    if not md:
        try:
            yf.Ticker(ticker).history(period="5d")
            md = yf.Ticker(ticker).history_metadata or {}
        except Exception:
            md = {}
    return {
        "name": md.get("longName") or md.get("shortName") or ticker,
        "currency": md.get("currency"),
        "exchange": md.get("fullExchangeName") or md.get("exchangeName"),
    }


# ---------------------------------------------------------------- Portfolio Performance

@lru_cache(maxsize=4)
def _pp_index(path: str, mtime: float) -> dict[str, pd.Series]:
    """Tutte le serie del file PP indicizzate per ISIN (e per nome, in minuscolo)."""
    if Path(path).suffix.lower() in (".xls", ".xlsx"):          # elenco titoli del broker: prezzi dell'istantanea (Yahoo + ultimo del file)
        from .ppdata import load_pp
        pp = load_pp(path)
        return {r["isin"]: pp.prices[u] for u, r in pp.securities.iterrows() if r["isin"] and u in pp.prices}
    root = ET.parse(path).getroot()
    out: dict[str, pd.Series] = {}
    for sec in root.iter("security"):
        prices = sec.find("prices")
        if prices is None or len(prices) == 0:
            continue  # riferimenti XStream (<security reference=.../>) o titoli senza prezzi
        data = {p.get("t"): int(p.get("v")) / PP_SCALE for p in prices if p.get("t") and p.get("v")}
        s = pd.Series(data, dtype=float)
        s.index = pd.to_datetime(s.index)
        s = s.sort_index()
        s = s[s > 0]
        isin = (sec.findtext("isin") or "").strip().upper()
        name = (sec.findtext("name") or "").strip()
        s.name = name or isin
        if isin:
            out[isin] = s
        if name:
            out.setdefault(name.lower(), s)
    return out


def pp_prices(pp_file: Path, isin: str) -> pd.Series:
    p = Path(pp_file).expanduser()
    if not p.exists():
        raise FileNotFoundError(f"File di Portfolio Performance non trovato: {p}")
    idx = _pp_index(str(p), p.stat().st_mtime)
    s = idx.get(isin.upper())
    if s is None:
        raise KeyError(f"ISIN {isin} non presente (o senza prezzi) nel file di Portfolio Performance")
    return s


def pp_isins(pp_file: Path) -> list[str]:
    p = Path(pp_file).expanduser()
    if not p.exists():
        return []
    return [k for k in _pp_index(str(p), p.stat().st_mtime) if len(k) == 12 and k[:2].isalpha()]


# ---------------------------------------------------------------- dispatcher

def instrument_prices(inst: Instrument, cfg: Config, refresh: bool = False) -> pd.Series:
    if inst.source == "pp":
        if cfg.pp_file is None:
            raise FileNotFoundError("portfolio_performance_file non impostato in config.yaml")
        return pp_prices(cfg.pp_file, inst.pp_isin or inst.isin)
    if not inst.ticker:
        raise ValueError(f"{inst.name}: manca il ticker")
    return yahoo_prices(inst.ticker, cfg.cache_max_age_hours, refresh)
