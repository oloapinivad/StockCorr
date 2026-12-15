"""Esposizione al cambio EUR/USD (senza rete, dati sintetici)."""
import numpy as np
import pandas as pd
import pytest

from corrtool import glossary as G
from corrtool import stats as S
from corrtool.config import Config, Instrument
from corrtool.evaluate import FX_KEY, evaluate


def make_prices(rets: np.ndarray, start="2018-01-01") -> pd.Series:
    idx = pd.bdate_range(start, periods=len(rets))
    return pd.Series(100 * np.exp(np.cumsum(rets)), index=idx)


@pytest.fixture
def fxmarket():
    rng = np.random.default_rng(7)
    n = 1500
    fx = rng.normal(0, 0.004, n)          # rendimento giornaliero del dollaro in euro
    local = rng.normal(0.0002, 0.008, n)  # rendimento in dollari, indipendente dal cambio
    return {
        "fx": make_prices(fx),
        "unhedged": make_prices(local + fx),                       # in USD non coperto, visto in EUR
        "hedged": make_prices(local),                              # coperto: il cambio non entra
        "half": make_prices(local + 0.5 * fx),
        "eur": make_prices(rng.normal(0, 0.003, n)),
    }


def test_fx_beta_unhedged_near_one_hedged_near_zero(fxmarket):
    wfx = S.weekly_returns(fxmarket["fx"])
    bu = S.beta_ci(S.weekly_returns(fxmarket["unhedged"]), wfx, 0.01)
    bh = S.beta_ci(S.weekly_returns(fxmarket["hedged"]), wfx, 0.01)
    assert bu.significant and 0.8 < bu.beta < 1.2
    assert not bh.significant and abs(bh.beta) < 0.25


def test_fx_exposure_portfolio_is_weighted_sum(fxmarket):
    prices = {k: fxmarket[k] for k in ("unhedged", "hedged", "eur")}
    w = {"unhedged": 25.0, "hedged": 50.0, "eur": 25.0}
    t = S.fx_exposure(prices, w, fxmarket["fx"], 0.01)
    assert t is not None and not t.dropped
    assert t.table["peso"].sum() == pytest.approx(100)
    assert t.table.loc["unhedged", "beta"] > 0.8
    assert abs(t.table.loc["hedged", "beta"]) < 0.25
    # un quarto del portafoglio in dollari non coperti: beta del portafoglio ~0,25
    # (la significatività con un quarto di portafoglio e rumore sintetico è al limite: non la si testa)
    assert t.port is not None and t.port.beta == pytest.approx(0.25, abs=0.1)


def test_fx_exposure_drops_short_history_and_empty(fxmarket):
    short = fxmarket["unhedged"].iloc[-100:]
    t = S.fx_exposure({"s": short, "hedged": fxmarket["hedged"]}, {"s": 50, "hedged": 50}, fxmarket["fx"], 0.01)
    assert t.dropped == ["s"] and list(t.table.index) == ["hedged"]
    assert S.fx_exposure({"s": short}, {"s": 100}, fxmarket["fx"], 0.01) is None


def test_fx_exposure_last_weeks_window(fxmarket):
    t = S.fx_exposure({"u": fxmarket["unhedged"]}, {"u": 100}, fxmarket["fx"], 0.01, last_weeks=104)
    assert t.betas["u"].n <= 104


def test_evaluate_fills_beta_fx_only_with_fx_series(fxmarket):
    cfg = Config(pp_file=None, alpha=0.01, min_history_weeks=52, window_2y_weeks=104, window_6m_days=126,
                 rolling_weeks=26, add_weights=[0.05], cache_max_age_hours=1,
                 references=[Instrument("EQ", "Azioni"), Instrument("RT", "Tassi")],
                 equity_reference="EQ", rates_reference="RT", portfolio=[])
    refs = {"EQ": fxmarket["hedged"], "RT": fxmarket["eur"]}
    port = S.portfolio_prices({"h": fxmarket["hedged"], "e": fxmarket["eur"]}, {"h": 60, "e": 40})
    labels = {"EQ": "Azioni", "RT": "Tassi"}
    assert evaluate("X", "X", cfg, refs, labels, port, fxmarket["unhedged"]).beta_fx is None
    rep = evaluate("X", "X", cfg, {**refs, FX_KEY: fxmarket["fx"]}, labels, port, fxmarket["unhedged"])
    assert rep.beta_fx is not None and rep.beta_fx.significant and rep.beta_fx.beta > 0.8
    assert FX_KEY not in rep.labels        # il cambio non è un riferimento di correlazione


def test_fx_readings(fxmarket):
    wfx = S.weekly_returns(fxmarket["fx"])
    bu = S.beta_ci(S.weekly_returns(fxmarket["unhedged"]), wfx, 0.01)
    bh = S.beta_ci(S.weekly_returns(fxmarket["hedged"]), wfx, 0.01)
    assert "−10%" not in G.read_fx(None) and "insufficienti" in G.read_fx(None)
    assert "quasi del tutto" in G.read_fx(bu) and "per questo effetto" in G.read_fx(bu)
    assert "nessuna esposizione" in G.read_fx(bh)
    assert "come se fosse in dollari" in G.read_fx_port(bu)
    assert "non distinguibile" in G.read_fx_port(bh)
    neg = S.beta_ci(-S.weekly_returns(fxmarket["fx"]) + S.weekly_returns(fxmarket["hedged"]) * 0.1, wfx, 0.01)
    assert neg.significant and "Non è una posizione corta" in G.read_fx_port(neg)
    assert "beta_fx" in G.TERMS
