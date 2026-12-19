"""Portafoglio «istantanea»: da un elenco di titoli del broker (`broker_xls`) a un `PPData`, così Recap e Interventi lavorano come con Portfolio Performance.

Differenze da un portafoglio PP vero (da tenere presenti in UI):
- NIENTE storia del portafoglio: una sola data, un solo acquisto fittizio per titolo al prezzo di carico. Rendimento nel tempo (TWR), versato, valore storico,
  incassi e composizione passata non esistono e vanno nascosti (`PPData.snapshot = True`).
- Le tassonomie (classe, area, rischio 1-7, tipo, sostenibilità) non ci sono nel file: si ricavano così, in ordine di priorità:
  1. `classificazione.yaml` (dati utente, {ISIN: {kind, regione, rischio, tipo, obbligazione, sostenibilita, nome}}): vince su tutto;
  2. un portafoglio PP di riferimento (`seed`), per gli ISIN che ci sono già: stesse classificazioni, stesso nome esteso;
  3. regole sul nome e sull'ISIN (BTP, monetari, oro, obbligazioni, azioni per area) più, se disponibile, la scheda justETF (rischio KID, SFDR).
  Le regole sono approssimate: la tabella «Come ho classificato i titoli» mostra il risultato per correggerlo in `classificazione.yaml`.
- La liquidità non è nel file: si passa a parte (`cash`).
- I prezzi storici (per correlazioni e Interventi) vengono da Yahoo tramite ticker noto; senza ticker (BTP) c'è solo l'ultimo prezzo del file.
Il file del broker è solo letto.
"""
from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path

import pandas as pd
import yaml

from .broker_xls import Holdings, read_holdings
from .ppdata import PPData

UNCLASSIFIED_SRRI = {"Monetari": 1, "Governativo": 2, "Corporate": 3, "Misto": 3, "Materie Prime": 5, "Azione": 5}

GOV_RE = re.compile(r"^(B\.?T\.?P|BOT\b|CCT|CTZ)", re.I)
INFL_RE = re.compile(r"\bITA\b|BTP.{0,2}I\b|INFL|LINKED|LINKER", re.I)
MONEY_RE = re.compile(r"OVERNIGHT|\bOVNI|EONIA|ESTR|€STR|MONEY|MONET|\b0-?6M\b|ULTRA ?SHORT|\bLIQUID", re.I)
GOLD_RE = re.compile(r"\bGOLD\b|\bORO\b|PHYS|SILVER|COMMOD|MATERIE PRIME|\bCRUDE\b", re.I)
BOND_RE = re.compile(r"\bBD\b|BOND|\bGV\b|\bGOVT?\b|TREAS|\bCORP|\bCB\b|\bTR BD\b|AGGR|CREDIT|INFLAT|HIGH YIELD|\bHY\b|FLT ?RT|FLOAT|\bFRN\b", re.I)
BOND_GOV_RE = re.compile(r"\bGV\b|\bGOVT?\b|TREAS|GOVERN|\bTR BD\b", re.I)
BOND_CORP_RE = re.compile(r"CORP|\bCB\b|\bCP\b|CREDIT|\bIG\b|HIGH YIELD|\bHY\b", re.I)
FLOAT_RE = re.compile(r"FLT|FLOAT|\bFRN\b|MOBILE", re.I)

US_PATH = ("America", "Nord America", "Stati Uniti")
IT_PATH = ("Europa", "Sud Europa", "Italia")


def _region_from_name(name: str, countries: list[dict] | None) -> tuple[tuple[str, ...], str]:
    """(percorso «Regioni», etichetta breve per «Kind») dalla scheda justETF (paesi) o, in mancanza, dal nome."""
    n = name.upper()
    if re.search(r"\bEM\b|EMERG|\bEMU?\b MKT", n):
        return ("Mercati emergenti",), "Emergenti"
    if re.search(r"NASDAQ|S&P ?500|\bUSA?\b|\bUS\b|\$|\bUSD\b|TREAS", n):
        return US_PATH, "USA"
    if re.search(r"\bEUR\b.*\bSRI\b|EUROPE|EURO\b|\bEU\b|\bEUR\b", n) and not re.search(r"\bGL\b|WORLD|WRLD|WRD|ACWI|GLOB", n):
        return ("Europa",), "Europa"
    if re.search(r"WORLD|WRLD|WRD|ACWI|GLOB|\bGL\b|\bSC\b", n):
        return ("Globale",), "Globale"
    if countries:
        top = countries[0]
        if top.get("peso", 0) >= 55 and "Stati Uniti" in top.get("nome", ""):
            return US_PATH, "USA"
        return ("Globale",), "Globale"
    return ("Globale",), "Globale"


