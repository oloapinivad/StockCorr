"""Calcoli: rendimenti, correlazioni con test di significatività, beta, effetto sul portafoglio."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd
from scipy import stats as st

WEEKS_PER_YEAR = 52
DAYS_PER_YEAR = 252


# ---------------------------------------------------------------- rendimenti

def weekly_returns(prices: pd.Series) -> pd.Series:
    """Rendimenti logaritmici settimanali (chiusura del venerdì o ultima seduta della settimana).
    La settimana in corso, se non è ancora conclusa, non viene usata.

    Una settimana senza prezzi lascia un buco: il rendimento a cavallo del buco non viene calcolato.
    """
    w = prices.resample("W-FRI").last()
    # la settimana in corso (venerdì ancora nel futuro) è incompleta: un rendimento di 1-2 sedute
    # non è confrontabile con quelli di una settimana intera e falserebbe correlazioni e volatilità
    if len(w) and w.index[-1] > pd.Timestamp.today().normalize():
        w = w.iloc[:-1]
    r = np.log(w / w.shift(1))
    return r.dropna()


def daily_returns(prices: pd.Series) -> pd.Series:
    return np.log(prices / prices.shift(1)).dropna()


def daily_returns_aligned(a: pd.Series, b: pd.Series) -> pd.DataFrame:
    """Rendimenti giornalieri calcolati solo sulle date in cui entrambi hanno un prezzo.

    Così un giorno di festa su una sola borsa non crea rendimenti sfasati.
    """
    df = pd.concat([a, b], axis=1, join="inner").dropna()
    return np.log(df / df.shift(1)).dropna()


# ---------------------------------------------------------------- correlazione

@dataclass
class Corr:
    r: float
    n: int
    p: float
    lo: float      # intervallo di confidenza (Fisher) al livello 1-alpha
    hi: float
    significant: bool

    @property
    def label(self) -> str:
        return f"{self.r:+.2f}" + ("" if self.significant else " (ns)")


def corr_test(x: pd.Series, y: pd.Series, alpha: float = 0.01, min_n: int = 10) -> Corr | None:
    """Correlazione di Pearson sulle date comuni, test t bilaterale e intervallo di Fisher."""
    df = pd.concat([x, y], axis=1, join="inner").dropna()
    n = len(df)
    if n < min_n:
        return None
    a, b = df.iloc[:, 0].to_numpy(), df.iloc[:, 1].to_numpy()
    if a.std() == 0 or b.std() == 0:
        return None
    r = float(np.corrcoef(a, b)[0, 1])
    r = max(min(r, 0.999999), -0.999999)
    t = r * np.sqrt((n - 2) / (1 - r * r))
    p = float(2 * st.t.sf(abs(t), n - 2))
    z, se = np.arctanh(r), 1 / np.sqrt(n - 3)
    zc = st.norm.ppf(1 - alpha / 2)
    return Corr(r, n, p, float(np.tanh(z - zc * se)), float(np.tanh(z + zc * se)), p < alpha)


def critical_r(n: int, alpha: float = 0.01) -> float:
    """Correlazione minima (in valore assoluto) per essere significativa con n osservazioni."""
    t = st.t.ppf(1 - alpha / 2, n - 2)
    return float(t / np.sqrt(n - 2 + t * t))


def beta(y: pd.Series, x: pd.Series) -> tuple[float, int] | None:
    """Beta di y rispetto a x (quanto si muove y per un movimento unitario di x)."""
    df = pd.concat([y, x], axis=1, join="inner").dropna()
    if len(df) < 10 or df.iloc[:, 1].var() == 0:
        return None
    c = np.cov(df.iloc[:, 0], df.iloc[:, 1])
    return float(c[0, 1] / c[1, 1]), len(df)


def downside_corr(x: pd.Series, ref: pd.Series, alpha: float = 0.01) -> Corr | None:
    """Correlazione nelle sole settimane in cui il riferimento (azionario) scende."""
    df = pd.concat([x, ref], axis=1, join="inner").dropna()
    df = df[df.iloc[:, 1] < 0]
    return corr_test(df.iloc[:, 0], df.iloc[:, 1], alpha)


def rolling_corr(x: pd.Series, y: pd.Series, window: int) -> pd.Series:
    df = pd.concat([x, y], axis=1, join="inner").dropna()
    return df.iloc[:, 0].rolling(window, min_periods=int(window * 0.8)).corr(df.iloc[:, 1]).dropna()


def ann_vol(r: pd.Series, periods: int) -> float:
    return float(r.std(ddof=1) * np.sqrt(periods))


# ---------------------------------------------------------------- finestre

@dataclass
class Windows:
    full: dict[str, Corr | None]
    y2: dict[str, Corr | None]
    m6: dict[str, Corr | None]


def window_corrs(cand_prices: pd.Series, others: dict[str, pd.Series], alpha: float,
                 weeks_2y: int, days_6m: int) -> Windows:
    """Correlazioni del candidato con ogni serie in `others`: storico totale e ultimi 2 anni su rendimenti
    settimanali, ultimi 6 mesi su rendimenti giornalieri."""
    cw = weekly_returns(cand_prices)
    full, y2, m6 = {}, {}, {}
    for k, p in others.items():
        ow = weekly_returns(p)
        full[k] = corr_test(cw, ow, alpha)
        start = cw.index.max() - pd.Timedelta(weeks=weeks_2y)
        y2[k] = corr_test(cw[cw.index > start], ow[ow.index > start], alpha)
        d = daily_returns_aligned(cand_prices, p).tail(days_6m)
        m6[k] = corr_test(d.iloc[:, 0], d.iloc[:, 1], alpha) if len(d) else None
    return Windows(full, y2, m6)


# ---------------------------------------------------------------- portafoglio

def portfolio_prices(prices: dict[str, pd.Series], weights: dict[str, float]) -> pd.Series:
    """Indice del portafoglio (base 100) con ribilanciamento giornaliero ai pesi dati.

    Ogni giorno conta solo chi ha un rendimento quel giorno; i pesi si rinormalizzano su quelli presenti.
    Un titolo con storia breve entra quindi solo dal suo primo prezzo.
    """
    rets = {k: np.exp(daily_returns(s)) - 1 for k, s in prices.items() if k in weights}
    df = pd.DataFrame(rets).sort_index()
    w = pd.Series({k: weights[k] for k in df.columns}, dtype=float)
    present = df.notna()
    wmat = present.mul(w, axis=1)
    wsum = wmat.sum(axis=1)
    pr = (df.fillna(0) * wmat).sum(axis=1) / wsum.replace(0, np.nan)
    pr = pr.dropna()
    # tolgo l'inizio in cui il portafoglio è rappresentato da meno di metà del peso
    pr = pr[wsum.reindex(pr.index) >= 0.5 * w.sum()]
    idx = 100 * (1 + pr).cumprod()
    idx.name = "Portafoglio"
    return idx


def portfolio_without(prices: dict[str, pd.Series], weights: dict[str, float], name: str) -> pd.Series:
    """Portafoglio come sarebbe senza la posizione `name` (pesi rinormalizzati sulle altre): base della validazione a ritroso."""
    rest = {k: w for k, w in weights.items() if k != name}
    return portfolio_prices({k: v for k, v in prices.items() if k in rest}, rest)


def overlaps(cand_prices: pd.Series, holdings: dict[str, pd.Series], alpha: float = 0.01,
             weeks: int | None = None, min_n: int = 26) -> list[tuple[str, "Corr"]]:
    """Correlazione (rendimenti settimanali) del titolo con ciascun titolo del portafoglio, dalla più alta.
    Misura la sovrapposizione con le singole posizioni; `weeks` limita il periodo agli ultimi n rendimenti."""
    r = weekly_returns(cand_prices)
    if weeks:
        r = r.tail(weeks)
    out = []
    for name, p in holdings.items():
        c = corr_test(r, weekly_returns(p), alpha, min_n)
        if c is not None:
            out.append((name, c))
    return sorted(out, key=lambda t: -t[1].r)


@dataclass
class AddEffect:
    weight: float
    vol_before: float
    vol_after: float
    n_weeks: int

    @property
    def delta(self) -> float:
        return self.vol_after - self.vol_before


def add_effect(port_prices: pd.Series, cand_prices: pd.Series, w: float, last_weeks: int | None = None) -> AddEffect | None:
    """Volatilità annua del portafoglio prima e dopo aver aggiunto il candidato con peso w
    (finanziato riducendo tutto il resto in proporzione), su rendimenti settimanali semplici."""
    a = np.exp(weekly_returns(port_prices)) - 1
    b = np.exp(weekly_returns(cand_prices)) - 1
    df = pd.concat([a, b], axis=1, join="inner").dropna()
    if last_weeks:
        df = df.tail(last_weeks)
    if len(df) < 26:
        return None
    before = ann_vol(df.iloc[:, 0], WEEKS_PER_YEAR)
    after = ann_vol((1 - w) * df.iloc[:, 0] + w * df.iloc[:, 1], WEEKS_PER_YEAR)
    return AddEffect(w, before, after, len(df))


def corr_matrix(prices: dict[str, pd.Series], alpha: float, since: pd.Timestamp | None = None,
                min_n: int = 52) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Matrice di correlazione a coppie su rendimenti settimanali: (r, p, n)."""
    rets = {k: weekly_returns(s) for k, s in prices.items()}
    if since is not None:
        rets = {k: r[r.index >= since] for k, r in rets.items()}
    keys = list(rets)
    R = pd.DataFrame(np.nan, index=keys, columns=keys)
    P, N = R.copy(), R.copy()
    for i, a in enumerate(keys):
        for b in keys[: i + 1]:
            if a == b:
                R.loc[a, b], P.loc[a, b], N.loc[a, b] = 1.0, 0.0, len(rets[a])
                continue
            c = corr_test(rets[a], rets[b], alpha, min_n=min_n)
            if c:
                R.loc[a, b] = R.loc[b, a] = c.r
                P.loc[a, b] = P.loc[b, a] = c.p
                N.loc[a, b] = N.loc[b, a] = c.n
    return R, P, N


