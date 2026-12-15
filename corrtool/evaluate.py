"""Valutazione completa di un titolo candidato."""
from __future__ import annotations

from dataclasses import dataclass, field

import pandas as pd

from . import stats as S
from .config import Config
from .prices import instrument_prices, usd_in_eur, yahoo_prices

PORT_KEY = "Portafoglio"
CASH_KEY = "CASH"   # chiave della liquidità in ref_prices (senza etichetta: non compare tra le correlazioni)
FX_KEY = "FX_USD"   # dollaro in euro (1/EURUSD): fattore cambio, senza etichetta come CASH_KEY


@dataclass
class Report:
    query: str
    ticker: str
    name: str
    start: pd.Timestamp
    end: pd.Timestamp
    weeks: int
    vol: float
    enough_history: bool
    windows: S.Windows
    labels: dict[str, str]                  # chiave -> nome leggibile (riferimenti + portafoglio)
    downside: S.Corr | None
    beta_equity: S.Beta | None
    beta_rates: S.Beta | None
    beta_port: S.Beta | None
    beta_down: S.Beta | None                 # beta azionario nelle sole settimane di calo
    beta_up: S.Beta | None                   # ... e di rialzo
    joint: tuple[S.Beta, S.Beta] | None      # beta azionario e tassi stimati insieme
    effects_full: list[S.AddEffect]
    effects_2y: list[S.AddEffect]
    rolling: dict[str, pd.Series]
    warnings: list[str] = field(default_factory=list)
    beta_fx: S.Beta | None = None            # beta verso il dollaro in euro (rendimenti settimanali in EUR)

    def table(self) -> pd.DataFrame:
        """Tabella riferimenti x finestre con r, n e significatività."""
        rows = []
        for k, lab in self.labels.items():
            row = {"Riferimento": lab}
            for col, d in (("Totale", self.windows.full), ("Ultimi 2 anni", self.windows.y2), ("Ultimi 6 mesi", self.windows.m6)):
                c = d.get(k)
                row[col] = c.r if c else None
                row[col + " n"] = c.n if c else None
                row[col + " sig"] = c.significant if c else None
                row[col + " IC"] = f"[{c.lo:+.2f}, {c.hi:+.2f}]" if c else ""
            rows.append(row)
        return pd.DataFrame(rows)

    def reading(self) -> list[str]:
        """Lettura automatica, prudente: segnala solo ciò che i dati mostrano in modo significativo."""
        out = []
        cp = self.windows.full.get(PORT_KEY)
        c2 = self.windows.y2.get(PORT_KEY)
        for lab, c in (("sullo storico totale", cp), ("negli ultimi 2 anni", c2)):
            if c is None:
                continue
            if c.significant and c.r >= 0.7:
                out.append(f"Molto sovrapposto al portafoglio {lab} (r = {c.r:+.2f}).")
            elif c.significant and c.r <= -0.2:
                out.append(f"Si muove in senso opposto al portafoglio {lab} (r = {c.r:+.2f}): copertura.")
            elif not c.significant or abs(c.r) < 0.3:
                out.append(f"Quasi indipendente dal portafoglio {lab} (r = {c.r:+.2f}).")
        e = self.effects_2y or self.effects_full
        if e:
            x = e[-1]
            verbo = "riduce" if x.delta < 0 else "aumenta"
            per = "ultimi 2 anni" if self.effects_2y else "storico totale"
            out.append(f"Con il {x.weight:.0%} in portafoglio ({per}) {verbo} la volatilità annua di "
                       f"{abs(x.delta) * 100:.2f} punti ({x.vol_before:.1%} → {x.vol_after:.1%}).")
        if self.vol < 0.02:
            out.append("Volatilità molto bassa: stabilizza ma non diversifica (come liquidità).")
        if self.downside and self.downside.significant:
            out.append(f"Nelle settimane in cui l'azionario scende la correlazione è {self.downside.r:+.2f}.")
        if self.beta_rates:
            b = self.beta_rates.beta
            if self.beta_rates.significant and abs(b) > 0.3:
                out.append(f"Sensibile ai tassi: beta {b:+.2f} rispetto ai governativi 7-10 anni.")
        return out


