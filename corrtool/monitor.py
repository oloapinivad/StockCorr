"""«Monitor dai massimi»: calo delle azioni mondiali dal massimo, gradini di acquisto con la liquidità e segnali di ribilanciamento.

Regole fissate a freddo in config.yaml (`monitor:`), l'app dice solo quale gradino è scattato e quanto resta da investire.
Niente previsioni: il calo dal massimo non dice se il mercato scenderà ancora. Funzioni pure, senza Streamlit né rete.

Acquisti. Si misura il calo di un indice azionario (di default ACWI) dal suo massimo storico. Ogni gradino (es. −7%, −12%, −20%, −30%)
sblocca una quota CUMULATA della liquidità spendibile. Spendibile = liquidità + monetario − riserva (la riserva non si tocca mai).
Gli acquisti già fatti nell'episodio di calo si leggono dalle operazioni di PP, quindi non serve salvare uno stato: l'importo da investire ora
è `quota cumulata × (spendibile + già investito) − già investito`. L'episodio finisce (i gradini si riarmano) quando l'indice torna a meno di
`rearm` punti dal massimo.

Vendite. Solo ribilanciamento: classi fuori dalla fascia attorno al target e posizioni oltre il tetto di peso.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

CLASSES = ("azioni", "obbligazioni", "monetario", "altro")


@dataclass
class MonitorConfig:
    reserve_eur: float = 5000.0                                 # liquidità che non si tocca mai
    levels: tuple[float, ...] = (7.0, 12.0, 20.0, 30.0)         # calo dal massimo (punti percentuali) che fa scattare ogni gradino
    shares: tuple[float, ...] = (20.0, 25.0, 25.0, 30.0)        # quota (%) della liquidità spendibile sbloccata da ciascun gradino
    rearm: float = 3.0                                          # si riarma quando il calo torna sotto questa soglia (punti)
    targets: dict[str, float] | None = None                     # target di classe in % (azioni, obbligazioni, monetario, altro); None = niente ribilanciamento
    band: float = 5.0                                           # scostamento (punti) dal target oltre il quale scatta il segnale
    max_position: float = 25.0                                  # tetto di peso per posizione (%)

    def __post_init__(self):
        if len(self.levels) != len(self.shares):
            raise ValueError("monitor: «levels» e «shares» devono avere la stessa lunghezza")
        if list(self.levels) != sorted(self.levels) or any(l <= 0 for l in self.levels):
            raise ValueError("monitor: i gradini («levels») devono essere positivi e crescenti")
        if any(s < 0 for s in self.shares) or abs(sum(self.shares) - 100.0) > 0.5:
            raise ValueError("monitor: le quote («shares») devono sommare a 100")
        if self.reserve_eur < 0:
            raise ValueError("monitor: la riserva non può essere negativa")

    @property
    def cumulative(self) -> tuple[float, ...]:
        """Quota cumulata (0..1) sbloccata dopo ciascun gradino."""
        return tuple(float(x) for x in np.cumsum(self.shares) / 100.0)


def from_dict(raw: dict | None) -> MonitorConfig:
    raw = raw or {}
    kw: dict = {}
    if "reserve_eur" in raw:
        kw["reserve_eur"] = float(raw["reserve_eur"])
    if "levels" in raw:
        kw["levels"] = tuple(float(x) for x in raw["levels"])
    if "shares" in raw:
        kw["shares"] = tuple(float(x) for x in raw["shares"])
    elif "levels" in raw:                       # gradini senza quote: ripartizione uguale
        n = len(kw["levels"])
        kw["shares"] = tuple(100.0 / n for _ in range(n))
    for k in ("rearm", "band", "max_position"):
        if k in raw:
            kw[k] = float(raw[k])
    t = raw.get("targets")
    if t:
        bad = set(t) - set(CLASSES)
        if bad:
            raise ValueError(f"monitor: classi sconosciute nei target: {sorted(bad)}")
        kw["targets"] = {k: float(v) for k, v in t.items()}
    return MonitorConfig(**kw)


# ---------------------------------------------------------------- calo dal massimo

@dataclass
class DDState:
    dd: pd.Series                 # calo dal massimo storico (≤ 0), una per data
    peak_date: pd.Timestamp
    peak: float
    last: float
    dd_now: float                 # calo di oggi (≤ 0)
    days_since_peak: int
    episode_start: pd.Timestamp   # ultimo giorno entro `rearm` punti dal massimo
    episode_min: float            # calo più profondo dell'episodio (≤ 0)
    percentile: float             # quota di giorni della storia con un calo meno profondo di quello di oggi (0..1)


def drawdown_state(prices: pd.Series, rearm: float = 3.0) -> DDState:
    p = prices.dropna().astype(float)
    if len(p) < 30:
        raise ValueError("storia troppo corta per misurare il calo dal massimo")
    dd = p / p.cummax() - 1
    peak_date = p.idxmax()
    near = dd.index[dd >= -rearm / 100]
    start = near[-1] if len(near) else dd.index[0]
    after = dd.loc[start:]
    return DDState(dd=dd, peak_date=peak_date, peak=float(p.max()), last=float(p.iloc[-1]), dd_now=float(dd.iloc[-1]),
                   days_since_peak=int((p.index[-1] - peak_date).days), episode_start=start,
                   episode_min=float(after.min()), percentile=float((dd > dd.iloc[-1]).mean()))


# ---------------------------------------------------------------- gradini di acquisto

@dataclass
class Plan:
    reached: int                  # gradini scattati nell'episodio (0..n)
    total_levels: int
    next_level: float | None      # prossimo gradino (calo in punti %) o None se sono scattati tutti
    next_price: float | None      # prezzo dell'indice al quale scatterebbe
    liquid: float                 # liquidità + monetario
    reserve: float
    deployable: float             # spendibile = max(liquid − riserva, 0)
    below_reserve: bool           # la liquidità è sotto la riserva
    spent: float                  # già investito nell'episodio (acquisti − vendite di titoli non monetari)
    unlocked: float               # quota cumulata sbloccata (0..1)
    target_cum: float             # euro che dovrebbero essere già investiti con i gradini scattati
    to_invest: float              # euro da investire ora
    status: str                   # «nessuno» | «attivo» | «completato» (già investito) | «riserva» (niente oltre la riserva)
    liquidity_after: float = 0.0  # liquidità obiettivo dopo gli acquisti da fare (liquidità − da investire)
    invested_episode: float = 0.0 # euro investiti nell'episodio, già fatti più quelli da fare: alzano il target azionario


def spent_in_episode(trades: pd.DataFrame, start: pd.Timestamp, money_ids: set[str] | frozenset[str] = frozenset()) -> float:
    """Acquisti meno vendite di titoli NON monetari dall'inizio dell'episodio. Zero se non ci sono operazioni."""
    if trades is None or trades.empty:
        return 0.0
    t = trades[(trades["date"] >= start) & trades["type"].isin(["BUY", "SELL"]) & ~trades["uuid"].isin(set(money_ids))]
    buy = float(t.loc[t["type"] == "BUY", "amount"].sum())
    sell = float(t.loc[t["type"] == "SELL", "amount"].sum())
    return max(buy - sell, 0.0)


def make_plan(state: DDState, cfg: MonitorConfig, liquid: float, spent: float = 0.0) -> Plan:
    depth = -state.episode_min * 100                       # punti percentuali, ≥ 0
    reached = sum(1 for l in cfg.levels if depth >= l)
    nxt = cfg.levels[reached] if reached < len(cfg.levels) else None
    deployable = max(liquid - cfg.reserve_eur, 0.0)
    unlocked = cfg.cumulative[reached - 1] if reached else 0.0
    pool = deployable + spent
    target = unlocked * pool
    to_invest = float(min(max(target - spent, 0.0), deployable))
    if reached == 0:
        status = "nessuno"
    elif to_invest >= 1.0:
        status = "attivo"
    elif spent >= 1.0:
        status = "completato"                              # quanto sbloccato finora è già stato investito
    else:
        status = "riserva"                                 # gradino scattato ma non c'è liquidità oltre la riserva
    return Plan(reached, len(cfg.levels), nxt, state.peak * (1 - nxt / 100) if nxt else None, float(liquid), cfg.reserve_eur,
                float(deployable), liquid < cfg.reserve_eur, float(spent), float(unlocked), float(target), to_invest, status,
                float(liquid - to_invest), float(spent + to_invest))


# ---------------------------------------------------------------- ribilanciamento

@dataclass
class Signal:
    kind: str          # «classe» | «posizione»
    name: str
    direction: str     # «sopra» | «sotto»
    weight: float      # peso attuale (0..1)
    target: float      # target o tetto (0..1)
    euro: float        # importo da spostare per tornare al target (≥ 0)


def rebalance_signals(class_values: dict[str, float], position_values: dict[str, float], cfg: MonitorConfig,
                      equity_uplift: float = 0.0) -> list[Signal]:
    """Classi fuori fascia attorno al target e posizioni sopra il tetto. `class_values` e `position_values` in euro (somma = patrimonio).
    `equity_uplift` (frazione del patrimonio) alza il target azionario: sono gli acquisti dai massimi, che non vanno rivenduti."""
    total = float(sum(class_values.values()))
    out: list[Signal] = []
    if total <= 0:
        return out
    if cfg.targets:
        for k, t in cfg.targets.items():
            t = t + (equity_uplift * 100 if k == "azioni" else 0.0)
            w = class_values.get(k, 0.0) / total
            if abs(w - t / 100) * 100 > cfg.band:
                out.append(Signal("classe", k, "sopra" if w > t / 100 else "sotto", w, t / 100, abs(w - t / 100) * total))
    cap = cfg.max_position / 100
    for name, v in position_values.items():
        w = v / total
        if w > cap:
            out.append(Signal("posizione", name, "sopra", w, cap, (w - cap) * total))
    return sorted(out, key=lambda s: -s.euro)


def follow_settings(plan: Plan, total: float) -> tuple[int, tuple[int, int]]:
    """Valori dei cursori di «Interventi» quando segue il monitor: (aggressività in punti, (min, max) di liquidità e monetario in %).
    Con un gradino attivo la quota azionaria sale di quanto si investe e la liquidità finale non scende sotto la riserva; altrimenti tutto resta com'è."""
    if total <= 0:
        return 0, (0, 100)
    if plan.to_invest >= 1.0:
        delta = min(max(round(plan.to_invest / total * 100), 0), 20)
        hi = max(math.floor(plan.liquidity_after / total * 100), 0)
        return delta, (min(math.ceil(plan.reserve / total * 100), hi), hi)
    return 0, (0, min(math.ceil(plan.liquid / total * 100), 100))


