"""«Possibili interventi»: esercizio matematico sul portafoglio reale (Portfolio Performance), sui dati storici.

Dato un corridoio scelto da Paolo (quota azionaria, esposizione al Nasdaq-100 come proxy dell'onda AI, quota non ESG, tetto per posizione,
rotazione massima), cerca i pesi che minimizzano una combinazione di rischio (varianza) e sovrapposizione (correlazione tra i titoli)
restando il più vicino possibile al portafoglio attuale. Non usa rendimenti attesi (inaffidabili): i profili sono vincoli, non previsioni.
NON è consulenza finanziaria: usa correlazioni passate, ignora costi e tasse. Niente rete: legge solo i dati già in PP.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field, replace


import numpy as np
import pandas as pd
from scipy.optimize import linprog, minimize

from . import etfinfo
from . import stats as S
from .config import DATA
from .ppdata import PPData, total_series, values_by_security

CASH_KEY = "CASH"
KLASS = ("azioni", "obbligazioni", "monetario", "altro")
KIND_KLASS = {"Azione": "azioni", "Obbligazione": "obbligazioni", "Monetari": "monetario", "Materie Prime": "altro", "Liquidità": "monetario"}
ESG_OK, ESG_NO, ESG_NEUTRAL, ESG_UNK = "ok", "no", "neutro", "non valutato"
MIN_WEEKS = 52


@dataclass
class Universe:
    meta: pd.DataFrame            # indice chiave: name, azioni/obbligazioni/monetario/altro (quote 0..1), esg, srri, value, held, kind
    ret: pd.DataFrame             # rendimenti logaritmici settimanali (colonne = chiavi), buchi riempiti con la media della classe
    cov: pd.DataFrame             # covarianza annualizzata (resa semidefinita positiva)
    corr: pd.DataFrame
    beta_nq: pd.Series            # sensibilità al Nasdaq-100 (proxy dell'onda AI)
    beta_mkt: pd.Series           # sensibilità alle azioni mondiali
    filled: list[str] = field(default_factory=list)   # titoli con storia breve (rendimenti completati)
    nq_name: str | None = None
    mkt_name: str | None = None
    fx: pd.Series | None = None   # rendimento settimanale del dollaro in euro (EUR/USD invertito); None se non disponibile

    @property
    def w0(self) -> pd.Series:
        v = self.meta["value"]
        return v / v.sum()

    @property
    def ter(self) -> pd.Series:
        """Costo annuo di ogni posizione (frazione); NaN (non noto) conta 0."""
        return (self.meta["ter"] if "ter" in self.meta else pd.Series(0.0, index=self.meta.index)).fillna(0.0)

    @property
    def ter_missing(self) -> list[str]:
        if "ter" not in self.meta:
            return []
        m = self.meta
        return [n for n, t, w in zip(m["name"], m["ter"], self.w0) if t != t and w >= 0.005]

    @property
    def total(self) -> float:
        return float(self.meta["value"].sum())


def _kind_top(path: tuple[str, ...]) -> str | None:
    p = [x for x in path if x != "Investito"]
    return p[0] if p else None


def _kind_mix(pp: PPData, uid: str) -> dict[str, float]:
    mix: dict[str, float] = {}
    for path, w in pp.taxonomies.get("Kind", {}).get(uid, []):
        k = KIND_KLASS.get(_kind_top(path) or "")
        if k:
            mix[k] = mix.get(k, 0.0) + w
    tot = sum(mix.values())
    return {k: v / tot for k, v in mix.items()} if tot else {}


SECTOR_RE = re.compile(r"\butil|energy|enrg|oil|gas\b|health|pharma|biotech|tech\b|technolog|semicond|financ|bank|insurance|consumer|staples|"
                       r"discretionary|industrial|materials|mining|real estate|reit|telecom|communication|infrastructure|robot|water|clean|"
                       r"new energy|defen[cs]e|gold miners", re.I)
"""ETF settoriali o tematici (nome): in portafoglio possono restare o scendere, ma di default non aumentano: il calcolo, che guarda solo il passato,
li preferirebbe perché oggi poco correlati con il mercato (es. utilities), e sono scommesse concentrate."""


def is_usd_bond(name: str, bond_share: float) -> bool:
    """Obbligazioni denominate in dollari e non coperte dal cambio (nome con «$» o «USD», senza «hedged»): rischio di cambio puro."""
    n = str(name).lower()
    return bond_share >= 0.5 and ("$" in n or re.search(r"\busd\b", n) is not None) and "hedge" not in n and "eur h" not in n


def narrow_mask(U: "Universe") -> np.ndarray:
    """True per le posizioni «strette»: azioni singole e ETF settoriali/tematici (non la liquidità)."""
    m = U.meta
    stock = m["stock"].fillna(False).astype(bool).to_numpy() if "stock" in m else np.zeros(len(m), bool)
    sect = np.array([bool(SECTOR_RE.search(str(n))) and k != CASH_KEY for k, n in zip(m.index, m["name"])])
    return stock | sect


COMMODITY_RE = re.compile(r"commodit|energy|oil|crude|petrol|gas\b|materie prime", re.I)


def _esg(pp: PPData, uid: str) -> str:
    asg = pp.taxonomies.get("Sustainability", {}).get(uid, [])
    top = asg[0][0][0] if asg and asg[0][0] else ""
    if top in ("A", "B"):
        return ESG_OK
    if top == "C":
        return ESG_NO
    if top in ("Bond", "ETC"):
        # indici di materie prime/energia: includono petrolio e gas (non «fossil free») e non hanno etichetta SFDR → non valutato, non aumenta
        if top == "ETC" and COMMODITY_RE.search(str(pp.securities.loc[uid, "name"])):
            return ESG_UNK
        return ESG_NEUTRAL
    return ESG_UNK


def _srri(pp: PPData, uid: str) -> float | None:
    asg = pp.taxonomies.get("Rischio", {}).get(uid, [])
    try:
        return float(asg[0][0][0]) if asg else None
    except (ValueError, IndexError):
        return None


COSTI_FILE = DATA / "costi.yaml"          # {ISIN: costo annuo %} per i titoli senza TER su justETF (es. fondi comuni)


def _ter_overrides() -> dict[str, float]:
    import yaml
    try:
        d = yaml.safe_load(COSTI_FILE.read_text()) if COSTI_FILE.exists() else {}
    except Exception:
        d = {}
    return {str(k).upper(): float(v) for k, v in (d or {}).items()}


def _ter(isin: str, name: str, stock: bool, tipo: str, overrides: dict[str, float]) -> float:
    """Costo annuo corrente in frazione (0,0019 = 0,19%). NaN se non noto. Liquidità, BTP e azioni singole: 0 (nessun costo di gestione)."""
    if tipo == "liquidità" or stock or name.upper().startswith(("B.T.P", "BTP", "CCT")):
        return 0.0
    if isin and isin.upper() in overrides:
        return overrides[isin.upper()] / 100
    t = etfinfo.get(isin, fetch=True).get("ter") if isin else None
    return t / 100 if t is not None else float("nan")


def _psd(c: np.ndarray, floor: float = 1e-10) -> np.ndarray:
    w, v = np.linalg.eigh((c + c.T) / 2)
    return (v * np.clip(w, floor, None)) @ v.T


def _usd_returns(idx: pd.DatetimeIndex) -> pd.Series | None:
    """Rendimento settimanale del dollaro misurato in euro (+ = dollaro più forte). Da Yahoo (EURUSD=X, in cache); None se non disponibile."""
    try:
        from .prices import yahoo_prices
        fx = yahoo_prices("EURUSD=X")
        r = -S.weekly_returns(fx)                      # EUR/USD sale = dollaro più debole
        r = r.reindex(idx)
        return r if r.notna().mean() >= 0.9 else None
    except Exception:
        return None


def is_etfplus(ticker: str | None) -> bool:
    """Quotato su Borsa Italiana (ETFplus): ticker Yahoo con suffisso «.MI»."""
    return str(ticker or "").strip().upper().endswith(".MI")


def build_universe(pp: PPData, weeks: int = 156, max_age_days: int = 10, external=(), etfplus: bool = True) -> Universe:
    """Titoli in portafoglio (esclusi il fondo pensione) + liquidità + candidati: ETF/fondi con prezzi aggiornati e almeno un anno di storia."""
    ts = total_series(pp)
    vals = values_by_security(pp)
    last = vals.iloc[-1]
    today = vals.index[-1]
    rows, rets = [], {}
    for uid, r in pp.securities.iterrows():
        pr = pp.prices.get(uid)
        if pr is None:
            continue
        paths = [p for p, _ in pp.taxonomies.get("Kind", {}).get(uid, [])]
        mix = _kind_mix(pp, uid)
        if any(_kind_top(p) == "Fondo Pensione" for p in paths) or not mix:
            continue
        value = float(last.get(uid, 0.0))
        held = value > 1.0
        single_stock = any(len(p) > 1 and p[-1] == "Milano" for p in paths)
        fresh = (today - pr.index[-1]).days <= max_age_days
        if not held and (single_stock or not fresh):
            continue
        ref = False
        if not held and etfplus and not is_etfplus(r["ticker"]):
            # candidati: solo quotati su Borsa Italiana (ETFplus, ticker Yahoo «.MI»). Fanno eccezione i riferimenti degli scenari macro
            # (es. governativi euro 3-5a): restano nell'universo solo come fattori, mai come strumenti acquistabili (senza di loro gli scenari si spengono)
            if not any(all(t in r["name"].lower() for t in pats) for pats in PROXY_MATCH.values()):
                continue
            ref = True
        wr = S.weekly_returns(pr).iloc[-weeks:]
        snap_held = held and getattr(pp, "snapshot", False)     # elenco titoli del broker: un titolo senza storia (BTP, ETF senza ticker) resta nell'universo con i rendimenti medi dei simili
        if len(wr) < (8 if held else MIN_WEEKS) and not snap_held:          # i titoli già in portafoglio contano sempre (anche se recenti)
            continue
        rets[uid] = wr
        rows.append({"key": uid, "name": r["name"].strip(), "isin": r["isin"], **{k: mix.get(k, 0.0) for k in KLASS},
                     "esg": _esg(pp, uid), "srri": _srri(pp, uid), "value": value if held else 0.0, "held": held,
                     "tipo": "titolo" if held else ("riferimento" if ref else "candidato"), "stock": single_stock})
    for e in external:                                   # ETF verificati fuori da PP (corrtool.external): già filtrati per SFDR e storia
        wr = S.weekly_returns(e.prices).iloc[-weeks:]
        key = "ext:" + e.isin
        rets[key] = wr
        rows.append({"key": key, "name": e.name + " (fuori PP)", "isin": e.isin, **{k: 1.0 if k == e.klass else 0.0 for k in KLASS},
                     "esg": ESG_OK, "srri": e.srri, "value": 0.0, "held": False, "tipo": "esterno", "tema": e.tema, "nota": e.note})
    liq = max(float(ts["liquidita"].iloc[-1]), 0.0)
    rows.append({"key": CASH_KEY, "name": "Liquidità", "isin": "", "azioni": 0.0, "obbligazioni": 0.0, "monetario": 1.0, "altro": 0.0,
                 "esg": ESG_NEUTRAL, "srri": 1.0, "value": liq, "held": True, "tipo": "liquidità"})
    meta = pd.DataFrame(rows).set_index("key")
    ov = _ter_overrides()
    meta["ter"] = [_ter(r.isin, r.name, bool(getattr(r, "stock", False)), r.tipo, ov) for r in meta.itertuples()]
    # asse dei tempi comune: le ultime `weeks` settimane (venerdì) fino all'ultima disponibile
    end = max(r.index[-1] for r in rets.values() if len(r))
    idx = pd.date_range(end=end, periods=weeks, freq="W-FRI")
    R = pd.DataFrame({k: r.reindex(idx) for k, r in rets.items()})
    filled = []
    proxy_keys = {k for k, r in rets.items() if len(r) == 0}
    dom = meta[list(KLASS)].idxmax(axis=1)
    full = [c for c in R.columns if R[c].notna().mean() >= 0.95]
    for c in R.columns:
        first = R[c].first_valid_index()
        head = R[c].loc[:first].iloc[:-1].index if first is not None else R.index
        if len(head) > 0.05 * len(idx):                    # storia corta: rendimenti iniziali = media dei titoli simili
            peers = [p for p in full if dom[p] == dom[c] and p != c] or full
            R.loc[head, c] = R.loc[head, peers].mean(axis=1)
            filled.append(meta.loc[c, "name"])
        R[c] = R[c].fillna(0.0)                              # prezzi non aggiornati (es. BTP a fine mese): rendimento nullo
    R[CASH_KEY] = 0.0
    nq = next((k for k in R.columns if "nasdaq" in str(meta.loc[k, "name"]).lower()), None)
    mk = next((k for k in R.columns if "acwi" in str(meta.loc[k, "name"]).lower() and "social" in str(meta.loc[k, "name"]).lower()), None)
    ann = _psd(R.cov().to_numpy() * 52)
    sd = np.sqrt(np.diag(ann))
    cov = pd.DataFrame(ann, index=R.columns, columns=R.columns)
    cm = ann / np.outer(np.where(sd > 0, sd, 1), np.where(sd > 0, sd, 1))
    np.fill_diagonal(cm, 1.0)
    corr = pd.DataFrame(cm, index=R.columns, columns=R.columns)
    def betas(k):
        if k is None:
            return pd.Series(0.0, index=R.columns)
        return pd.Series({c: float(np.cov(R[c], R[k])[0, 1] / np.var(R[k], ddof=1)) if R[c].std() > 0 else 0.0 for c in R.columns})
    meta = meta.loc[R.columns]
    meta["proxy"] = [k in proxy_keys for k in meta.index]    # nessuna storia vera: rendimenti presi dai simili, vale solo per volatilità e scenari
    meta["usd"] = [is_usd_bond(n, b) for n, b in zip(meta["name"], meta["obbligazioni"])]
    return Universe(meta, R, cov, corr, betas(nq), betas(mk), filled, meta.loc[nq, "name"] if nq else None, meta.loc[mk, "name"] if mk else None,
                    _usd_returns(R.index))


# ---------------------------------------------------------------- metriche

def _proxy(U: Universe) -> np.ndarray:
    return U.meta["proxy"].fillna(False).astype(bool).to_numpy() if "proxy" in U.meta else np.zeros(len(U.meta), bool)


def metrics(U: Universe, w: pd.Series) -> dict:
    w = w.reindex(U.meta.index).fillna(0.0)
    wv = w.to_numpy()
    var = float(wv @ U.cov.to_numpy() @ wv)
    risky = U.meta.index != CASH_KEY
    wr = w[risky]
    ovl = risky & ~_proxy(U)                                  # la sovrapposizione non conta i titoli senza storia vera (correlazioni inventate)
    wo = w[ovl]
    off = float(wo.to_numpy() @ U.corr.loc[ovl, ovl].to_numpy() @ wo.to_numpy() - (wo ** 2).sum())
    den = float(wo.sum() ** 2 - (wo ** 2).sum())
    sr = U.meta["srri"]
    ok = sr.notna() & risky
    port_r = (U.ret * w).sum(axis=1)
    curve = np.exp(port_r.cumsum())
    esg = U.meta["esg"]
    out = {"vol": float(np.sqrt(var)), "overlap": off / den if den > 0 else 0.0,
           "n_eff": float(1 / (wr ** 2).sum()) if (wr ** 2).sum() > 0 else 0.0,
           "srri": float((w[ok] * sr[ok]).sum() / w[ok].sum()) if w[ok].sum() > 0 else None,
           "beta_nq": float((w * U.beta_nq).sum()), "beta_mkt": float((w * U.beta_mkt).sum()),
           "maxdd": float((curve / curve.cummax() - 1).min()),
           "ret_ann": float(port_r.mean() * 52), "weeks": len(port_r),
           "cash": float(w.get(CASH_KEY, 0.0)), "ter": float((w * U.ter.reindex(w.index).fillna(0.0)).sum()),
           "esg_no": float(w[esg == ESG_NO].sum()), "esg_unk": float(w[esg == ESG_UNK].sum()), "esg_ok": float(w[esg == ESG_OK].sum())}
    for k in KLASS:
        out[k] = float((w * U.meta[k]).sum())
    out["stress_nq"] = -0.30 * out["beta_nq"]
    out["stress_mkt"] = -0.20 * out["beta_mkt"]
    return out


def duplicates(U: Universe, w: pd.Series, threshold: float = 0.8, min_w: float = 0.01) -> pd.DataFrame:
    """Coppie di posizioni (peso >= min_w) con correlazione >= soglia; `da_rivedere` = la più piccola, `quota` = il suo peso (la parte doppia)."""
    px = U.meta["proxy"] if "proxy" in U.meta else pd.Series(False, index=U.meta.index)
    keys = [k for k in w.index if k != CASH_KEY and w[k] >= min_w and not px.get(k, False)]
    rows = []
    for i, a in enumerate(keys):
        for b in keys[i + 1:]:
            r = float(U.corr.loc[a, b])
            if r >= threshold:
                small = a if w[a] <= w[b] else b
                rows.append({"a": U.meta.loc[a, "name"], "b": U.meta.loc[b, "name"], "corr": r,
                             "da_rivedere": U.meta.loc[small, "name"], "quota": float(min(w[a], w[b]))})
    return pd.DataFrame(rows, columns=["a", "b", "corr", "da_rivedere", "quota"]).sort_values("corr", ascending=False)


def top_pairs(U: Universe, w: pd.Series, n: int = 5, min_w: float = 0.02) -> pd.DataFrame:
    """Le coppie più correlate tra le posizioni con peso almeno `min_w`."""
    px = U.meta["proxy"] if "proxy" in U.meta else pd.Series(False, index=U.meta.index)
    keys = [k for k in w.index if k != CASH_KEY and w[k] >= min_w and not px.get(k, False)]
    rows = []
    for i, a in enumerate(keys):
        for b in keys[i + 1:]:
            rows.append({"a": U.meta.loc[a, "name"], "b": U.meta.loc[b, "name"], "corr": float(U.corr.loc[a, b]), "peso": float(w[a] + w[b])})
    return pd.DataFrame(rows).sort_values("corr", ascending=False).head(n) if rows else pd.DataFrame(columns=["a", "b", "corr", "peso"])


# ---------------------------------------------------------------- ottimizzazione

@dataclass
class Params:
    equity: tuple[float, float] = (0.0, 1.0)       # quota azionaria ammessa (0..1)
    max_weight: float = 0.25                        # tetto per posizione (esclusa la liquidità)
    monetary: tuple[float, float] = (0.0, 1.0)      # quota ammessa di liquidità + monetario
    turnover: float = 0.30                          # rotazione massima: somma dei |Δpeso|
    risk_vs_overlap: float = 0.5                    # 0 = conta solo il rischio, 1 = conta solo la sovrapposizione
    nq_cap: float | None = None                     # tetto alla sensibilità al Nasdaq-100 del portafoglio
    nq_floor: float | None = None                   # minimo (per non scendere sotto l'esposizione scelta all'onda AI)
    scen_weight: float = 0.5                        # peso del costo «scenari macro» nella funzione obiettivo (0 = ignorati)
    scen_probs: dict | None = None                  # probabilità per scenario (nome → peso); None = DEFAULT_PROBS
    proxies: dict | None = None                     # per i test: riferimenti dei fattori
    esg_no_cap: float = 0.0                         # quota massima di titoli non ESG
    esg_unk_cap: float | None = None                # quota massima di titoli non valutati (None = quella attuale)
    locked: tuple[str, ...] = ()                    # chiavi da non vendere: il peso non scende sotto quello attuale (può salire)
    candidates: tuple[str, ...] | None = None       # candidati ammessi (None = tutti)
    min_trade: float = 0.005                        # variazioni più piccole non si fanno
    pair_threshold: float = 0.8                     # due posizioni con correlazione >= soglia sono «lo stesso titolo» (come in «Candidati da rivedere»)
    pair_weight: float = 60.0                       # peso della penalità sui doppioni (0 = disattivata)
    cash_drag: float = 0.05                         # peso della liquidità ferma sul conto (non rende, XEON ≈ 2% l'anno): sempre meglio spenderla o metterla in monetario che vendere il monetario
    min_eur: float = 2000.0                         # minimo in euro per ogni operazione e per ogni posizione detenuta (0 = nessun minimo)
    ter_cap: float | None = None                    # tetto al costo annuo (TER) del portafoglio, frazione (None = nessuno)
    cost_weight: float = 0.18                       # quanto contano i costi (TER e operazioni) nella funzione obiettivo
    nobuy: tuple[str, ...] = ()                     # chiavi non acquistabili (es. BTP Premio non più sul mercato): il peso non supera quello attuale
    usd_cap: float | None = 0.10                    # tetto alla quota in obbligazioni in dollari non coperte (chi è già sopra non è costretto a scendere)
    max_increase: float | None = None               # aumento massimo di peso per singola posizione (nuovi acquisti: peso massimo), liquidità esclusa
    narrow_cap: float = 0.05                        # tetto per ogni azione singola o ETF settoriale/tematico (anche nuovo); chi è già sopra non è costretto a scendere
    grow_narrow: bool = False                       # True = anche azioni singole ed ETF settoriali/tematici già in portafoglio possono aumentare
    trade_cost: float = 0.0019                      # costo di ogni euro negoziato (spread + commissioni), frazione


@dataclass
class Result:
    ok: bool
    message: str
    w: pd.Series
    before: dict
    after: dict
    trades: pd.DataFrame


def _system(U: Universe, P: Params, fixed: dict[str, float] | None = None):
    """Vincoli lineari in x = [w, u, v] (w = pesi, u/v = parti positiva e negativa di w − w0): (A_eq, b_eq, A_ub, b_ub, bounds)."""
    idx = U.meta.index
    N = len(idx)
    w0 = U.w0.to_numpy()
    held = U.meta["held"].to_numpy()
    allowed = np.ones(N, bool)
    if P.candidates is not None:
        allowed = held | np.array([k in P.candidates for k in idx])
    allowed &= (U.meta["tipo"] != "riferimento").to_numpy() | held         # i riferimenti degli scenari non sono acquistabili
    bounds = []
    narrow = narrow_mask(U)
    mon_pos = (U.meta["monetario"].to_numpy() > 0.5) & (np.array([k != CASH_KEY for k in idx]))
    keep_mm = bool(mon_pos.any()) and float(w0[mon_pos].sum()) <= P.monetary[1] + 1e-9     # il monetario rende, la liquidità no: se il tetto lo consente non si vende per tenere liquidità
    for i, k in enumerate(idx):
        lo, hi = 0.0, 1.0 if k == CASH_KEY else P.max_weight
        hi = max(hi, w0[i])              # una posizione già sopra il tetto non è costretta a scendere: non può solo crescere
        if narrow[i] and held[i] and not P.grow_narrow:
            hi = w0[i]                   # azioni singole e ETF settoriali già detenuti: possono scendere, non salire
        elif narrow[i]:
            hi = min(hi, max(P.narrow_cap, w0[i]))   # tetto 5% (default) per le scommesse settoriali
        if k in P.nobuy:
            hi = min(hi, w0[i])
        if P.max_increase is not None and k != CASH_KEY:
            hi = min(hi, max(w0[i] + P.max_increase, w0[i]))
        if not allowed[i]:
            hi = 0.0
        if k in P.nobuy:
            hi = w0[i]                   # non acquistabile: può restare o scendere, mai salire
        if keep_mm and mon_pos[i]:
            lo = w0[i]
        if fixed and k in fixed:
            lo = hi = fixed[k]
        elif k in P.locked:
            lo = w0[i]                   # «da non vendere» non vuol dire «da non comprare»: il peso può solo salire
        bounds.append((lo, max(hi, lo)))
    bounds += [(0, 1)] * (2 * N)
    Z, I = np.zeros((N, N)), np.eye(N)
    A_eq = np.vstack([np.concatenate([np.ones(N), np.zeros(2 * N)]), np.hstack([I, -I, I])])
    b_eq = np.concatenate([[1.0], w0])
    rows, rhs = [], []

    def le(vec, bound):                 # vec · w <= bound
        rows.append(np.concatenate([vec, np.zeros(2 * N)]))
        rhs.append(bound)

    rows.append(np.concatenate([np.zeros(N), np.ones(2 * N)]))
    rhs.append(P.turnover)
    A, M = U.meta["azioni"].to_numpy(), U.meta["monetario"].to_numpy()
    le(-A, -P.equity[0]); le(A, P.equity[1])
    le(-M, -P.monetary[0]); le(M, P.monetary[1])
    esg = U.meta["esg"].to_numpy()
    le((esg == ESG_NO).astype(float), P.esg_no_cap)
    cap_unk = float(w0[esg == ESG_UNK].sum()) if P.esg_unk_cap is None else P.esg_unk_cap
    le((esg == ESG_UNK).astype(float), cap_unk)
    if P.nq_cap is not None:
        le(U.beta_nq.reindex(idx).to_numpy(), P.nq_cap)
    if P.nq_floor is not None:
        le(-U.beta_nq.reindex(idx).to_numpy(), -P.nq_floor)
    if P.ter_cap is not None:
        le(U.ter.reindex(idx).to_numpy(), P.ter_cap)
    if P.usd_cap is not None and "usd" in U.meta:
        usd = U.meta["usd"].to_numpy(float)
        if usd.any():
            le(usd, max(P.usd_cap, float(w0 @ usd)))
    return A_eq, b_eq, np.array(rows), np.array(rhs), bounds, N, w0


def _solve(U: Universe, P: Params, fixed: dict[str, float] | None = None):
    A_eq, b_eq, A_ub, b_ub, bounds, N, w0 = _system(U, P, fixed)
    # 1) esiste un portafoglio che rispetta tutti i vincoli? (programma lineare: rotazione minima)
    lp = linprog(np.concatenate([np.zeros(N), np.ones(2 * N)]), A_ub=A_ub, b_ub=b_ub, A_eq=A_eq, b_eq=b_eq, bounds=bounds, method="highs")
    if lp.status != 0:
        return None, N
    cov, corr = U.cov.to_numpy(), U.corr.to_numpy()
    risky = np.array([k != CASH_KEY for k in U.meta.index])
    ovl = risky & ~_proxy(U)
    var0 = max(float(w0 @ cov @ w0), 1e-8)
    R0 = corr * np.outer(ovl, ovl)
    np.fill_diagonal(R0, 0.0)
    t = P.risk_vs_overlap
    rk = ovl.astype(float)
    S, pr = scenario_matrix(U, P)                              # (scenari × posizioni), probabilità normalizzate; None senza fattori
    sig = P.scen_weight if S is not None else 0.0
    scen0 = max(_shortfall(S, pr, w0), 1e-6) if S is not None else 1.0
    ter = U.ter.reindex(U.meta.index).to_numpy()
    is_cash = np.array([k == CASH_KEY for k in U.meta.index], float)
    # penalità graduata: cresce con quanto la correlazione supera la soglia (0 alla soglia, 1 a correlazione 1), così una posizione-cardine
    # moderatamente correlata con molte altre non viene smantellata
    Dup = (np.clip((corr - P.pair_threshold) / max(1 - P.pair_threshold, 1e-6), 0, 1) * ~np.eye(N, dtype=bool) * np.outer(ovl, ovl)) if P.pair_weight > 0 else np.zeros((N, N))

    def overlap(w):                       # correlazione media (pesata) tra coppie di posizioni rischiose, come in `metrics`
        s = w @ rk
        return float(w @ R0 @ w) / max(s * s - float((w * rk) @ (w * rk)), 1e-6)

    def f(x):
        w = x[:N]
        d = w - w0
        base = (1 - t) * (w @ cov @ w) / var0 + t * overlap(w)
        sc = _shortfall(S, pr, w) / scen0 if sig > 0 else 0.0
        # costi: TER annuo (0,19% → 0,19) + costo delle operazioni (Σ|Δ| × costo per euro negoziato, in unità di 0,1%) ; u+v = |Δ| all'ottimo
        cost = 100.0 * float(ter @ w) + 3.0 * float(x[N:].sum()) * (P.trade_cost / 0.001)
        # parte «doppia» di ogni coppia sopra soglia ≈ min(w_i, w_j) (versione liscia w_i·w_j/(w_i+w_j)): si penalizza la posizione più piccola,
        # non quella più grande, così il titolo-cardine non viene smantellato solo perché assomiglia a molti altri
        dup = P.pair_weight * 0.5 * float((Dup * (np.outer(w, w) / (w[:, None] + w[None, :] + 1e-3))).sum())
        cost_ = dup + P.cost_weight * cost + 0.18 * 100.0 * P.cash_drag * float(w @ is_cash)         # la liquidità non rende: a parità di tutto si spende prima lei
        return (1 - sig) * base + sig * sc + cost_ + 2.0 * float(d @ d)       # ultimo termine: restare vicino all'attuale

    cons = [{"type": "eq", "fun": lambda x: A_eq @ x - b_eq, "jac": lambda x: A_eq},
            {"type": "ineq", "fun": lambda x: b_ub - A_ub @ x, "jac": lambda x: -A_ub}]
    # 2) minimizza rischio+sovrapposizione partendo da un punto ammissibile
    res = minimize(f, lp.x, method="SLSQP", bounds=bounds, constraints=cons, options={"maxiter": 500, "ftol": 1e-11})
    x = res.x if (res.success or (A_ub @ res.x <= b_ub + 1e-6).all()) else lp.x
    return x, N


def _diagnose(U: Universe, P: Params) -> str:
    """Spiega perché non c'è soluzione: prova ad allentare un vincolo alla volta (rotazione, tetto Nasdaq, posizioni bloccate)."""
    base = "I vincoli scelti sono incompatibili tra loro. "
    for label, changes in (("la rotazione massima", {"turnover": 2.0}),
                           ("il tetto sul Nasdaq-100", {"nq_cap": None}),
                           ("il blocco delle posizioni", {"locked": ()}),
                           ("la quota di liquidità e monetario", {"monetary": (0.0, 1.0)}),
                           ("il tetto per posizione", {"max_weight": 1.0})):
        P2 = replace(P, **changes)
        A_eq, b_eq, A_ub, b_ub, bounds, N, w0 = _system(U, P2)
        lp = linprog(np.concatenate([np.zeros(N), np.ones(2 * N)]), A_ub=A_ub, b_ub=b_ub, A_eq=A_eq, b_eq=b_eq, bounds=bounds, method="highs")
        if lp.status == 0:
            extra = f" Con questi vincoli servirebbe una rotazione di almeno {lp.fun:.0%}." if label == "la rotazione massima" else ""
            return base + f"Il vincolo che blocca è soprattutto: {label}.{extra}"
    return base + "Allarga la quota azionaria o il tetto sul Nasdaq-100."