# ---------------------------------------------------------------- beta con intervallo, R², rischio

@dataclass
class Beta:
    """Regressione di y su x (rendimenti settimanali): beta, intervallo di confidenza, R², rischio proprio."""
    beta: float
    lo: float            # intervallo di confidenza al livello 1-alpha
    hi: float
    n: int
    r2: float            # quota della varianza di y spiegata da x
    resid_vol: float     # volatilità annua di ciò che x non spiega
    p: float
    significant: bool    # l'intervallo non comprende lo zero


def beta_ci(y: pd.Series, x: pd.Series, alpha: float = 0.01, min_n: int = 10) -> Beta | None:
    df = pd.concat([y, x], axis=1, join="inner").dropna()
    n = len(df)
    if n < min_n:
        return None
    yv, xv = df.iloc[:, 0].to_numpy(), df.iloc[:, 1].to_numpy()
    sxx = float(((xv - xv.mean()) ** 2).sum())
    if sxx == 0:
        return None
    slope = float(((xv - xv.mean()) * (yv - yv.mean())).sum() / sxx)
    resid = yv - (yv.mean() - slope * xv.mean()) - slope * xv
    sse, sst = float((resid ** 2).sum()), float(((yv - yv.mean()) ** 2).sum())
    s2 = sse / (n - 2)
    se = float(np.sqrt(s2 / sxx))
    tc = float(st.t.ppf(1 - alpha / 2, n - 2))
    p = float(2 * st.t.sf(abs(slope / se), n - 2)) if se > 0 else 0.0
    return Beta(slope, slope - tc * se, slope + tc * se, n, 1 - sse / sst if sst > 0 else 0.0,
                float(np.sqrt(s2) * np.sqrt(WEEKS_PER_YEAR)), p, p < alpha)