def load_reference_prices(cfg: Config, refresh: bool = False) -> tuple[dict[str, pd.Series], dict[str, str]]:
    prices, labels = {}, {}
    for r in cfg.references:
        try:
            prices[r.key] = instrument_prices(r, cfg, refresh)
        except Exception as e:
            raise RuntimeError(f"riferimento {r.key} ({r.ticker}): {e}") from e
        labels[r.key] = r.name
    if cfg.cash is not None:   # liquidità: serve solo per il rendimento per unità di rischio, non ha etichetta
        try:
            prices[CASH_KEY] = instrument_prices(cfg.cash, cfg, refresh)
        except Exception:
            pass
    try:   # senza rete o senza EURUSD=X il resto funziona: manca solo l'analisi del cambio
        prices[FX_KEY] = usd_in_eur()
    except Exception:
        pass
    return prices, labels


def load_portfolio(cfg: Config, refresh: bool = False) -> tuple[pd.Series, dict[str, pd.Series], list[str]]:
    """Indice del portafoglio + serie dei singoli titoli + avvisi (titoli senza dati)."""
    prices, weights, warns = {}, {}, []
    for p in cfg.portfolio:
        try:
            prices[p.name] = instrument_prices(p, cfg, refresh)
            weights[p.name] = p.weight
        except Exception as e:  # un titolo mancante non deve bloccare tutto
            warns.append(f"{p.name}: {e}")
    return S.portfolio_prices(prices, weights), prices, warns


def evaluate(query: str, ticker: str, cfg: Config, ref_prices: dict[str, pd.Series], ref_labels: dict[str, str],
             port: pd.Series, cand_prices: pd.Series | None = None, name: str | None = None) -> Report:
    cand = cand_prices if cand_prices is not None else yahoo_prices(ticker, cfg.cache_max_age_hours)
    wr = S.weekly_returns(cand)
    warns: list[str] = []
    enough = len(wr) >= cfg.min_history_weeks
    if not enough:
        warns.append(f"Storia di {len(wr)} settimane: meno di un anno, il titolo non va valutato "
                     f"(i numeri sono solo indicativi).")
    others = {k: v for k, v in ref_prices.items() if k in ref_labels}
    others[PORT_KEY] = port
    labels = dict(ref_labels)
    labels[PORT_KEY] = "Portafoglio attuale"
    win = S.window_corrs(cand, others, cfg.alpha, cfg.window_2y_weeks, cfg.window_6m_days)
    eq = S.weekly_returns(ref_prices[cfg.equity_reference])
    rt = S.weekly_returns(ref_prices[cfg.rates_reference])
    eff_full = [e for w in cfg.add_weights if (e := S.add_effect(port, cand, w))]
    eff_2y = [e for w in cfg.add_weights if (e := S.add_effect(port, cand, w, cfg.window_2y_weeks))]
    roll = {k: S.rolling_corr(wr, S.weekly_returns(others[k]), cfg.rolling_weeks)
            for k in (cfg.equity_reference, cfg.rates_reference, PORT_KEY)}
    down_up = S.beta_split(wr, eq, cfg.alpha)
    fx = ref_prices.get(FX_KEY)
    beta_fx = S.beta_ci(wr, S.weekly_returns(fx), cfg.alpha, min_n=cfg.min_history_weeks) if fx is not None else None
    return Report(
        query=query, ticker=ticker, name=name or ticker,
        start=cand.index.min(), end=cand.index.max(), weeks=len(wr),
        vol=S.ann_vol(wr, S.WEEKS_PER_YEAR), enough_history=enough,
        windows=win, labels=labels,
        downside=S.downside_corr(wr, eq, cfg.alpha),
        beta_equity=S.beta_ci(wr, eq, cfg.alpha), beta_rates=S.beta_ci(wr, rt, cfg.alpha),
        beta_port=S.beta_ci(wr, S.weekly_returns(port), cfg.alpha),
        beta_down=down_up[0], beta_up=down_up[1], joint=S.beta_joint(wr, eq, rt, cfg.alpha),
        effects_full=eff_full, effects_2y=eff_2y, rolling=roll, warnings=warns, beta_fx=beta_fx,
    )