def optimize(U: Universe, P: Params) -> Result:
    idx = U.meta.index
    w0 = U.w0
    before = metrics(U, w0)
    x, N = _solve(U, P)
    if x is None:
        return Result(False, _diagnose(U, P), w0, before, before, pd.DataFrame())
    w = pd.Series(np.clip(x[:N], 0, None), index=idx)
    # niente micro-operazioni e niente micro-posizioni: operazioni sotto min(%, euro) tornano al peso attuale;
    # una posizione che finirebbe sotto `min_eur` si chiude (o resta com'è se non la si sta aumentando) e si risolve con quei pesi fissi
    tot = float(U.total) if U.total else 0.0
    thr = max(P.min_trade, P.min_eur / tot if tot else 0.0)
    pos_min = P.min_eur / tot if tot else 0.0
    fixed: dict[str, float] = {}
    for _ in range(4):
        add = {}
        for k in idx:
            if k == CASH_KEY or k in fixed:
                continue
            d = w[k] - w0[k]
            if abs(d) < thr:
                add[k] = float(w0[k])
            elif k in P.locked:
                continue                                 # da non vendere: mai chiusa né ridotta, solo acquisti sopra il minimo
            elif 1e-4 < w[k] < pos_min:
                add[k] = 0.0 if w[k] < w0[k] or w0[k] < 1e-4 else float(w0[k])
        if not add:
            break
        fixed.update(add)
        x2, _ = _solve(U, P, fixed=fixed)
        if x2 is None:
            for k in add:
                fixed.pop(k)
            break
        w = pd.Series(np.clip(x2[:N], 0, None), index=idx)
    w[w < 1e-4] = 0.0
    w /= w.sum()
    after = metrics(U, w)
    tr = pd.DataFrame({"name": U.meta["name"], "tipo": U.meta["tipo"], "esg": U.meta["esg"], "peso_oggi": w0, "peso_nuovo": w,
                       "var_peso": w - w0, "valore_oggi": U.meta["value"], "var_euro": (w - w0) * U.total})
    tr = tr[(tr["peso_oggi"] > 0) | (tr["peso_nuovo"] > 0)].sort_values("peso_nuovo", ascending=False)
    tr.attrs["costo_operazioni"] = float(P.trade_cost * (w - w0).abs().sum() * U.total)       # euro: ogni euro venduto o comprato paga `trade_cost`
    return Result(True, "", w, before, after, tr)