def beta_split(y: pd.Series, x: pd.Series, alpha: float = 0.01, min_n: int = 20) -> tuple[Beta | None, Beta | None]:
    """Beta nelle sole settimane in cui x scende e nelle sole settimane in cui x sale."""
    df = pd.concat([y, x], axis=1, join="inner").dropna()
    dn, up = df[df.iloc[:, 1] < 0], df[df.iloc[:, 1] > 0]
    return (beta_ci(dn.iloc[:, 0], dn.iloc[:, 1], alpha, min_n),
            beta_ci(up.iloc[:, 0], up.iloc[:, 1], alpha, min_n))


def beta_joint(y: pd.Series, x1: pd.Series, x2: pd.Series, alpha: float = 0.01,
               min_n: int = 26) -> tuple[Beta, Beta] | None:
    """Regressione su due fattori insieme (azionario e tassi). Restituisce i due beta parziali; r2 e rischio
    proprio sono quelli del modello congiunto."""
    df = pd.concat([y, x1, x2], axis=1, join="inner").dropna()
    n = len(df)
    if n < min_n:
        return None
    X = np.column_stack([np.ones(n), df.iloc[:, 1].to_numpy(), df.iloc[:, 2].to_numpy()])
    yv = df.iloc[:, 0].to_numpy()
    try:
        xtx_inv = np.linalg.inv(X.T @ X)
    except np.linalg.LinAlgError:
        return None
    coef = xtx_inv @ X.T @ yv
    resid = yv - X @ coef
    sse, sst = float((resid ** 2).sum()), float(((yv - yv.mean()) ** 2).sum())
    s2 = sse / (n - 3)
    se = np.sqrt(np.diag(xtx_inv) * s2)
    tc = float(st.t.ppf(1 - alpha / 2, n - 3))
    r2 = 1 - sse / sst if sst > 0 else 0.0
    rv = float(np.sqrt(s2) * np.sqrt(WEEKS_PER_YEAR))
    out = []
    for i in (1, 2):
        p = float(2 * st.t.sf(abs(coef[i] / se[i]), n - 3)) if se[i] > 0 else 0.0
        out.append(Beta(float(coef[i]), float(coef[i] - tc * se[i]), float(coef[i] + tc * se[i]), n, r2, rv, p, p < alpha))
    return out[0], out[1]


