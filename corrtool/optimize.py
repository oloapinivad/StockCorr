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


def build_universe(pp: PPData, weeks: int = 156, max_age_days: int = 10, external=()) -> Universe:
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
            continue                                 # candidati: solo fondi/ETF con prezzi aggiornati, niente azioni singole
        wr = S.weekly_returns(pr).iloc[-weeks:]
        if len(wr) < (8 if held else MIN_WEEKS):          # i titoli già in portafoglio contano sempre (anche se recenti)
            continue
        rets[uid] = wr
        rows.append({"key": uid, "name": r["name"].strip(), "isin": r["isin"], **{k: mix.get(k, 0.0) for k in KLASS},
                     "esg": _esg(pp, uid), "srri": _srri(pp, uid), "value": value if held else 0.0, "held": held,
                     "tipo": "titolo" if held else "candidato", "stock": single_stock})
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
    end = max(r.index[-1] for r in rets.values())
    idx = pd.date_range(end=end, periods=weeks, freq="W-FRI")
    R = pd.DataFrame({k: r.reindex(idx) for k, r in rets.items()})
    filled = []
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
    return Universe(meta, R, cov, corr, betas(nq), betas(mk), filled, meta.loc[nq, "name"] if nq else None, meta.loc[mk, "name"] if mk else None,
                    _usd_returns(R.index))


# ---------------------------------------------------------------- metriche

def metrics(U: Universe, w: pd.Series) -> dict:
    w = w.reindex(U.meta.index).fillna(0.0)
    wv = w.to_numpy()
    var = float(wv @ U.cov.to_numpy() @ wv)
    risky = U.meta.index != CASH_KEY
    wr = w[risky]
    off = float(wr.to_numpy() @ U.corr.loc[risky, risky].to_numpy() @ wr.to_numpy() - (wr ** 2).sum())
    den = float(wr.sum() ** 2 - (wr ** 2).sum())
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
    keys = [k for k in w.index if k != CASH_KEY and w[k] >= min_w]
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
    keys = [k for k in w.index if k != CASH_KEY and w[k] >= min_w]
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
    locked: tuple[str, ...] = ()                    # chiavi che non si toccano
    candidates: tuple[str, ...] | None = None       # candidati ammessi (None = tutti)
    min_trade: float = 0.005                        # variazioni più piccole non si fanno
    pair_threshold: float = 0.8                     # due posizioni con correlazione >= soglia sono «lo stesso titolo» (come in «Candidati da rivedere»)
    pair_weight: float = 60.0                       # peso della penalità sui doppioni (0 = disattivata)
    cash_drag: float = 0.02                         # rendimento annuo perso tenendo liquidità sul conto invece del monetario (≈ tasso a breve): si usa prima la liquidità
    min_eur: float = 2000.0                         # minimo in euro per ogni operazione e per ogni posizione detenuta (0 = nessun minimo)
    ter_cap: float | None = None                    # tetto al costo annuo (TER) del portafoglio, frazione (None = nessuno)
    cost_weight: float = 0.18                       # quanto contano i costi (TER e operazioni) nella funzione obiettivo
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
    bounds = []
    for i, k in enumerate(idx):
        lo, hi = 0.0, 1.0 if k == CASH_KEY else P.max_weight
        hi = max(hi, w0[i])              # una posizione già sopra il tetto non è costretta a scendere: non può solo crescere
        if not allowed[i]:
            hi = 0.0
        if k in P.locked or (fixed and k in fixed):
            lo = hi = (fixed or {}).get(k, w0[i])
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
    return A_eq, b_eq, np.array(rows), np.array(rhs), bounds, N, w0


def _solve(U: Universe, P: Params, fixed: dict[str, float] | None = None):
    A_eq, b_eq, A_ub, b_ub, bounds, N, w0 = _system(U, P, fixed)
    # 1) esiste un portafoglio che rispetta tutti i vincoli? (programma lineare: rotazione minima)
    lp = linprog(np.concatenate([np.zeros(N), np.ones(2 * N)]), A_ub=A_ub, b_ub=b_ub, A_eq=A_eq, b_eq=b_eq, bounds=bounds, method="highs")
    if lp.status != 0:
        return None, N
    cov, corr = U.cov.to_numpy(), U.corr.to_numpy()
    risky = np.array([k != CASH_KEY for k in U.meta.index])
    var0 = max(float(w0 @ cov @ w0), 1e-8)
    R0 = corr * np.outer(risky, risky)
    np.fill_diagonal(R0, 0.0)
    t = P.risk_vs_overlap
    rk = risky.astype(float)
    S, pr = scenario_matrix(U, P)                              # (scenari × posizioni), probabilità normalizzate; None senza fattori
    sig = P.scen_weight if S is not None else 0.0
    scen0 = max(_shortfall(S, pr, w0), 1e-6) if S is not None else 1.0
    ter = U.ter.reindex(U.meta.index).to_numpy()
    is_cash = np.array([k == CASH_KEY for k in U.meta.index], float)
    # penalità graduata: cresce con quanto la correlazione supera la soglia (0 alla soglia, 1 a correlazione 1), così una posizione-cardine
    # moderatamente correlata con molte altre non viene smantellata
    Dup = (np.clip((corr - P.pair_threshold) / max(1 - P.pair_threshold, 1e-6), 0, 1) * ~np.eye(N, dtype=bool) * np.outer(risky, risky)) if P.pair_weight > 0 else np.zeros((N, N))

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
            if k == CASH_KEY or k in P.locked or k in fixed:
                continue
            d = w[k] - w0[k]
            if abs(d) < thr:
                add[k] = float(w0[k])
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