# ---------------------------------------------------------------- scenari macro

# Shock di ogni fattore, in rendimento del suo proxy: ipotesi illustrative (non previsioni), modificabili qui.
# L'oro è salito molto negli ultimi anni: gli shock sono prudenti (mai un rifugio garantito; in crescita robusta scende), perché nel campione
# storico l'oro si è mosso con le azioni (beta > 0), non contro. `scenario_coherence` confronta gli shock con la storia.
# Fattori: mkt = azioni mondiali SRI, nq = Nasdaq-100 (onda AI), rates = governativi euro 3-5 anni (+ = tassi in calo),
# gold = oro, comm = materie prime, usd = dollaro contro euro (in crisi di solito si rafforza: aiuta i titoli in dollari per chi investe in euro).
FACTORS = ("mkt", "nq", "rates", "gold", "comm")
USD = "usd"                  # dollaro in euro (+ = dollaro più forte): fattore facoltativo, usato se il cambio è disponibile
PROXY_MATCH = {"mkt": ("acwi", "social"), "nq": ("nasdaq",), "rates": ("govt bond 3-5",), "gold": ("gold",), "comm": ("commodity",)}
SCENARIOS = {
    "Bolla AI che scoppia": ("Nasdaq-100 −30% e azioni mondiali −20% (il beta storico dell'ACWI sul Nasdaq è ~0,65), con parziale rifugio nei titoli di Stato (tassi giù) e dollaro più forte.",
                             dict(mkt=-0.20, nq=-0.30, rates=0.04, gold=0.0, comm=-0.05, usd=0.05)),
    "Recessione": ("Azioni giù, tassi in calo (BCE taglia), oro in lieve rialzo, materie prime giù.",
                   dict(mkt=-0.25, nq=-0.30, rates=0.05, gold=0.03, comm=-0.15, usd=0.04)),
    "Stagflazione e tassi su": ("Inflazione alta, tassi in rialzo: azioni e obbligazioni scendono insieme, materie prime su.",
                                dict(mkt=-0.15, nq=-0.20, rates=-0.08, gold=0.0, comm=0.15, usd=0.03)),
    "Disinflazione, tassi giù": ("Inflazione cala, tassi giù: bene obbligazioni e azioni, male materie prime.",
                                 dict(mkt=0.08, nq=0.10, rates=0.06, gold=0.02, comm=-0.08, usd=-0.03)),
    "Crescita robusta": ("Economia forte, azioni su, obbligazioni stabili.",
                         dict(mkt=0.15, nq=0.20, rates=-0.01, gold=-0.05, comm=0.05, usd=-0.02)),
}


