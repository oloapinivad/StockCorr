"""Recap del portafoglio reale (da Portfolio Performance): esposizioni nel tempo per classe, geografia, rischio,
strumento, emittente; indicatori di rendimento, rischio, concentrazione, incassi; scenario di proiezione. Niente rete.

Le classificazioni sono le tassonomie di PP applicate ALLA SITUAZIONE ATTUALE di ogni titolo (PP non le storicizza):
la ripartizione passata è quindi «come se oggi classificassi quello che possedevi allora».
"""
from __future__ import annotations

import re

import numpy as np
import pandas as pd
import yaml

from .config import DATA
from .ppdata import PPData, holdings_shares, total_series, values_by_security  # noqa: F401  (riesportati)

CASH, UNCL, PENS = "Liquidità", "Non classificato", "Fondo pensione"
KIND_LABEL = {"Azione": "Azioni", "Obbligazione": "Obbligazioni", "Materie Prime": "Materie prime", "Monetari": "Monetario",
              "Liquidità": "Liquidità", "Fondo Pensione": "Fondo pensione"}

# (parola nel nome, emittente): il primo che combacia vince. Si possono aggiungere/sovrascrivere in recap.yaml (chiave `issuers`).
ISSUER_RULES = [("b.t.p", "Stato italiano"), ("btp", "Stato italiano"), ("cct", "Stato italiano"), ("spagna", "Stato spagnolo"),
                ("grecia", "Stato greco"), ("gie psa", "GIE PSA Trésorerie"), ("ishares", "BlackRock (iShares)"),
                ("spdr", "State Street (SPDR)"), ("amundi", "Amundi"), ("bnp", "BNP Paribas AM"), ("xtrackers", "DWS (Xtrackers)"),
                ("ubs", "UBS AM"), ("invesco", "Invesco"), ("vanguard", "Vanguard"), ("hsbc", "HSBC AM"), ("etica", "Etica SGR"),
                ("perseo", "Fondo Perseo Sirio")]
ISSUER_RECAP = DATA / "recap.yaml"


def _issuer_rules() -> list[tuple[str, str]]:
    extra = []
    if ISSUER_RECAP.exists():
        raw = yaml.safe_load(ISSUER_RECAP.read_text(encoding="utf-8")) or {}
        extra = [(str(k).lower(), str(v)) for k, v in (raw.get("issuers") or {}).items()]
    return extra + ISSUER_RULES


# Tipo di emittente: prima un settore dal nome (singole società e fondi tematici), poi la classe dalla tassonomia «Kind» di PP
# (governativo / corporate / misto per le obbligazioni). Regole estendibili in recap.yaml (chiave `tipi`: {parola: etichetta}).
SECTOR_RULES = [(r"intesa|unicredit|banca|bank of", "Banche"), (r"\benel\b|\biren\b|util", "Utilities"),
                (r"\beni\b|enrg|energy|oil", "Energia"), (r"campari|ferrero|nestl|danone", "Consumi")]
BOND_KIND = {"Governativo": "Governativi", "Corporate": "Societarie (corporate)", "Misto": "Obbligazioni miste"}


def _type_rules() -> list[tuple[str, str]]:
    extra = []
    if ISSUER_RECAP.exists():
        raw = yaml.safe_load(ISSUER_RECAP.read_text(encoding="utf-8")) or {}
        extra = [(re.escape(str(k).lower()), str(v)) for k, v in (raw.get("tipi") or {}).items()]
    return extra + SECTOR_RULES


def issuer_type(name: str, kind_path: tuple[str, ...] = ()) -> str:
    """Tipo di emittente semplificato: Governativi, Societarie, Banche, Utilities, Energia, Consumi, Azioni diversificate, Oro..."""
    n = name.lower()
    for pat, label in _type_rules():
        if re.search(pat, n):
            return label
    k = [x for x in kind_path if x != "Investito"]
    if not k:
        return "Altro"
    top = k[0]
    if top == "Obbligazione":
        return BOND_KIND.get(k[1], "Obbligazioni miste") if len(k) > 1 else "Obbligazioni miste"
    if top == "Azione":
        return "Altre azioni singole" if len(k) > 1 and k[1] == "Milano" else "Azioni diversificate (fondi/ETF)"
    return {"Materie Prime": "Oro e materie prime", "Monetari": "Monetario", "Liquidità": "Liquidità",
            "Fondo Pensione": PENS}.get(top, "Altro")