@dataclass
class FxTable:
    table: pd.DataFrame          # per posizione: peso %, beta verso il dollaro, estremi dell'intervallo, significativo, settimane
    port: Beta | None            # beta del portafoglio intero (ribilanciato ogni settimana) verso il dollaro
    betas: dict[str, Beta | None]
    dropped: list[str]           # posizioni con storia troppo breve


def fx_exposure(prices: dict[str, pd.Series], weights: dict[str, float], fx: pd.Series, alpha: float = 0.01,
                last_weeks: int | None = None, min_n: int = 52) -> FxTable | None:
    """Esposizione al cambio EUR/USD di ogni posizione e del portafoglio.

    Beta dei rendimenti settimanali IN EURO verso il dollaro in euro (`fx` = USD/EUR, sale se il dollaro si rafforza):
    ~1 = titolo in USD non coperto, ~0 = coperto o in euro. Beta semplice, quindi comprende anche il modo in cui
    il dollaro si muove con i mercati: è l'esposizione che si è vista davvero, non quella dichiarata.
    Il beta del portafoglio è calcolato sulla serie del portafoglio, quindi tiene conto dei pesi e delle correlazioni."""
    wfx = weekly_returns(fx)
    if last_weeks:
        wfx = wfx.tail(last_weeks)
    betas: dict[str, Beta | None] = {}
    rows, dropped = [], []
    for k, s in prices.items():
        if weights.get(k, 0) <= 0:
            continue
        b = beta_ci(weekly_returns(s), wfx, alpha, min_n=min_n)
        betas[k] = b
        if b is None:
            dropped.append(k)
            continue
        rows.append({"posizione": k, "peso": weights[k], "beta": b.beta, "lo": b.lo, "hi": b.hi,
                     "significativo": b.significant, "n": b.n})
    if not rows:
        return None
    tot = sum(r["peso"] for r in rows)
    table = pd.DataFrame(rows).set_index("posizione")
    table["peso"] = 100 * table["peso"] / tot
    port = None
    kept = {k: prices[k] for k in table.index}
    if kept:
        pser = portfolio_prices(kept, {k: weights[k] for k in kept})
        port = beta_ci(weekly_returns(pser), wfx, alpha, min_n=min_n)
    return FxTable(table, port, betas, dropped)


@dataclass
class RiskTable:
    table: pd.DataFrame          # per posizione: peso %, vol, beta verso il portafoglio, quota di rischio %, rapporto
    port_vol: float              # volatilità annua del portafoglio (ribilanciato ogni settimana)
    n: int                       # settimane usate
    dropped: list[str]           # posizioni escluse per storia troppo breve