def find_proxies(U: Universe) -> dict[str, str | None]:
    out = {}
    for f, pats in PROXY_MATCH.items():
        out[f] = next((k for k, n in U.meta["name"].items() if all(p in n.lower() for p in pats)), None)
    return out


def _factor_frame(U: Universe, px: dict[str, str | None]) -> pd.DataFrame:
    """Rendimenti settimanali dei fattori (nq = eccesso sul mercato; usd se disponibile)."""
    R = U.ret
    F = pd.DataFrame({"mkt": R[px["mkt"]], "nq": R[px["nq"]] - R[px["mkt"]], "rates": R[px["rates"]], "gold": R[px["gold"]],
                      "comm": R[px["comm"]]})
    if U.fx is not None:
        F[USD] = U.fx.reindex(R.index).fillna(0.0)
    return F


def _shock_vec(sh: dict, cols) -> np.ndarray:
    return np.array([sh["nq"] - sh["mkt"] if c == "nq" else sh.get(c, 0.0) for c in cols])


def factor_betas(U: Universe, proxies: dict[str, str | None] | None = None) -> pd.DataFrame | None:
    """Beta di ogni posizione verso i fattori (regressione multipla sui rendimenti settimanali, con una lieve penalità ridge).
    Il fattore `nq` è l'eccesso del Nasdaq-100 sul mercato, così non è collineare con `mkt`. None se manca un proxy.
    I fondi obbligazionari non hanno un'esposizione diretta al Nasdaq: per loro la regressione esclude `nq` (il beta storico verso l'eccesso
    del Nasdaq sarebbe solo un riflesso del regime dei tassi)."""
    px = proxies or find_proxies(U)
    if any(px.get(f) is None for f in FACTORS):
        return None
    R = U.ret
    F = _factor_frame(U, px)
    cols = list(F.columns)
    X = F.to_numpy() - F.to_numpy().mean(axis=0)
    Y = R.to_numpy() - R.to_numpy().mean(axis=0)

    def solve(Xs, Ys):
        lam = 1e-3 * np.trace(Xs.T @ Xs) / Xs.shape[1]
        return np.linalg.solve(Xs.T @ Xs + lam * np.eye(Xs.shape[1]), Xs.T @ Ys).T

    B = solve(X, Y)                                              # (posizioni × fattori)
    bond = (U.meta["obbligazioni"].reindex(R.columns).fillna(0.0) >= 0.9).to_numpy()
    if bond.any() and "nq" in cols:
        keep = [i for i, c in enumerate(cols) if c != "nq"]
        Bb = solve(X[:, keep], Y[:, bond])
        B[np.ix_(np.where(bond)[0], keep)] = Bb
        B[np.where(bond)[0], cols.index("nq")] = 0.0
    return pd.DataFrame(B, index=R.columns, columns=cols)


