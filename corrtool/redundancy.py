"""Analisi del portafoglio: coppie di titoli molto correlati (ridondanze) e candidati da rivedere.

Regola (semplice e dichiarata, da leggere come segnale e non come ordine di vendita):
- una coppia è ridondante se la correlazione è >= soglia (default 0,8) ed è significativa al livello scelto;
- delle due posizioni, il candidato da rivedere è quella con peso minore: l'esposizione resta coperta dalla
  posizione più grande e c'è meno da spostare;
- la robustezza si controlla con Spearman (rendimenti settimanali): se anch'esso supera la soglia la sovrapposizione
  non dipende da pochi eventi estremi, altrimenti la coppia è segnalata come «solo Pearson»;
- le coppie si scorrono dalla più correlata; una posizione già indicata come candidata esce dall'analisi
  e non genera altre coppie (si evita di proporre di vendere A e B perché entrambe correlate con C).
Per ogni candidato si stima l'effetto sulla volatilità del portafoglio se il suo peso passa alla posizione tenuta.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from . import stats as S


@dataclass
class Pair:
    a: str
    b: str
    r: float
    p: float
    n: int
    rho: float | None = None   # Spearman (rango): controllo di robustezza contro outlier e code spesse

    def robust(self, threshold: float) -> bool:
        return self.rho is not None and self.rho >= threshold


@dataclass
class Suggestion:
    sell: str            # candidato da rivedere (peso minore della coppia)
    keep: str            # posizione che copre già la stessa esposizione
    r: float
    n: int
    rho: float | None
    weight_sell: float   # in percento
    weight_keep: float
    vol_before: float | None = None   # volatilità annua del portafoglio, rendimenti settimanali
    vol_after: float | None = None

    def robust(self, threshold: float) -> bool:
        return self.rho is not None and self.rho >= threshold

    @property
    def delta(self) -> float | None:
        if self.vol_before is None or self.vol_after is None:
            return None
        return self.vol_after - self.vol_before


def high_pairs(prices: dict[str, pd.Series], threshold: float = 0.8, alpha: float = 0.01,
               since: pd.Timestamp | None = None, min_n: int = 52) -> list[Pair]:
    """Coppie con correlazione >= soglia e significativa, dalla più alta."""
    R, P, N = S.corr_matrix(prices, alpha, since, min_n=min_n)
    keys = list(R.index)
    rets = {k: S.weekly_returns(v) for k, v in prices.items()}
    if since is not None:
        rets = {k: r[r.index >= since] for k, r in rets.items()}
    out = []
    for i, a in enumerate(keys):
        for b in keys[:i]:
            r, p = R.loc[a, b], P.loc[a, b]
            if not np.isnan(r) and r >= threshold and p < alpha:
                df = pd.concat([rets[a], rets[b]], axis=1, join="inner").dropna()
                rho = float(df.corr(method="spearman").iloc[0, 1]) if len(df) >= min_n else None
                out.append(Pair(a, b, float(r), float(p), int(N.loc[a, b]), rho))
    return sorted(out, key=lambda x: -x.r)


def _port_vol(prices: dict[str, pd.Series], weights: dict[str, float], last_weeks: int | None) -> float | None:
    pr = S.portfolio_prices(prices, weights)
    w = np.exp(S.weekly_returns(pr)) - 1
    if last_weeks:
        w = w.tail(last_weeks)
    if len(w) < 26:
        return None
    return S.ann_vol(w, S.WEEKS_PER_YEAR)


def suggest(prices: dict[str, pd.Series], weights: dict[str, float], threshold: float = 0.8,
            alpha: float = 0.01, since: pd.Timestamp | None = None, last_weeks: int | None = None,
            min_n: int = 52, require_robust: bool = False) -> tuple[list[Suggestion], list[Pair]]:
    """Candidati da rivedere e coppie ridondanti. `weights` in percento, stesse chiavi di `prices`.

    Con `require_robust` un candidato richiede che anche Spearman superi la soglia; la lista delle coppie
    resta completa, così si vede quali sono state escluse dal controllo."""
    held = {k: s for k, s in prices.items() if k in weights and weights[k] > 0}
    pairs = high_pairs(held, threshold, alpha, since, min_n)
    removed: set[str] = set()
    sugg: list[Suggestion] = []
    for pr in pairs:
        if pr.a in removed or pr.b in removed:
            continue
        if require_robust and not pr.robust(threshold):
            continue
        sell, keep = (pr.a, pr.b) if weights[pr.a] <= weights[pr.b] else (pr.b, pr.a)
        removed.add(sell)
        sugg.append(Suggestion(sell, keep, pr.r, pr.n, pr.rho, weights[sell], weights[keep]))
    if sugg:
        base = _port_vol(held, weights, last_weeks)
        for s in sugg:
            w2 = dict(weights)
            w2[s.keep] += w2[s.sell]
            w2[s.sell] = 0.0
            s.vol_before = base
            s.vol_after = _port_vol({k: v for k, v in held.items() if w2.get(k, 0) > 0}, w2, last_weeks)
    return sugg, pairs