def classify(name: str, isin: str, market: str = "", info: dict | None = None) -> dict:
    """Classificazioni di un titolo come {tassonomia: [(percorso, peso)]} con la stessa struttura di PP. Regole sul nome + scheda justETF."""
    info = info or {}
    tax: dict[str, list] = {}
    n = name.upper()
    srri = info.get("srri")
    sfdr = info.get("sfdr")
    if GOV_RE.search(name) or (isin.startswith("IT") and isin[2:6] == "0005" and "BTP" in n):
        kind, bond = ("Investito", "Obbligazione", "Governativo", "Italia"), "Inflazione" if INFL_RE.search(name) else "Fisso"
        reg, tipo, sost, base = IT_PATH, "Obbligazione", ("Bond",), "Governativo"
    elif MONEY_RE.search(name):
        kind, bond, reg, tipo, sost, base = ("Investito", "Monetari"), "Monetari", ("Europa",), "Exchange Traded Fund", ("Bond",), "Monetari"
    elif GOLD_RE.search(name):
        kind, bond, reg, tipo, sost, base = ("Investito", "Materie Prime"), None, ("Globale",), "Exchange Traded Fund", ("ETC",), "Materie Prime"
    elif BOND_RE.search(name):
        gov = bool(BOND_GOV_RE.search(name)) and not BOND_CORP_RE.search(name)
        sub = "Governativo" if gov else "Corporate" if BOND_CORP_RE.search(name) else "Misto"
        reg, geo = _region_from_name(name, info.get("paesi"))
        label = {"USA": "USA", "Europa": "Euro", "Globale": "Globale", "Emergenti": "Emergenti"}[geo]
        kind = ("Investito", "Obbligazione", sub) + ((label,) if sub == "Governativo" else ())
        bond = "Mobile" if FLOAT_RE.search(name) else "Inflazione" if INFL_RE.search(name) else "Fisso"
        tipo, base = "Exchange Traded Fund", sub
        sost = ("B", "B") if sfdr else ("Unrated",)
    else:
        reg, geo = _region_from_name(name, info.get("paesi"))
        kind, bond, tipo, base = ("Investito", "Azione", geo), None, "Exchange Traded Fund", "Azione"
        sost = ("B", "B") if sfdr else ("Unrated",)
    tax["Kind"] = [(kind, 1.0)]
    tax["Regioni"] = [(reg, 1.0)]
    tax["Rischio"] = [((str(int(srri if srri else UNCLASSIFIED_SRRI.get(base, 4))),), 1.0)]
    tax["Tipo di Titolo"] = [((tipo,), 1.0)]
    tax["Sustainability"] = [(sost, 1.0)]
    if bond:
        tax["Obbligazione"] = [((bond,), 1.0)]
    return tax


def _user_overrides(path: Path | None) -> dict:
    if path and Path(path).exists():
        try:
            d = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
            return {str(k).upper(): v for k, v in d.items() if isinstance(v, dict)}
        except Exception:
            return {}
    return {}


def _apply_override(tax: dict, o: dict) -> dict:
    """`classificazione.yaml`: kind: «Obbligazione/Governativo/Italia», regione: «Europa/Sud Europa/Italia», rischio: 3, tipo, obbligazione, sostenibilita: «B»."""
    out = dict(tax)
    split = lambda s: tuple(x.strip() for x in str(s).split("/") if x.strip())
    if o.get("kind"):
        out["Kind"] = [(("Investito",) + split(o["kind"]), 1.0)]
    if o.get("regione"):
        out["Regioni"] = [(split(o["regione"]), 1.0)]
    if o.get("rischio"):
        out["Rischio"] = [((str(int(o["rischio"])),), 1.0)]
    if o.get("tipo"):
        out["Tipo di Titolo"] = [((str(o["tipo"]),), 1.0)]
    if o.get("obbligazione"):
        out["Obbligazione"] = [((str(o["obbligazione"]),), 1.0)]
    if o.get("sostenibilita"):
        out["Sustainability"] = [(split(o["sostenibilita"]), 1.0)]
    return out