def scenario_impacts(U: Universe, weights: dict[str, pd.Series], proxies: dict[str, str | None] | None = None) -> pd.DataFrame | None:
    """Effetto approssimato (lineare) di ogni scenario sul portafoglio, in % del patrimonio: righe = scenari, colonne = nomi in `weights`."""
    B = factor_betas(U, proxies)
    if B is None:
        return None
    rows = {}
    for name, (_, shock) in SCENARIOS.items():
        pos = B.to_numpy() @ _shock_vec(shock, B.columns)
        rows[name] = {lab: float((w.reindex(B.index).fillna(0.0).to_numpy() * pos).sum()) for lab, w in weights.items()}
    return pd.DataFrame(rows).T


DEFAULT_PROBS = {"Bolla AI che scoppia": 0.15, "Recessione": 0.15, "Stagflazione e tassi su": 0.15,
                 "Disinflazione, tassi giù": 0.25, "Crescita robusta": 0.30}


def scenario_matrix(U: Universe, P: Params):
    """(S, p): S[k, i] = effetto dello scenario k sulla posizione i; p = probabilità normalizzate. (None, None) se mancano i riferimenti."""
    B = factor_betas(U, P.proxies)
    if B is None:
        return None, None
    S = np.array([B.to_numpy() @ _shock_vec(sh, B.columns) for _, sh in SCENARIOS.values()])
    probs = P.scen_probs or DEFAULT_PROBS
    p = np.array([max(float(probs.get(n, 0.0)), 0.0) for n in SCENARIOS])
    p = p / p.sum() if p.sum() > 0 else np.full(len(p), 1 / len(p))
    return S, p