def issuer_of(name: str, isin: str = "") -> str:
    n = name.lower()
    for key, label in _issuer_rules():
        if key in n or key == isin.lower():
            return label
    return name.strip().title() if name.isupper() else name.strip()      # azioni singole: l'emittente è la società


# ---------------------------------------------------------------- pesi di classificazione

def _label(dim: str, path: tuple[str, ...]) -> str:
    if dim == "classe":
        p = path[1] if path and path[0] == "Investito" and len(path) > 1 else (path[0] if path else UNCL)
        return KIND_LABEL.get(p, p)
    if dim == "geografia":
        return "Italia" if "Italia" in path else (path[0] if path else UNCL)
    if dim == "paese":
        return path[-1] if path else UNCL
    return path[0] if path else UNCL                              # rischio, strumento, tipo obbligazione


TAX = {"classe": "Kind", "geografia": "Regioni", "paese": "Regioni", "rischio": "Rischio", "strumento": "Tipo di Titolo",
       "tipo_obbl": "Obbligazione"}
DIM_NAMES = {"classe": "Classe di investimento", "geografia": "Area geografica", "paese": "Paese", "rischio": "Rischio (1-7)",
             "strumento": "Tipo di strumento", "emittente": "Tipo di emittente", "gestore": "Gestore del fondo",
             "tipo_obbl": "Tipo di obbligazione"}


def weights(pp: PPData, dim: str, uuids=None) -> pd.DataFrame:
    """Pesi (0..1) di ogni titolo sulle etichette di una dimensione. Il resto, se un titolo non è classificato del tutto, è «Non classificato»."""
    sec = pp.securities
    uuids = list(sec.index if uuids is None else uuids)
    rows = {}
    if dim == "gestore":
        for u in uuids:
            rows[u] = {issuer_of(sec.loc[u, "name"], sec.loc[u, "isin"]): 1.0}
    elif dim == "emittente":
        kind = pp.taxonomies.get("Kind", {})
        for u in uuids:
            paths = sorted(kind.get(u, []), key=lambda x: -x[1])
            rows[u] = {issuer_type(sec.loc[u, "name"], paths[0][0] if paths else ()): 1.0}
    else:
        asg = pp.taxonomies.get(TAX[dim], {})
        for u in uuids:
            acc: dict[str, float] = {}
            for path, w in asg.get(u, []):
                acc[_label(dim, path)] = acc.get(_label(dim, path), 0.0) + w
            tot = sum(acc.values())
            if tot > 1.0001:
                acc = {k: v / tot for k, v in acc.items()}
            elif tot < 0.9999:
                acc[UNCL] = 1.0 - tot
            rows[u] = acc
    return pd.DataFrame.from_dict(rows, orient="index").fillna(0.0).reindex(uuids).fillna(0.0)


# Fondo pensione (Perseo Sirio, profilo bilanciato dinamico): 70% azionario, 30% obbligazionario. Modificabile in recap.yaml
# (`fondo_pensione: {azioni: 70, obbligazioni: 30}`). Serve per «scomporre» il fondo nelle ripartizioni per classe e per tipo di emittente.
PENSION_MIX = {"azioni": 0.70, "obbligazioni": 0.30}
PENSION_LABELS = {"classe": {"azioni": "Azioni", "obbligazioni": "Obbligazioni"},
                  "emittente": {"azioni": "Azioni diversificate (fondi/ETF)", "obbligazioni": "Obbligazioni miste"}}


# Come si chiama il fondo pensione nelle viste dove ha un'identità: Perseo Sirio è italiano ed è anche il gestore di se stesso.
# In «area geografica» resta una fetta a parte (si sa il domicilio, non dove investe), segnalata come italiana.
PENS_AS = {"gestore": "Fondo Perseo Sirio", "geografia": "Fondo pensione (Italia)"}


def pension_mix() -> dict[str, float]:
    mix = dict(PENSION_MIX)
    if ISSUER_RECAP.exists():
        raw = (yaml.safe_load(ISSUER_RECAP.read_text(encoding="utf-8")) or {}).get("fondo_pensione") or {}
        if raw:
            mix = {k: float(raw.get(k, 0)) for k in ("azioni", "obbligazioni")}
    tot = sum(mix.values()) or 1.0
    return {k: v / tot for k, v in mix.items()}


