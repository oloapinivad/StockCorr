"""Lettura completa del file XML di Portfolio Performance (SOLO lettura, mai scrivere): titoli, prezzi, transazioni,
conti e tassonomie (regioni, rischio, tipo di titolo...). Serve alla pagina «Recap».

Il file è serializzato con XStream: gli elementi ripetuti sono rimpiazzati da riferimenti relativi
(`reference="../../securities/security[23]"`), che qui vengono risolti con `_resolve`.
Unità di PP: importi ×10^2, quote ×10^8, prezzi ×10^8, pesi delle assegnazioni ×10^2 (10000 = 100%).
"""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import pandas as pd

AMOUNT, SHARES, PRICE, WEIGHT = 100.0, 1e8, 1e8, 10000.0

# effetto sul saldo del conto (+1 entra, -1 esce)
CASH_SIGN = {"DEPOSIT": 1, "REMOVAL": -1, "INTEREST": 1, "INTEREST_CHARGE": -1, "DIVIDENDS": 1, "FEES": -1,
             "FEES_REFUND": 1, "TAXES": -1, "TAX_REFUND": 1, "BUY": -1, "SELL": 1, "TRANSFER_IN": 1, "TRANSFER_OUT": -1}
SHARE_SIGN = {"BUY": 1, "DELIVERY_INBOUND": 1, "SELL": -1, "DELIVERY_OUTBOUND": -1}


@dataclass
class PPData:
    securities: pd.DataFrame            # indice uuid: name, isin, ticker, currency, retired
    prices: dict[str, pd.Series]        # uuid -> prezzi (valuta del titolo)
    trades: pd.DataFrame                # date, uuid, type, shares, amount, account
    cash: pd.DataFrame                  # date, account, type, amount (con segno: effetto sul saldo), uuid
    accounts: list[str]
    taxonomies: dict[str, dict[str, list[tuple[tuple[str, ...], float]]]] = field(default_factory=dict)
    # taxonomies[nome][uuid] = [(percorso dalla radice escluso, peso 0..1), ...]
    currency: str = "EUR"
    snapshot: bool = False              # True = fotografia da un elenco titoli del broker (niente storia: vedi corrtool/snapshot.py)
    owner: str = ""
    warnings: list = field(default_factory=list)


BROKER_EXT = (".xls", ".xlsx")
PENSION_RE = re.compile(r"perseo|pension|previdenz", re.I)    # conti che sono un fondo pensione, non liquidità


def pension_accounts(pp: "PPData") -> list[str]:
    return [a for a in pp.accounts if PENSION_RE.search(a or "")]


def _parent_map(root: ET.Element) -> dict[ET.Element, ET.Element]:
    return {c: p for p in root.iter() for c in p}


def _resolve(el: ET.Element, parents: dict) -> ET.Element:
    """Segue `reference` (percorso relativo XStream) fino all'elemento vero."""
    seen = 0
    while el.get("reference") and seen < 10:
        cur = el
        for seg in el.get("reference").split("/"):
            if seg == "..":
                cur = parents[cur]
            elif seg in ("", "."):
                continue
            else:
                m = re.fullmatch(r"([^\[]+)(?:\[(\d+)\])?", seg)
                tag, n = m.group(1), int(m.group(2) or 1)
                cur = [c for c in cur if c.tag == tag][n - 1]
        el, seen = cur, seen + 1
    return el


def _d(s: str | None) -> pd.Timestamp:
    return pd.Timestamp(s[:10])