def _shortfall(S: np.ndarray, p: np.ndarray, w: np.ndarray) -> float:
    """Costo scenari: media pesata del quadrato della perdita (i guadagni non contano). Il quadrato pesa di più gli scenari peggiori."""
    return float((p * np.clip(-(S @ w), 0.0, None) ** 2).sum())


def scenario_summary(imp: pd.DataFrame, probs: dict | None = None) -> pd.DataFrame:
    """Per ogni colonna di `imp` (scenari × portafoglio): media pesata e caso peggiore."""
    pr = pd.Series({n: (probs or DEFAULT_PROBS).get(n, 0.0) for n in imp.index})
    pr = pr / pr.sum() if pr.sum() > 0 else pr.add(1 / len(pr))
    return pd.DataFrame({"media": imp.mul(pr, axis=0).sum(), "peggiore": imp.min()}).T


COHERENCE_WEEKS = 26          # orizzonte dello shock per il confronto con la storia (~6 mesi)


def scenario_coherence(U: Universe, proxies: dict[str, str | None] | None = None, z_flag: float = 2.0) -> pd.DataFrame | None:
    """Confronta gli shock con la relazione storica tra i fattori: per ogni fattore diverso dal mercato, atteso = beta storico × shock del mercato,
    e scarto in deviazioni standard del residuo su ~6 mesi. |z| > `z_flag` = lo shock supera quanto visto negli ultimi tre anni (stress, non per forza errore)."""
    px = proxies or find_proxies(U)
    if any(px.get(f) is None for f in FACTORS):
        return None
    R = U.ret
    F = pd.DataFrame({f: R[px[f]] for f in FACTORS})
    facs = ["nq", "rates", "gold", "comm"]
    if U.fx is not None:
        F[USD] = U.fx.reindex(R.index).fillna(0.0)
        facs.append(USD)
    rows = []
    for f in facs:
        b = float(np.cov(F[f], F["mkt"])[0, 1] / F["mkt"].var())
        sig = float((F[f] - b * F["mkt"]).std() * np.sqrt(COHERENCE_WEEKS))
        for n, (_, sh) in SCENARIOS.items():
            exp = b * sh["mkt"]
            z = (sh[f] - exp) / sig if sig > 0 else 0.0
            rows.append({"scenario": n, "fattore": f, "ipotesi": sh[f], "atteso": exp, "z": z, "oltre": abs(z) > z_flag, "beta_mkt": b})
    return pd.DataFrame(rows)