# ---------------------------------------------------------------- prova storica

def backtest(prices: pd.Series, cfg: MonitorConfig, horizon_days: int = 756, deadline_days: int = 252, step: int = 21) -> pd.DataFrame:
    """Per ogni data di partenza (una ogni `step` sedute): 100 € da investire in `horizon_days` sedute, a gradini (la regola di `cfg`, con il
    massimo misurato dalla data di partenza) contro tutto subito. Quanto non investito entro `deadline_days` sedute entra comunque.
    La liquidità rende 0 (prudente: penalizza i gradini). Restituisce valore finale di ciascuna strategia e la differenza."""
    px = prices.dropna().astype(float)
    p, idx = px.to_numpy(), px.index
    cum = cfg.cumulative
    rows = []
    for i in range(0, len(p) - horizon_days, step):
        w = p[i: i + horizon_days + 1]
        deepest = np.maximum.accumulate((1 - w / np.maximum.accumulate(w)) * 100)    # calo massimo visto fino a ogni seduta
        reached = np.searchsorted(np.array(cfg.levels), deepest, side="right")      # gradini scattati a ogni seduta
        done, units = 0.0, 0.0
        for j in range(len(w)):
            target = cum[reached[j] - 1] if reached[j] else 0.0
            if j >= min(deadline_days, len(w) - 1):
                target = 1.0
            if target > done:
                units += (target - done) * 100 / w[j]
                done = target
            if done >= 1.0:
                break
        rows.append({"start": idx[i], "staged": units * w[-1], "lump": 100 / w[0] * w[-1]})
        rows[-1]["diff"] = rows[-1]["staged"] - rows[-1]["lump"]
    return pd.DataFrame(rows).set_index("start") if rows else pd.DataFrame(columns=["staged", "lump", "diff"])


def backtest_summary(bt: pd.DataFrame) -> dict:
    if bt.empty:
        return {}
    return {"n": len(bt), "win": float((bt["diff"] > 0).mean()), "median": float(bt["diff"].median()), "mean": float(bt["diff"].mean()),
            "worst": float(bt["diff"].min()), "best": float(bt["diff"].max())}