def exposure(pp: PPData, vals: pd.DataFrame, cash: pd.Series, dim: str, pension: pd.Series | None = None,
             split_pension: bool = False) -> pd.DataFrame:
    """Euro per etichetta nel tempo (righe = giorni). Liquidità e fondo pensione sono etichette a sé; con `split_pension`
    il fondo pensione è ripartito secondo il suo profilo (70/30) nelle etichette azioni/obbligazioni (solo classe ed emittente)."""
    W = weights(pp, dim, vals.columns)
    e = vals.fillna(0.0).to_numpy() @ W.to_numpy()
    out = pd.DataFrame(e, index=vals.index, columns=W.columns)
    out[CASH] = (out[CASH] if CASH in out else 0.0) + cash.reindex(vals.index).clip(lower=0)
    if pension is not None:
        pen = pension.reindex(vals.index).fillna(0.0)
        if split_pension and dim in PENSION_LABELS:
            for k, w in pension_mix().items():
                lab = PENSION_LABELS[dim][k]
                out[lab] = (out[lab] if lab in out else 0.0) + pen * w
        else:
            lab = PENS_AS.get(dim, PENS)
            out[lab] = (out[lab] if lab in out else 0.0) + pen
    out = out.loc[:, (out.abs() > 1e-6).any()]
    order = out.iloc[-1].sort_values(ascending=False).index
    return out[order]


def order_labels(dim: str, cols) -> list[str]:
    if dim == "rischio":
        num = sorted((c for c in cols if c.isdigit()), key=int)
        return num + [c for c in cols if not c.isdigit()]
    return list(cols)


def avg_risk(expo_risk: pd.DataFrame) -> pd.Series:
    """Rischio medio ponderato (scala 1-7 di PP) sulla parte investita classificata, esclusa la liquidità."""
    num = [c for c in expo_risk.columns if str(c).isdigit()]
    if not num:
        return pd.Series(dtype=float)
    w = expo_risk[num]
    return (w * [int(c) for c in num]).sum(axis=1) / w.sum(axis=1).where(w.sum(axis=1) > 0)


# ---------------------------------------------------------------- periodo di analisi

DEFAULT_START = "2022-01-01"     # Paolo usa PP in modo affidabile dal 2022: i dati precedenti non sono considerati


def start_date() -> pd.Timestamp:
    """Inizio dell'analisi: `inizio` in recap.yaml (es. 2022-01-01), altrimenti 2022-01-01. `inizio: null` = tutta la storia."""
    raw = {}
    if ISSUER_RECAP.exists():
        raw = yaml.safe_load(ISSUER_RECAP.read_text(encoding="utf-8")) or {}
    v = raw["inizio"] if "inizio" in raw else DEFAULT_START
    return pd.Timestamp(v) if v else pd.Timestamp.min


def restrict(ts: pd.DataFrame, start: pd.Timestamp) -> pd.DataFrame:
    """Serie dal giorno `start`: il valore di quel giorno è il capitale iniziale (versato parte da lì) e l'indice TWR riparte da 100."""
    out = ts[ts.index >= start].copy()
    if out.empty or start <= ts.index[0]:
        return out if len(out) else ts
    out["versato"] = out["versato"] - out["versato"].iloc[0] + out["valore"].iloc[0]
    out["indice_twr"] = (1 + out["ritorno"].iloc[1:].reindex(out.index).fillna(0.0)).cumprod() * 100
    return out


# ---------------------------------------------------------------- rendimento e rischio

def perf_summary(ts: pd.DataFrame) -> dict:
    """Metriche del portafoglio dal rendimento ponderato nel tempo (TWR, esclude l'effetto dei versamenti).
    Parte dal giorno in cui il valore supera 5.000 €, per non misurare i primi acquisti isolati."""
    start = ts.index[ts["valore"] > 5000][0]
    tw = ts.loc[start:, "indice_twr"]
    tw = tw / tw.iloc[0] * 100
    wk = tw.resample("W-FRI").last().dropna()
    r = np.log(wk).diff().dropna()
    yrs = (tw.index[-1] - tw.index[0]).days / 365.25
    dd = tw / tw.cummax() - 1

    def trailing(days):
        d = tw.index[-1] - pd.Timedelta(days=days)
        s = tw[tw.index >= d]
        return float(s.iloc[-1] / s.iloc[0] - 1) if len(s) > 20 and (tw.index[0] <= d) else None

    return {"start": start, "years": yrs, "twr": tw, "dd": dd, "total": float(tw.iloc[-1] / 100 - 1),
            "cagr": float((tw.iloc[-1] / 100) ** (1 / yrs) - 1) if yrs > 0.5 else None,
            "vol": float(r.std() * np.sqrt(52)) if len(r) > 10 else None,
            "vol_roll": (r.rolling(26).std() * np.sqrt(52)).dropna(),
            "maxdd": float(dd.min()), "dd_now": float(dd.iloc[-1]), "r1y": trailing(365), "r3y": trailing(3 * 365)}