# ---------------------------------------------------------------- motivazione delle operazioni

# Schema delle motivazioni (ordine di importanza): tag → che cosa vuol dire
REASONS = {
    "Doppione": "vendita: la posizione è molto correlata (≥ soglia) con un'altra che resta in portafoglio, quindi aggiunge poco",
    "Anticorrelazione": "acquisto: si muove in modo opposto o molto diverso dal portafoglio (correlazione ≤ 0,2), quindi lo protegge",
    "Volatilità": "pesa molto sul rischio del portafoglio (vendita) oppure ne aggiunge poco (acquisto: beta sul portafoglio basso)",
    "Scenari": "perde molto (vendita) o guadagna (acquisto) nello scenario macro peggiore per il portafoglio di oggi",
    "Quota": "porta la quota di azioni, obbligazioni o liquidità verso l'obiettivo scelto",
    "Costo": "TER molto diverso dalla media del portafoglio",
    "Nuovo": "strumento non ancora in portafoglio",
}


def explain_trades(U: Universe, R: Result, P: Params | None = None, threshold: float = 0.8) -> dict[str, list[tuple[str, str]]]:
    """Per ogni operazione, fino a 3 motivazioni algebriche [(tag, dettaglio)] in ordine di importanza (vedi `REASONS`).
    Solo spiegazioni dei numeri: il calcolo non ha un rendimento atteso, quindi nessuna motivazione parla di guadagni futuri."""
    P = P or Params()
    idx = U.meta.index
    w0, w1 = U.w0, R.w.reindex(idx).fillna(0.0)
    cov = U.cov.to_numpy()
    sig = np.sqrt(np.clip(np.diag(cov), 1e-12, None))
    m0 = cov @ w0.to_numpy()
    var0 = float(w0.to_numpy() @ m0)
    sp = np.sqrt(var0) if var0 > 0 else 1e-9
    corr_p = pd.Series(m0 / (sig * sp), index=idx)                 # correlazione di ognuno con il portafoglio di oggi
    beta_p = pd.Series(m0 / var0 if var0 > 0 else 0.0, index=idx)   # beta sul portafoglio
    rshare = pd.Series(w0.to_numpy() * m0 / var0 if var0 > 0 else 0.0, index=idx)
    ter = U.ter
    ter0 = float((w0 * ter).sum())
    S, p = scenario_matrix(U, P)
    worst = None
    if S is not None:
        tot = S @ w0.to_numpy()
        k = int(np.argmin(tot))
        worst = (list(SCENARIOS)[k], S[k], float(tot[k]))
    b, a = R.before, R.after
    f = lambda x: f"{x:+.2f}".replace("-", "−").replace(".", ",")
    pc = lambda x: f"{x:.0%}"
    out: dict[str, list[tuple[str, str]]] = {}
    for k in R.trades.index:
        d = float(w1[k] - w0[k])
        if abs(d) < 1e-6:
            continue
        name, tipo = U.meta.loc[k, "name"], U.meta.loc[k, "tipo"]
        why: list[tuple[str, str]] = []
        if k == CASH_KEY:
            why.append(("Quota", f"liquidità e monetario {pc(b['monetario'])} → {pc(a['monetario'])}"))
            out[k] = why
            continue
        if d < 0:
            others = [j for j in idx if j not in (k, CASH_KEY) and w1[j] >= 0.01]
            if others:
                j = max(others, key=lambda j: U.corr.loc[k, j])
                if U.corr.loc[k, j] >= threshold:
                    why.append(("Doppione", f"{U.meta.loc[j, 'name']} (r {U.corr.loc[k, j]:.2f})".replace(".", ",")))
            if rshare[k] >= 0.03 and rshare[k] >= 1.3 * w0[k]:
                why.append(("Volatilità", f"{pc(rshare[k])} del rischio con il {pc(w0[k])} del patrimonio"))
            if worst is not None and worst[1][idx.get_loc(k)] < 0 and worst[2] < 0 and w0[k] * worst[1][idx.get_loc(k)] / worst[2] >= 0.25:
                why.append(("Scenari", f"{pc(w0[k] * worst[1][idx.get_loc(k)] / worst[2])} della perdita in «{worst[0]}»"))
        else:
            if tipo in ("candidato", "esterno"):
                tema = U.meta.loc[k, "tema"] if "tema" in U.meta and isinstance(U.meta.loc[k, "tema"], str) else ""
                why.append(("Nuovo", tema or "strumento nuovo"))
            if corr_p[k] <= 0.2:
                why.append(("Anticorrelazione", f"r {f(corr_p[k])} con il portafoglio"))
            if beta_p[k] <= 0.6 and w0.get(k, 0) < 0.5:
                why.append(("Volatilità", f"beta {beta_p[k]:.2f} sul portafoglio, aggiunge poco rischio".replace(".", ",")))
            if worst is not None and worst[1][idx.get_loc(k)] > 0:
                why.append(("Scenari", f"{worst[1][idx.get_loc(k)]:+.1%} in «{worst[0]}», lo scenario peggiore di oggi".replace(".", ",")))
        for kl, lab in (("azioni", "azioni"), ("obbligazioni", "obbligazioni")):
            if U.meta.loc[k, kl] >= 0.5 and abs(a[kl] - b[kl]) >= 0.01 and (d < 0) == (a[kl] < b[kl]):
                why.append(("Quota", f"{lab} {pc(b[kl])} → {pc(a[kl])}"))
                break
        t = ter.get(k, 0.0)
        if abs(t - ter0) >= 0.003 and t > 0:
            if (d < 0 and t > ter0) or (d > 0 and t < ter0):
                why.append(("Costo", f"TER {t:.2%} contro {ter0:.2%} del portafoglio".replace(".", ",")))
        order = list(REASONS)
        why.sort(key=lambda x: order.index(x[0]))
        out[k] = why[:3] or [("Quota", "riequilibrio dei pesi")]
    return out