def risk_contributions(prices: dict[str, pd.Series], weights: dict[str, float], last_weeks: int | None = None,
                       min_n: int = 52) -> RiskTable | None:
    """Contributo di ogni posizione alla varianza del portafoglio.

    quota_i = w_i * (Σw)_i / (w'Σw): le quote sommano al 100%. beta_i = (Σw)_i / (w'Σw) è il beta della
    posizione verso il portafoglio. Si usa il periodo in cui tutte le posizioni hanno dati; se è più corto di
    min_n settimane, si escludono una alla volta le posizioni con meno storia (elencate in `dropped`).
    """
    rets = {k: np.exp(weekly_returns(s)) - 1 for k, s in prices.items() if weights.get(k, 0) > 0}
    dropped: list[str] = []
    while len(rets) >= 2:
        df = pd.concat(rets, axis=1, join="inner").dropna()
        if last_weeks:
            df = df.tail(last_weeks)
        if len(df) >= min_n:
            break
        shortest = min(rets, key=lambda k: len(rets[k]))
        dropped.append(shortest)
        del rets[shortest]
    else:
        return None
    w = np.array([weights[k] for k in df.columns], dtype=float)
    w = w / w.sum()
    cov = np.cov(df.to_numpy(), rowvar=False)
    cw = cov @ w
    var_p = float(w @ cw)
    if var_p <= 0:
        return None
    table = pd.DataFrame({
        "peso": 100 * w,
        "vol": np.sqrt(np.diag(cov) * WEEKS_PER_YEAR),
        "beta_port": cw / var_p,
        "quota": 100 * w * cw / var_p,
    }, index=df.columns)
    table["rapporto"] = table["quota"] / table["peso"]
    return RiskTable(table, float(np.sqrt(var_p * WEEKS_PER_YEAR)), len(df), dropped)


# ---------------------------------------------------------------- performance a confronto

@dataclass
class Perf:
    total: float                 # rendimento cumulato nel periodo
    cagr: float | None           # annualizzato (solo con almeno un anno di dati)
    vol: float                   # volatilità annua (rendimenti settimanali)
    max_dd: float                # calo massimo dal picco, negativo
    dd_now: float                # distanza attuale dal massimo, negativo o zero
    sharpe: float | None         # (rendimento annualizzato - liquidità) / volatilità
    pos_weeks: float             # quota di settimane positive
    years: float


def aligned_window(series: dict[str, pd.Series], years: float | None = None) -> pd.DataFrame:
    """Prezzi sulle sole date comuni a tutte le serie, limitati agli ultimi `years` anni."""
    df = pd.concat(series, axis=1, join="inner").dropna()
    if years is not None and len(df):
        df = df[df.index >= df.index.max() - pd.Timedelta(days=round(365.25 * years))]
    return df


def rebased(df: pd.DataFrame) -> pd.DataFrame:
    """Serie ribasate a 100 alla prima data comune."""
    return 100 * df / df.iloc[0]


def drawdown(p: pd.Series) -> pd.Series:
    return p / p.cummax() - 1


def perf_stats(p: pd.Series, cash: pd.Series | None = None) -> Perf | None:
    """Indicatori di performance di una serie di prezzi già ritagliata sul periodo; `cash` (XEON) è la liquidità."""
    if len(p) < 30:
        return None
    years = (p.index[-1] - p.index[0]).days / 365.25
    total = float(p.iloc[-1] / p.iloc[0] - 1)
    # tolleranza: una finestra di «1 anno» cade sulla prima data comune e dura ~0,98 anni
    cagr = float((1 + total) ** (1 / years) - 1) if years >= 0.9 else None
    wr = weekly_returns(p)
    vol = ann_vol(wr, WEEKS_PER_YEAR) if len(wr) > 2 else float("nan")
    dd = drawdown(p)
    sharpe = None
    if cash is not None and cagr is not None and vol > 0:
        c = float(cash.iloc[-1] / cash.iloc[0] - 1)
        sharpe = (cagr - ((1 + c) ** (1 / years) - 1)) / vol
    return Perf(total, cagr, vol, float(dd.min()), float(dd.iloc[-1]), sharpe,
                float((wr > 0).mean()) if len(wr) else float("nan"), years)


def capture(y: pd.Series, x: pd.Series, min_n: int = 10) -> tuple[float | None, float | None]:
    """Cattura dei rialzi e dei ribassi di x: rendimento medio di y / rendimento medio di x, nelle settimane in cui
    x sale e in cui x scende. Cattura dei ribassi sotto 1 = perde meno del riferimento."""
    df = pd.concat([y, x], axis=1, join="inner").dropna()
    up, dn = df[df.iloc[:, 1] > 0], df[df.iloc[:, 1] < 0]
    f = lambda d: float(d.iloc[:, 0].mean() / d.iloc[:, 1].mean()) if len(d) >= min_n else None
    return f(up), f(dn)