def yearly_table(pp: PPData, ts: pd.DataFrame) -> pd.DataFrame:
    """Per anno: valore a fine anno, versato netto, plusvalenza (variazione di valore − versato), rendimento TWR, incassi, imposte."""
    c = pp.cash
    rows = []
    for y in sorted(ts.index.year.unique()):
        s = ts[ts.index.year == y]
        prev = ts[ts.index.year < y]
        v0 = float(prev["valore"].iloc[-1]) if len(prev) else float(s["valore"].iloc[0])      # primo anno: capitale iniziale
        flows = float(s["versato"].iloc[-1] - (prev["versato"].iloc[-1] if len(prev) else s["versato"].iloc[0]))
        v1 = float(s["valore"].iloc[-1])
        cy = c[(c["date"].dt.year == y) & (c["date"] >= ts.index[0])]
        rows.append({"anno": y, "valore": v1, "versato": flows, "plusvalenza": v1 - v0 - flows,
                     "twr": float((1 + s["ritorno"]).prod() - 1) if v0 > 5000 else np.nan,
                     "incassi": float(cy[cy["type"].isin(["DIVIDENDS", "INTEREST"])]["amount"].sum()),
                     "imposte": float(-cy[cy["type"] == "TAXES"]["amount"].sum())})
    return pd.DataFrame(rows).set_index("anno")


def concentration(values: pd.Series) -> dict:
    """Concentrazione sulle posizioni (esclusa la liquidità): primo, primi 5 e numero effettivo di posizioni (1/Σw²)."""
    w = (values / values.sum()).sort_values(ascending=False)
    return {"top1": float(w.iloc[0]), "top5": float(w.iloc[:5].sum()), "n": len(w), "n_eff": float(1 / (w ** 2).sum())}


def project(value: float, monthly: float, annual_rate: float, years: int) -> pd.Series:
    """Scenario: valore a fine mese con versamento mensile costante e rendimento annuo costante (nessuna previsione)."""
    m = (1 + annual_rate) ** (1 / 12) - 1
    v, out = value, [value]
    for _ in range(years * 12):
        v = v * (1 + m) + monthly
        out.append(v)
    return pd.Series(out, index=pd.date_range(pd.Timestamp.today().normalize(), periods=len(out), freq="MS"))


def window_averages(ts: pd.DataFrame, twr: pd.Series, years: int | None, start: pd.Timestamp) -> tuple[float | None, float, float] | None:
    """Medie storiche su una finestra: (rendimento annuo TWR, versamento netto mensile, anni effettivi). `years` None = tutta la storia utile
    (da `start`). None se la storia non copre la finestra richiesta."""
    end = ts.index[-1]
    t0 = start if years is None else end - pd.DateOffset(years=years)
    if t0 < start - pd.Timedelta(days=7):
        return None
    yrs = (end - t0).days / 365.25
    if yrs < 0.5:
        return None
    a = twr.loc[:t0]
    base = float(a.iloc[-1]) if len(a) else float(twr.iloc[0])
    cagr = float((float(twr.iloc[-1]) / base) ** (1 / yrs) - 1)
    ref = ts.loc[ts.index <= t0, "versato"]
    flow = float(ts["versato"].iloc[-1] - (ref.iloc[-1] if len(ref) else ts["versato"].iloc[0]))
    return cagr, flow / (12 * yrs), yrs


def avg_monthly_contribution_since(ts: pd.DataFrame, start: pd.Timestamp) -> float:
    """Versamento netto medio al mese su tutta la storia utile (da `start`, il giorno in cui il valore supera i 5.000 €, come il TWR)."""
    ref = ts.loc[ts.index <= start, "versato"]
    months = (ts.index[-1] - start).days / 30.4375
    return float((ts["versato"].iloc[-1] - (ref.iloc[-1] if len(ref) else ts["versato"].iloc[0])) / months) if months >= 1 else 0.0


def avg_monthly_contribution(ts: pd.DataFrame, months: int = 12) -> float:
    last = ts["versato"].iloc[-1]
    d = ts.index[-1] - pd.DateOffset(months=months)
    ref = ts.loc[ts.index <= d, "versato"]
    return float((last - (ref.iloc[-1] if len(ref) else 0.0)) / months)