# ---------------------------------------------------------------- robustezza (bootstrap)

def resample(U: Universe, rng: np.random.Generator, block: int = 4) -> Universe:
    """Universo «alternativo»: stesse settimane ricampionate a blocchi (con reinserimento). Covarianza, correlazioni e beta ricalcolati."""
    n = len(U.ret)
    starts = rng.integers(0, n - block + 1, size=int(np.ceil(n / block)))
    pos = np.concatenate([np.arange(s, s + block) for s in starts])[:n]
    R = U.ret.iloc[pos].copy()
    R.index = U.ret.index                                         # stesso asse dei tempi: la sequenza cambia, non le date
    ann = _psd(R.cov().to_numpy() * 52)
    sd = np.sqrt(np.diag(ann))
    cm = ann / np.outer(np.where(sd > 0, sd, 1), np.where(sd > 0, sd, 1))
    np.fill_diagonal(cm, 1.0)

    def beta(name):
        k = next((c for c in R.columns if U.meta.loc[c, "name"] == name), None) if name else None
        if k is None:
            return pd.Series(0.0, index=R.columns)
        return pd.Series({c: float(np.cov(R[c], R[k])[0, 1] / np.var(R[k], ddof=1)) if R[c].std() > 0 else 0.0 for c in R.columns})

    fx = None if U.fx is None else U.fx.reset_index(drop=True).iloc[pos].set_axis(U.ret.index) if len(U.fx) == n else U.fx
    return replace(U, ret=R, cov=pd.DataFrame(ann, index=R.columns, columns=R.columns),
                               corr=pd.DataFrame(cm, index=R.columns, columns=R.columns), beta_nq=beta(U.nq_name), beta_mkt=beta(U.mkt_name), fx=fx)


def stability(U: Universe, P: Params, n: int = 60, seed: int = 0, block: int = 4) -> pd.DataFrame:
    """Quanto è solida ogni operazione: ripete il calcolo su `n` ricampionamenti della storia. Per posizione: quota di prove con acquisto / vendita
    e variazione mediana di peso. Operazioni che cambiano segno da una prova all'altra dipendono dal campione, non dai dati: da non seguire."""
    rng = np.random.default_rng(seed)
    d = []
    for _ in range(n):
        try:
            r = optimize(resample(U, rng, block), P)
        except Exception:
            continue
        if r.ok:
            d.append((r.w.reindex(U.meta.index).fillna(0.0) - U.w0).to_numpy())
    D = np.array(d)
    thr = 0.005
    out = pd.DataFrame({"name": U.meta["name"], "mediana": np.median(D, axis=0), "p_compra": (D > thr).mean(axis=0), "p_vende": (D < -thr).mean(axis=0)}, index=U.meta.index)
    out["solida"] = (out[["p_compra", "p_vende"]].max(axis=1) >= 0.8)
    out.attrs["n"] = len(D)
    return out


def alternatives(U: Universe, P: Params, R: Result, S: pd.DataFrame, floor: float = 0.8, top: int = 3) -> dict[str, dict]:
    """Per ogni acquisto con confidenza non alta (comprato in meno di `floor` delle prove di `S`) cerca le alternative VERE: rilancia l'ottimizzazione
    con quel titolo non acquistabile (`nobuy`) e con tutti i candidati ammessi, e guarda dove va il denaro in più rispetto alla proposta `R`.
    Una sola serie di prove (`S`, per la confidenza); le alternative vengono dal ricalcolo deterministico, non da un secondo campionamento.
    {chiave: {"items": [(alternativa, euro in più), ...], "vol": (prima, dopo), "overlap": (prima, dopo)}} con prima = proposta, dopo = senza il titolo."""
    big = R.trades["var_euro"] >= 0.005 * U.total                 # solo acquisti veri, non gli spiccioli
    out = {}
    thr = max(P.min_eur, 0.005 * U.total)
    base_m = metrics(U, R.w)
    for k in R.trades.index[big]:
        if k == CASH_KEY or k not in S.index or S.loc[k, "p_compra"] >= floor:
            continue
        try:
            R2 = optimize(U, replace(P, candidates=None, nobuy=tuple(P.nobuy) + (k,)))
        except Exception:
            continue
        if not R2.ok:
            continue
        delta = (R2.w - R.w.reindex(R2.w.index).fillna(0.0)) * U.total
        delta = delta.drop([x for x in (k, CASH_KEY) if x in delta.index])
        items = [(j, float(v)) for j, v in delta[delta >= thr].sort_values(ascending=False).items() if U.meta.loc[j, "tipo"] != "riferimento"][:top]
        if items:
            m2 = metrics(U, R2.w)
            out[k] = {"items": items, "vol": (base_m["vol"], m2["vol"]), "overlap": (base_m["overlap"], m2["overlap"])}
    return out
