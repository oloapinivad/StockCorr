"""Test del monitor dai massimi: calo, gradini, riserva, ribilanciamento, prova storica (dati sintetici, nessuna rete)."""
import numpy as np
import pandas as pd
import pytest

from corrtool import monitor as M


def series(values, start="2024-01-01"):
    return pd.Series(values, index=pd.bdate_range(start, periods=len(values)), dtype=float)


def path(*moves, n0=40):
    """Prezzo che sale a 100 e poi segue i livelli indicati (in % del massimo)."""
    return series(list(np.linspace(80, 100, n0)) + [100 * m / 100 for m in moves])


def test_config_validation():
    with pytest.raises(ValueError):
        M.MonitorConfig(levels=(7, 12), shares=(50, 40))        # non somma a 100
    with pytest.raises(ValueError):
        M.MonitorConfig(levels=(12, 7), shares=(50, 50))        # non crescenti
    c = M.from_dict({"levels": [5, 10], "reserve_eur": 3000})
    assert c.shares == (50.0, 50.0) and c.reserve_eur == 3000
    assert M.from_dict(None).reserve_eur == 5000
    with pytest.raises(ValueError):
        M.from_dict({"targets": {"bitcoin": 10}})


def test_drawdown_state():
    s = drawdown = M.drawdown_state(path(95, 90, 85, 88))
    assert s.peak == 100 and s.dd_now == pytest.approx(-0.12)
    assert s.episode_min == pytest.approx(-0.15)
    assert 0 <= s.percentile <= 1


def test_rearm_starts_new_episode():
    # scende del 20%, torna al massimo (entro 3 punti), poi scende del 5%: nuovo episodio, il minimo è −5%, non −20%
    s = M.drawdown_state(path(90, 80, 90, 99, 95))
    assert s.episode_min == pytest.approx(-0.05)


def test_plan_steps_and_reserve():
    cfg = M.MonitorConfig(reserve_eur=5000)
    st = M.drawdown_state(path(92))                                 # −8%: primo gradino (7%)
    p = M.make_plan(st, cfg, liquid=25000, spent=0)
    assert p.reached == 1 and p.status == "attivo"
    assert p.deployable == 20000                                     # la riserva non si tocca
    assert p.to_invest == pytest.approx(0.20 * 20000)
    assert p.next_level == 12 and p.next_price == pytest.approx(88.0)


def test_plan_counts_already_invested():
    cfg = M.MonitorConfig(reserve_eur=5000)
    st = M.drawdown_state(path(85))                                  # −15%: due gradini (cumulata 45%)
    # già investiti 4.000: pool = 16.000 + 4.000 = 20.000 → obiettivo 9.000 → ne restano 5.000
    p = M.make_plan(st, cfg, liquid=21000, spent=4000)
    assert p.reached == 2
    assert p.to_invest == pytest.approx(0.45 * 20000 - 4000)


def test_plan_never_exceeds_deployable_and_no_step():
    cfg = M.MonitorConfig(reserve_eur=5000)
    flat = M.drawdown_state(path(98))
    assert M.make_plan(flat, cfg, 30000).status == "nessuno" and M.make_plan(flat, cfg, 30000).to_invest == 0
    deep = M.drawdown_state(path(60))                                # −40%: tutti i gradini
    p = M.make_plan(deep, cfg, 30000, spent=0)
    assert p.reached == 4 and p.to_invest == pytest.approx(25000)    # tutta la parte spendibile, non oltre
    assert M.make_plan(deep, cfg, 5000, spent=25000).status == "completato"
    low = M.make_plan(deep, cfg, 3000)                               # sotto la riserva
    assert low.below_reserve and low.to_invest == 0 and low.status == "riserva"


def test_spent_in_episode_ignores_money_funds_and_old_trades():
    t = pd.DataFrame({"date": pd.to_datetime(["2024-01-02", "2024-03-01", "2024-03-02", "2024-03-03", "2024-03-04"]),
                      "uuid": ["a", "a", "xeon", "b", "a"], "type": ["BUY", "BUY", "BUY", "SELL", "DIVIDENDS"],
                      "shares": 1.0, "amount": [500.0, 1000.0, 9000.0, 200.0, 50.0], "account": "c"})
    assert M.spent_in_episode(t, pd.Timestamp("2024-02-01"), {"xeon"}) == 800.0
    assert M.spent_in_episode(t.iloc[0:0], pd.Timestamp("2024-02-01")) == 0.0


def test_rebalance_signals():
    cfg = M.MonitorConfig(targets={"azioni": 60, "obbligazioni": 40}, band=5, max_position=25)
    cls = {"azioni": 70000.0, "obbligazioni": 30000.0}
    sig = M.rebalance_signals(cls, {"ACWI": 30000.0, "AGG": 20000.0}, cfg)
    kinds = {(s.kind, s.name, s.direction) for s in sig}
    assert ("classe", "azioni", "sopra") in kinds and ("classe", "obbligazioni", "sotto") in kinds
    assert ("posizione", "ACWI", "sopra") in kinds and not any(s.name == "AGG" for s in sig)
    assert next(s for s in sig if s.name == "azioni").euro == pytest.approx(10000)
    ok = M.rebalance_signals({"azioni": 62000.0, "obbligazioni": 38000.0}, {}, cfg)
    assert ok == []                                                  # dentro la fascia
    assert M.rebalance_signals(cls, {}, M.MonitorConfig()) == []     # senza target niente segnali di classe


def test_backtest_waiting_costs_in_a_rising_market():
    rng = np.random.default_rng(3)
    up = series(100 * np.cumprod(1 + rng.normal(0.0006, 0.006, 1500)))
    bt = M.backtest(up, M.MonitorConfig())
    sm = M.backtest_summary(bt)
    assert sm["n"] > 10 and sm["median"] <= 0.5                       # in un mercato che sale aspettare non rende di più
    # mercato che crolla subito: i gradini battono tutto subito
    down = series(np.r_[np.linspace(100, 60, 200), np.linspace(60, 100, 900)])
    assert M.backtest(down, M.MonitorConfig(), horizon_days=700, step=40)["diff"].iloc[0] > 0


def test_dynamic_equity_target_and_follow():
    cfg = M.MonitorConfig(reserve_eur=5000, targets={"azioni": 40, "obbligazioni": 40}, band=5)
    cls = {"azioni": 50000.0, "obbligazioni": 40000.0, "monetario": 10000.0}      # azioni 50% vs target 40% ± 5
    assert any(x.name == "azioni" and x.direction == "sopra" for x in M.rebalance_signals(cls, {}, cfg))
    assert not any(x.name == "azioni" for x in M.rebalance_signals(cls, {}, cfg, equity_uplift=0.08))   # +8 punti per acquisti dai massimi
    st = M.drawdown_state(path(85))                                  # −15%: due gradini, 45% sbloccato
    p = M.make_plan(st, cfg, liquid=25000, spent=0)
    assert p.liquidity_after == pytest.approx(25000 - p.to_invest) and p.invested_episode == pytest.approx(p.to_invest)
    delta, (lo, hi) = M.follow_settings(p, total=100000)
    assert delta == round(p.to_invest / 1000) and lo <= hi and hi == int((25000 - p.to_invest) / 1000)
    assert lo == 5                                                    # la riserva (5%) resta
    flat = M.make_plan(M.drawdown_state(path(99)), cfg, 25000)
    assert M.follow_settings(flat, 100000) == (0, (0, 25))            # niente gradino: tutto com'è