def build(h: Holdings, *, cash: float = 0.0, tickers: dict[str, str] | None = None, price_fn=None, info_fn=None,
          seed: PPData | None = None, overrides_path: Path | None = None) -> PPData:
    """Costruisce il `PPData` dell'istantanea. `price_fn(ticker) -> Series` e `info_fn(isin) -> dict` portano la rete (iniettabili nei test)."""
    tickers = {k.upper(): v for k, v in (tickers or {}).items()}
    over = _user_overrides(overrides_path)
    seed_by_isin = {}
    if seed is not None:
        for uid, r in seed.securities.iterrows():
            if r["isin"]:
                seed_by_isin[r["isin"]] = uid
    day = h.asof.normalize()
    start = day - pd.Timedelta(days=1)
    secs, prices, trades, cashrows, taxes = [], {}, [], [], {}
    account = h.owner or "Conto"
    for r in h.rows.itertuples():
        isin = r.isin
        sd = seed_by_isin.get(isin)
        name = (seed.securities.loc[sd, "name"] if sd is not None else r.titolo).strip()
        info = (info_fn(isin) if info_fn else {}) or {}
        tax = classify(r.titolo, isin, r.mercato, info)
        if sd is not None:                                    # classificazioni già fatte a mano in PP per lo stesso ISIN
            for t, assign in seed.taxonomies.items():
                if sd in assign:
                    tax[t] = list(assign[sd])
        tax = _apply_override(tax, over.get(isin, {}))
        name = str(over.get(isin, {}).get("nome") or name)
        ticker = tickers.get(isin, "")
        is_bond_nominal = tax["Kind"][0][0][1:2] == ("Obbligazione",) and not ticker      # BTP: quantità = nominale, prezzo ogni 100
        shares = r.quantita / 100 if is_bond_nominal else r.quantita
        last = r.controvalore / shares if shares else (r.ultimo_prezzo or 0.0)           # il controvalore include il rateo: il prezzo lo assorbe
        cost = (r.costo_medio or r.ultimo_prezzo or 0.0) * (r.quantita / 100 if is_bond_nominal else r.quantita)
        hist = None
        if ticker and price_fn is not None:
            try:
                hist = price_fn(ticker)
            except Exception:
                hist = None
        pr = pd.Series(dtype=float)
        if hist is not None and len(hist):
            pr = hist[hist.index < day].astype(float)
        pr = pd.concat([pr, pd.Series({day: last})]).sort_index()
        pr = pr[~pr.index.duplicated(keep="last")]
        secs.append({"uuid": isin, "name": name, "isin": isin, "ticker": ticker, "currency": "EUR", "retired": False})
        prices[isin] = pr
        trades.append({"date": start, "uuid": isin, "type": "BUY", "shares": float(shares), "amount": float(cost), "account": account})
        cashrows.append({"date": start, "account": account, "type": "DEPOSIT", "amount": float(cost), "uuid": None})
        cashrows.append({"date": start, "account": account, "type": "BUY", "amount": -float(cost), "uuid": isin})
        for t, a in tax.items():
            taxes.setdefault(t, {})[isin] = a
    if cash:
        cashrows.append({"date": start, "account": account, "type": "DEPOSIT", "amount": float(cash), "uuid": None})
    pp = PPData(pd.DataFrame(secs).set_index("uuid"), prices, pd.DataFrame(trades, columns=["date", "uuid", "type", "shares", "amount", "account"]),
                pd.DataFrame(cashrows, columns=["date", "account", "type", "amount", "uuid"]), [account], taxes, "EUR")
    pp.snapshot = True
    pp.owner = h.owner
    pp.broker = h.rows.set_index("isin")        # utile/perdita dichiarati dal broker (il controvalore dei BTP include il rateo)
    pp.asof = h.asof
    return pp