@lru_cache(maxsize=2)
def _load(path: str, mtime: float) -> PPData:
    root = ET.parse(path).getroot()
    parents = _parent_map(root)
    secs, prices = [], {}
    for sec in root.find("securities"):
        uid = sec.findtext("uuid")
        secs.append({"uuid": uid, "name": (sec.findtext("name") or "").strip(), "isin": (sec.findtext("isin") or "").strip().upper(),
                     "ticker": (sec.findtext("tickerSymbol") or "").strip(), "currency": sec.findtext("currencyCode") or "EUR",
                     "retired": sec.findtext("isRetired") == "true"})
        pr = sec.find("prices")
        if pr is not None and len(pr):
            s = pd.Series({_d(p.get("t")): int(p.get("v")) / PRICE for p in pr if p.get("t") and p.get("v")}, dtype=float).sort_index()
            prices[uid] = s[s > 0]
    sdf = pd.DataFrame(secs).set_index("uuid")

    trades, cash, seen, accounts = [], [], set(), []
    accounts = [a.findtext("name") or "Conto" for a in (_resolve(x, parents) for x in root.find("accounts"))]
    def owner(t) -> str:
        """Conto che possiede un movimento: l'antenato `account` (movimenti di conto) o quello del crossEntry (acquisti/vendite)."""
        if t.tag == "account-transaction":
            cur = parents.get(t)
            while cur is not None and cur.tag != "account":
                cur = parents.get(cur)
            return (cur.findtext("name") or "") if cur is not None else ""
        ce = t.find("crossEntry")
        a = _resolve(ce, parents).find("account") if ce is not None else None
        return (_resolve(a, parents).findtext("name") or "") if a is not None else ""

    for el in list(root.iter("account-transaction")) + list(root.iter("portfolio-transaction")):
        t = _resolve(el, parents)
        uid, typ = t.findtext("uuid"), t.findtext("type")
        if uid is None or typ is None or uid in seen:
            continue
        seen.add(uid)
        sec_el = t.find("security")
        sec = _resolve(sec_el, parents).findtext("uuid") if sec_el is not None else None
        amount = int(t.findtext("amount") or 0) / AMOUNT
        date = _d(t.findtext("date"))
        if t.tag == "portfolio-transaction":
            trades.append({"date": date, "uuid": sec, "type": typ, "amount": amount,
                           "shares": int(t.findtext("shares") or 0) / SHARES, "account": owner(t)})
            if typ in ("BUY", "SELL"):      # il lato contanti dell'acquisto/vendita è nel «crossEntry»: lo ricavo da qui
                cash.append({"date": date, "account": owner(t), "type": typ, "amount": CASH_SIGN[typ] * amount, "uuid": sec})
        elif typ in CASH_SIGN and typ not in ("BUY", "SELL"):
            cash.append({"date": date, "account": owner(t), "type": typ, "amount": CASH_SIGN[typ] * amount, "uuid": sec})
    trades = pd.DataFrame(trades, columns=["date", "uuid", "type", "shares", "amount", "account"]).sort_values("date")
    cash = pd.DataFrame(cash, columns=["date", "account", "type", "amount", "uuid"]).sort_values("date")
    return PPData(sdf, prices, trades, cash, accounts, _taxonomies(root, parents), root.findtext("baseCurrency") or "EUR")


def _taxonomies(root: ET.Element, parents: dict) -> dict:
    out: dict = {}
    for tax in root.find("taxonomies"):
        name, assign = tax.findtext("name"), {}

        def walk(c, path):
            for a in c.findall("assignments/assignment"):
                v = a.find("investmentVehicle")
                if v is None:
                    continue
                v = _resolve(v, parents)
                uid = v.findtext("uuid")
                if uid:
                    assign.setdefault(uid, []).append((tuple(path), int(a.findtext("weight") or 0) / WEIGHT))
            for ch in c.findall("children/classification"):
                walk(ch, path + [(ch.findtext("name") or "").strip()])

        walk(tax.find("root"), [])
        out[name] = assign
    return out


def load_pp(pp_file) -> PPData:
    p = Path(pp_file).expanduser()
    if not p.exists():
        raise FileNotFoundError(f"File di Portfolio Performance non trovato: {p}")
    if p.suffix.lower() in BROKER_EXT:               # elenco titoli del broker (Excel): portafoglio «istantanea», niente storia
        from .snapshot import load_snapshot_cached
        return load_snapshot_cached(str(p), p.stat().st_mtime)
    return _load(str(p), p.stat().st_mtime)


# ---------------------------------------------------------------- serie nel tempo

def holdings_shares(pp: PPData, end: pd.Timestamp | None = None) -> pd.DataFrame:
    """Quote possedute ogni giorno (colonne = uuid)."""
    t = pp.trades[pp.trades["type"].isin(SHARE_SIGN)].copy()
    t["q"] = t["shares"] * t["type"].map(SHARE_SIGN)
    last = max([s.index[-1] for s in pp.prices.values()] + [t["date"].max()])
    end = min(end or last, last)
    days = pd.date_range(min(t["date"].min(), pp.cash["date"].min()), end, freq="D")   # anche i versamenti prima del primo acquisto
    m = t.pivot_table(index="date", columns="uuid", values="q", aggfunc="sum").reindex(days).fillna(0).cumsum()
    m[m.abs() < 1e-6] = 0.0
    return m