def _profile_raw() -> dict:
    """Impostazioni del profilo (portfolio.yaml sopra config.yaml) lette SENZA passare da load_config (che a sua volta legge il portafoglio)."""
    from .config import CONFIG_PATH, EXAMPLE_PATH, PORTFOLIO_PATH
    raw: dict = {}
    for f in (CONFIG_PATH if CONFIG_PATH.exists() else EXAMPLE_PATH, PORTFOLIO_PATH):
        try:
            if f.exists():
                raw.update(yaml.safe_load(f.read_text(encoding="utf-8")) or {})
        except Exception:
            pass
    return raw


def resolve_tickers(isins: list[tuple[str, str]], known: dict[str, str], *, search=None, fetch=None, save=None) -> dict[str, str]:
    """Ticker Yahoo per gli ISIN ancora senza: ricerca + scelta della quotazione in EUR con più storia (`resolve.pick_best`).
    Quotazioni in EUR, USD, GBP o CHF (convertite in euro). Il risultato si ricorda in isin_map.yaml (`save`), così la rete serve una volta sola. I BTP non hanno ticker: restano senza."""
    from . import resolve as R
    out = dict(known)
    for isin, name in isins:
        if isin in out or GOV_RE.search(name):
            continue
        try:
            cands = R.search_candidates(isin, search)
            best = R.pick_best(cands, fetch) if fetch else (cands[0].symbol if cands else None)
            if best and fetch and fetch(best)[1] not in ("EUR", "USD", "GBP", "GBp", "CHF"):   # le altre valute non si convertono
                best = None
        except Exception:
            best = None
        if best:
            out[isin] = best
            if save:
                save(isin, best)
    return out


@lru_cache(maxsize=4)
def load_snapshot_cached(path: str, mtime: float) -> PPData:
    return load_snapshot(path)


def load_snapshot(path, *, fetch: bool = True) -> PPData:
    """Legge il file del broker e costruisce il portafoglio. Impostazioni nel profilo (config.yaml / portfolio.yaml):
    `cash_eur` (liquidità, non presente nel file), `snapshot_seed` (file PP con classificazioni già fatte per gli stessi ISIN, facoltativo).
    Con `fetch` usa Yahoo (storia dei prezzi) e justETF (rischio KID, SFDR); senza rete restano le regole sul nome."""
    from . import etfinfo
    from .config import DATA, ISIN_MAP_PATH, ROOT, load_isin_map, save_isin_choice
    from .prices import to_eur, yahoo_info, yahoo_prices
    h = read_holdings(path)
    raw = _profile_raw()
    known = {}
    shared = ROOT / "isin_map.yaml"                  # mappa ISIN→ticker del progetto principale: informazione pubblica, riusata come ripiego
    if shared.exists() and shared != ISIN_MAP_PATH:
        try:
            known.update({str(k).upper(): v for k, v in (yaml.safe_load(shared.read_text(encoding="utf-8")) or {}).items()})
        except Exception:
            pass
    known.update({k.upper(): v for k, v in (raw.get("known_isins") or {}).items()})
    known.update(load_isin_map())
    seed = None
    if raw.get("snapshot_seed"):
        try:
            from .ppdata import load_pp
            seed = load_pp(raw["snapshot_seed"])
        except Exception:
            seed = None
    max_age = float((raw.get("analysis") or {}).get("cache_max_age_hours", 20))
    if fetch:
        todo = [(r.isin, r.titolo) for r in h.rows.itertuples()]
        def _fetch(sym):
            s = yahoo_prices(sym, max_age)
            return s, (yahoo_info(sym).get("currency") or "")
        known = resolve_tickers(todo, known, fetch=_fetch, save=save_isin_choice)
    price_fn = (lambda t: to_eur(yahoo_prices(t, max_age), yahoo_info(t).get("currency"))) if fetch else None
    info_fn = (lambda i: etfinfo.get(i, fetch=fetch))
    pp = build(h, cash=float(raw.get("cash_eur") or 0.0), tickers=known, price_fn=price_fn, info_fn=info_fn, seed=seed,
               overrides_path=DATA / "classificazione.yaml")
    pp.warnings = list(h.warnings)
    return pp