def values_by_security(pp: PPData, end: pd.Timestamp | None = None) -> pd.DataFrame:
    """Controvalore giornaliero (valuta base) di ogni titolo = quote × prezzo (ultimo noto; prima del primo prezzo, il primo)."""
    sh = holdings_shares(pp, end)
    cols = {}
    for uid in sh.columns[(sh != 0).any()]:
        pr = pp.prices.get(uid)
        if pr is None:                      # nessun prezzo: valgo al prezzo medio di acquisto
            t = pp.trades[(pp.trades["uuid"] == uid) & (pp.trades["type"] == "BUY")]
            if t.empty:
                continue
            pr = pd.Series({t["date"].iloc[0]: t["amount"].sum() / max(t["shares"].sum(), 1e-9)})
        p = pr.reindex(pr.index.union(sh.index)).ffill().bfill().reindex(sh.index)
        cols[uid] = sh[uid] * p
    return pd.DataFrame(cols, index=sh.index)


def _cash_and_flows(pp: PPData, index: pd.DatetimeIndex) -> tuple[pd.Series, pd.Series, pd.Series]:
    """Liquidità, saldo dei conti-fondo pensione e versamenti esterni netti, per giorno.
    I saldi sono quelli di PP (somma dei movimenti): possono essere negativi se gli acquisti precedono il primo versamento
    registrato (capitale iniziale non annotato in PP). Il fondo pensione (conto con «Perseo», «pension», «previdenz»
    nel nome) è un patrimonio a sé, non liquidità."""
    c = pp.cash
    pen = c["account"].isin(pension_accounts(pp))
    days = index.union(c["date"].unique())

    def cum(df):
        return df.groupby("date")["amount"].sum().reindex(days).fillna(0.0).cumsum()

    ext = c[c["type"].isin(["DEPOSIT", "REMOVAL", "TRANSFER_IN", "TRANSFER_OUT"])].groupby("date")["amount"].sum()
    return (cum(c[~pen]).reindex(index).ffill().fillna(0.0), cum(c[pen]).reindex(index).ffill().fillna(0.0),
            ext.reindex(index).fillna(0.0))


def total_series(pp: PPData, end: pd.Timestamp | None = None) -> pd.DataFrame:
    """Valore totale (titoli + liquidità), versato netto cumulato e rendimento ponderato nel tempo (TWR)."""
    v = values_by_security(pp, end)
    cb, pen, flows = _cash_and_flows(pp, v.index)
    total = v.sum(axis=1) + cb + pen
    r = ((total - flows) / total.shift(1) - 1).where(total.shift(1) > 1)
    r = r.fillna(0.0).clip(-0.5, 0.5)
    return pd.DataFrame({"valore": total, "titoli": v.sum(axis=1), "liquidita": cb, "pensione": pen,
                         "versato": flows.cumsum(), "ritorno": r, "indice_twr": (1 + r).cumprod() * 100})


def position_table(pp: PPData, at: pd.Timestamp | None = None) -> pd.DataFrame:
    """Posizioni aperte: quote, controvalore, costo medio e utile non realizzato (costo medio ponderato)."""
    v = values_by_security(pp)
    at = at or v.index[-1]
    sh = holdings_shares(pp).loc[at]
    rows = []
    for uid in sh.index[sh != 0]:
        t = pp.trades[(pp.trades["uuid"] == uid) & (pp.trades["date"] <= at)]
        qty, cost = 0.0, 0.0
        for _, x in t.iterrows():
            if SHARE_SIGN.get(x["type"], 0) > 0:
                qty += x["shares"]
                cost += x["amount"]
            elif SHARE_SIGN.get(x["type"], 0) < 0 and qty > 0:
                cost -= cost * min(x["shares"] / qty, 1)
                qty -= x["shares"]
        value = float(v.loc[at, uid])
        divs = pp.cash[(pp.cash["uuid"] == uid) & (pp.cash["type"] == "DIVIDENDS")]["amount"].sum()
        rows.append({"uuid": uid, "name": pp.securities.loc[uid, "name"], "isin": pp.securities.loc[uid, "isin"],
                     "shares": float(sh[uid]), "value": value, "cost": cost, "pl": value - cost, "dividends": float(divs)})
    df = pd.DataFrame(rows)
    if len(df):
        df["pl_pct"] = df["pl"] / df["cost"].where(df["cost"] > 0)
    return df
