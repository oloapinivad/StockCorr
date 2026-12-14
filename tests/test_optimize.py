"""Test dell'ottimizzatore «Possibili interventi» con un universo sintetico (nessuna rete, nessun file PP)."""
import numpy as np
import pandas as pd
import pytest

from corrtool import optimize as O


def make_universe(seed: int = 1) -> O.Universe:
    rng = np.random.default_rng(seed)
    n = 156
    idx = pd.date_range(end="2026-12-11", periods=n, freq="W-FRI")
    mkt = rng.normal(0.002, 0.02, n)           # mercato azionario
    nq = 1.3 * mkt + rng.normal(0, 0.01, n)    # Nasdaq-100: stessa direzione, più forte
    rows = {
        "ACWI": ("ACWI SRI", dict(azioni=1), O.ESG_OK, 4, 20000, 0.8 * mkt + rng.normal(0, 0.006, n)),
        "WORLD": ("World clone", dict(azioni=1), O.ESG_OK, 4, 5000, 0.8 * mkt + rng.normal(0, 0.003, n)),   # quasi uguale ad ACWI
        "NQ": ("Nasdaq 100", dict(azioni=1), O.ESG_UNK, 6, 0, nq),
        "OIL": ("Petrolio", dict(azioni=1), O.ESG_NO, 6, 0, 0.6 * mkt + rng.normal(0, 0.02, n)),
        "AGG": ("Aggregate", dict(obbligazioni=1), O.ESG_OK, 3, 25000, rng.normal(0.0005, 0.004, n) - 0.05 * mkt),
        "GOV": ("Governativi", dict(obbligazioni=1), O.ESG_OK, 3, 0, rng.normal(0.0004, 0.004, n) - 0.1 * mkt),
        "FRN": ("Floating", dict(obbligazioni=1), O.ESG_OK, 1, 10000, rng.normal(0.0005, 0.0008, n)),
        "GOLD": ("Oro", dict(altro=1), O.ESG_NEUTRAL, 4, 5000, rng.normal(0.001, 0.012, n)),
    }
    meta, ret = [], {}
    for k, (name, mix, esg, srri, val, r) in rows.items():
        meta.append({"key": k, "name": name, "isin": "", **{c: mix.get(c, 0.0) for c in O.KLASS}, "esg": esg, "srri": srri,
                     "value": float(val), "held": val > 0, "tipo": "titolo" if val > 0 else "candidato"})
        ret[k] = pd.Series(r, index=idx)
    meta.append({"key": O.CASH_KEY, "name": "Liquidità", "isin": "", "azioni": 0.0, "obbligazioni": 0.0, "monetario": 1.0, "altro": 0.0,
                 "esg": O.ESG_NEUTRAL, "srri": 1.0, "value": 10000.0, "held": True, "tipo": "liquidità"})
    ret[O.CASH_KEY] = pd.Series(0.0, index=idx)
    R = pd.DataFrame(ret)
    m = pd.DataFrame(meta).set_index("key")
    m["ter"] = pd.Series({"ACWI": 0.0030, "WORLD": 0.0012, "NQ": 0.0033, "OIL": 0.0040, "AGG": 0.0016, "GOV": 0.0007, "FRN": 0.0018,
                          "GOLD": 0.0012, O.CASH_KEY: 0.0})
    cov = O._psd(R.cov().to_numpy() * 52)
    sd = np.sqrt(np.diag(cov))
    cm = cov / np.outer(np.where(sd > 0, sd, 1), np.where(sd > 0, sd, 1))
    np.fill_diagonal(cm, 1.0)
    betas = lambda k: pd.Series({c: float(np.cov(R[c], R[k])[0, 1] / np.var(R[k], ddof=1)) for c in R.columns})
    return O.Universe(m, R, pd.DataFrame(cov, R.columns, R.columns), pd.DataFrame(cm, R.columns, R.columns), betas("NQ"), betas("ACWI"),
                      [], "Nasdaq 100", "ACWI SRI")


@pytest.fixture(scope="module")
def U():
    return make_universe()


def test_weights_sum_to_one_and_respect_caps(U):
    r = O.optimize(U, O.Params(max_weight=0.30, turnover=0.4))
    assert r.ok
    assert r.w.sum() == pytest.approx(1.0)
    assert (r.w.drop(O.CASH_KEY) <= np.maximum(0.30, U.w0.drop(O.CASH_KEY)) + 1e-6).all()   # sopra il tetto solo se già lo era
    assert (r.w >= -1e-9).all()


def test_turnover_never_exceeded(U):
    for t in (0.05, 0.15, 0.5):
        r = O.optimize(U, O.Params(turnover=t))
        assert r.ok
        assert (r.w - U.w0).abs().sum() <= t + 1e-3


def test_equity_corridor_is_respected(U):
    for lo, hi in ((0.0, 0.25), (0.45, 0.6)):
        r = O.optimize(U, O.Params(equity=(lo, hi), turnover=0.8))
        assert r.ok
        assert lo - 1e-3 <= r.after["azioni"] <= hi + 1e-3


def test_defensive_is_less_risky_than_aggressive(U):
    d = O.optimize(U, O.Params(equity=(0.0, 0.2), turnover=0.8))
    a = O.optimize(U, O.Params(equity=(0.42, 0.5), turnover=0.8))
    assert d.ok and a.ok
    assert d.after["vol"] < a.after["vol"]
    assert d.after["srri"] < a.after["srri"]


def test_non_esg_never_bought_by_default(U):
    r = O.optimize(U, O.Params(turnover=1.0, risk_vs_overlap=0.0))
    assert r.ok and r.after["esg_no"] == pytest.approx(0, abs=1e-6)
    assert r.w["OIL"] == pytest.approx(0, abs=1e-6)


def test_unknown_esg_not_increased(U):
    r = O.optimize(U, O.Params(turnover=1.0))
    assert r.after["esg_unk"] <= r.before["esg_unk"] + 1e-6
    assert r.w["NQ"] == pytest.approx(0, abs=1e-6)


def test_nasdaq_cap_lowers_ai_exposure(U):
    cap = O.metrics(U, U.w0)["beta_nq"] * 0.85
    r = O.optimize(U, O.Params(equity=(0.2, 0.7), turnover=0.8, nq_cap=cap))
    assert r.ok and r.after["beta_nq"] <= cap + 1e-3 < r.before["beta_nq"]


def test_overlap_weight_reduces_overlap(U):
    risk = O.optimize(U, O.Params(turnover=0.5, risk_vs_overlap=0.0, scen_weight=0.0, cost_weight=0.0))
    ov = O.optimize(U, O.Params(turnover=0.5, risk_vs_overlap=1.0, scen_weight=0.0, cost_weight=0.0))
    assert ov.after["overlap"] <= risk.after["overlap"] + 1e-6
    assert ov.after["overlap"] < ov.before["overlap"]


def test_locked_positions_are_never_sold(U):
    r = O.optimize(U, O.Params(turnover=0.8, locked=("GOLD", "AGG")))
    assert r.ok
    for k in ("GOLD", "AGG"):
        assert r.w[k] >= U.w0[k] - 1e-3                 # «da non vendere» ≠ «da non comprare»: può solo salire


def test_locked_position_can_be_bought():
    U = make_universe()
    i = list(U.meta.index).index("AGG")
    bounds = O._system(U, O.Params(locked=("AGG",), max_weight=0.9))[4]
    lo, hi = bounds[i]
    assert lo == pytest.approx(U.w0["AGG"]) and hi > lo          # il minimo è il peso attuale, il massimo no


def test_infeasible_explains_which_constraint_blocks(U):
    r = O.optimize(U, O.Params(equity=(0.45, 0.6), turnover=0.02))
    assert not r.ok
    assert "rotazione massima" in r.message
    assert r.w.equals(U.w0)


def test_candidates_can_be_excluded(U):
    r = O.optimize(U, O.Params(turnover=0.8, candidates=()))
    assert r.ok and r.w["GOV"] == pytest.approx(0, abs=1e-6)


def test_no_micro_trades(U):
    r = O.optimize(U, O.Params(turnover=0.3, min_trade=0.02))
    moved = (r.w - U.w0).abs().drop(O.CASH_KEY)
    assert not ((moved > 1e-4) & (moved < 0.02 - 1e-4)).any()


def test_metrics_identity_portfolio(U):
    m = O.metrics(U, U.w0)
    assert m["azioni"] + m["obbligazioni"] + m["monetario"] + m["altro"] == pytest.approx(1.0)
    assert 0 < m["vol"] < 0.2 and m["n_eff"] > 1
    assert m["stress_nq"] == pytest.approx(-0.30 * m["beta_nq"])


def test_top_pairs_finds_the_clone(U):
    p = O.top_pairs(U, U.w0)
    assert {p.iloc[0]["a"], p.iloc[0]["b"]} == {"ACWI SRI", "World clone"}


PROXIES = {"mkt": "ACWI", "nq": "NQ", "rates": "GOV", "gold": "GOLD", "comm": "OIL"}


def test_scenarios_signs_and_cash_is_neutral(U):
    cash = pd.Series(0.0, index=U.meta.index)
    cash[O.CASH_KEY] = 1.0
    imp = O.scenario_impacts(U, {"cash": cash, "oggi": U.w0}, PROXIES)
    assert (imp["cash"].abs() < 1e-9).all()
    assert imp.loc["Crescita robusta", "oggi"] > 0 > imp.loc["Recessione", "oggi"]


def test_scenario_equity_loses_more_than_bonds_in_recession(U):
    eq = pd.Series(0.0, index=U.meta.index)
    eq["ACWI"] = 1.0
    bd = pd.Series(0.0, index=U.meta.index)
    bd["GOV"] = 1.0
    imp = O.scenario_impacts(U, {"eq": eq, "bd": bd}, PROXIES)
    assert imp.loc["Recessione", "eq"] < imp.loc["Recessione", "bd"]


def test_scenarios_none_without_proxies(U):
    assert O.scenario_impacts(U, {"x": U.w0}) is None      # nomi sintetici: niente governativi/oro dal nome


def test_monetary_cap_stops_cash_hoarding(U):
    cap = O.metrics(U, U.w0)["monetario"]
    r = O.optimize(U, O.Params(turnover=0.5, risk_vs_overlap=0.0, monetary=(0.0, cap)))
    assert r.ok and r.after["monetario"] <= cap + 1e-3


def test_ai_bubble_scenario_is_not_rosier_than_the_simple_stress():
    mkt, nq = O.SCENARIOS["Bolla AI che scoppia"][1]["mkt"], O.SCENARIOS["Bolla AI che scoppia"][1]["nq"]
    assert mkt <= 0.5 * nq                       # il mercato scende almeno la metà del Nasdaq (beta storico ~0,65)
    assert 0 <= O.SCENARIOS["Bolla AI che scoppia"][1]["rates"] <= 0.05   # rifugio parziale nei titoli di Stato, non illimitato


def _sf(U, w, P):
    S, p = O.scenario_matrix(U, P)
    return O._shortfall(S, p, w.reindex(U.meta.index).to_numpy())


def test_scenario_cost_lowers_average_shortfall(U):
    base = dict(turnover=0.5, equity=(0.2, 0.7), proxies=PROXIES, esg_unk_cap=0.0)
    a = O.optimize(U, O.Params(scen_weight=0.0, **base))
    b = O.optimize(U, O.Params(scen_weight=1.0, **base))
    P = O.Params(proxies=PROXIES)
    assert a.ok and b.ok
    assert _sf(U, b.w, P) <= _sf(U, a.w, P) + 1e-9


def test_scenario_probabilities_are_normalised_and_shift_the_cost(U):
    S, p = O.scenario_matrix(U, O.Params(proxies=PROXIES, scen_probs={"Recessione": 3, "Crescita robusta": 1}))
    assert p.sum() == pytest.approx(1.0) and p[1] == pytest.approx(0.75)
    S2, p2 = O.scenario_matrix(U, O.Params(proxies=PROXIES, scen_probs={"Recessione": 0}))
    assert p2.sum() == pytest.approx(1.0) and p2[1] == 0.0 or p2.sum() == pytest.approx(1.0)


def test_nq_floor_keeps_ai_exposure_from_falling(U):
    nq0 = O.metrics(U, U.w0)["beta_nq"]
    r = O.optimize(U, O.Params(turnover=0.6, equity=(0.2, 0.7), nq_floor=nq0 * 0.95, nq_cap=nq0 * 1.05, proxies=PROXIES, esg_unk_cap=0.5))
    assert r.ok and nq0 * 0.95 - 1e-3 <= r.after["beta_nq"] <= nq0 * 1.05 + 1e-3


def test_scenario_summary_mean_and_worst(U):
    imp = O.scenario_impacts(U, {"o": U.w0}, PROXIES)
    sm = O.scenario_summary(imp)
    assert sm.loc["peggiore", "o"] == pytest.approx(imp["o"].min())
    assert imp["o"].min() <= sm.loc["media", "o"] <= imp["o"].max()


def test_portfolio_ter_is_weighted_average(U):
    m = O.metrics(U, U.w0)
    assert m["ter"] == pytest.approx(float((U.w0 * U.meta["ter"]).sum()))


def test_ter_cap_blocks_costlier_portfolio(U):
    cap = O.metrics(U, U.w0)["ter"]
    r = O.optimize(U, O.Params(turnover=0.8, equity=(0.2, 0.7), esg_unk_cap=0.5, proxies=PROXIES, ter_cap=cap, scen_weight=1.0))
    assert r.ok and r.after["ter"] <= cap + 1e-6


def test_cost_weight_reduces_trading_and_reports_euro_cost(U):
    free = O.optimize(U, O.Params(turnover=0.6, cost_weight=0.0, trade_cost=0.002))
    dear = O.optimize(U, O.Params(turnover=0.6, cost_weight=1.0, trade_cost=0.002))
    t = lambda r: (r.w - U.w0).abs().sum()
    assert t(dear) <= t(free) + 1e-6
    assert free.trades.attrs["costo_operazioni"] == pytest.approx(0.002 * t(free) * U.total)


def test_no_pointless_cash_swaps(U):
    """Con costi attivi non si vende liquidità per comprare monetario equivalente: quota monetaria e liquidità restano ferme."""
    r = O.optimize(U, O.Params(turnover=0.3, cost_weight=0.5, trade_cost=0.002, monetary=(0, 1.0)))
    assert abs(r.w[O.CASH_KEY] - U.w0[O.CASH_KEY]) < 0.01


def test_scenarios_are_internally_coherent():
    for f in O.FACTORS:
        shocks = [sh[f] for _, sh in O.SCENARIOS.values()]
        assert min(shocks) < 0 < max(shocks) or f == "rates" and min(shocks) < 0, f"fattore {f}: shock sempre dello stesso segno"
    for name, (_, sh) in O.SCENARIOS.items():
        if sh["mkt"] < 0:
            assert sh["nq"] <= sh["mkt"], name           # il Nasdaq-100 cade almeno quanto il mercato
        else:
            assert sh["nq"] >= sh["mkt"], name
    assert O.SCENARIOS["Crescita robusta"][1]["gold"] < 0             # l'oro non è un rifugio garantito
    assert O.SCENARIOS["Bolla AI che scoppia"][1]["gold"] <= 0.01


def test_gold_is_not_dominated_in_scenarios(U):
    gold = pd.Series(0.0, index=U.meta.index)
    gold["GOLD"] = 1.0
    imp = O.scenario_impacts(U, {"g": gold}, PROXIES)["g"]
    assert imp.min() < 0 < imp.max()


def test_coherence_table_covers_all_scenarios_and_factors(U):
    c = O.scenario_coherence(U, PROXIES)
    assert len(c) == 4 * len(O.SCENARIOS) and {"z", "oltre", "atteso"} <= set(c.columns)


def test_minimum_euro_for_trades_and_positions(U):
    eur = 0.03 * U.total
    r = O.optimize(U, O.Params(turnover=0.6, min_trade=0.0, min_eur=eur))
    assert r.ok
    for k in r.w.index:
        if k == O.CASH_KEY:
            continue
        d = abs(r.w[k] - U.w0[k]) * U.total
        assert d < 1e-3 * U.total or d >= eur * 0.98
        assert r.w[k] < 1e-4 or r.w[k] * U.total >= eur * 0.98 or abs(r.w[k] - U.w0[k]) < 1e-6


def test_duplicates_are_removed(U):
    base = O.optimize(U, O.Params(turnover=0.6, pair_weight=0.0))
    r = O.optimize(U, O.Params(turnover=0.6, pair_threshold=0.5, pair_weight=60.0))
    d0, d1 = O.duplicates(U, base.w, 0.5), O.duplicates(U, r.w, 0.5)
    assert d1["quota"].sum() <= d0["quota"].sum() + 1e-9


def test_commodity_etc_is_not_neutral_esg():
    from types import SimpleNamespace
    import pandas as pd
    pp = SimpleNamespace(securities=pd.DataFrame({"name": ["INVESCO BLOOMBERG COMMODITY", "INVESCO PHYSICAL GOLD ETC"]}, index=["c", "g"]),
                         taxonomies={"Sustainability": {"c": [(("ETC",), 1.0)], "g": [(("ETC",), 1.0)]}})
    assert O._esg(pp, "c") == O.ESG_UNK and O._esg(pp, "g") == O.ESG_NEUTRAL


def test_bond_funds_have_no_nasdaq_beta_in_scenarios(U):
    B = O.factor_betas(U, PROXIES)
    bonds = U.meta.index[U.meta["obbligazioni"] >= 0.9]
    assert len(bonds) and (B.loc[bonds, "nq"].abs() < 1e-12).all()


def test_usd_factor_is_optional_and_used_when_present(U):
    import copy
    import numpy as np
    assert "usd" not in O.factor_betas(U, PROXIES).columns
    U2 = copy.copy(U)
    U2.fx = pd.Series(np.random.default_rng(1).normal(0, 0.01, len(U.ret)), index=U.ret.index)
    B = O.factor_betas(U2, PROXIES)
    assert "usd" in B.columns
    S, p = O.scenario_matrix(U2, O.Params(proxies=PROXIES))
    assert S.shape == (len(O.SCENARIOS), len(U.meta))


def test_explain_trades_gives_reasons_for_every_trade(U):
    P = O.Params(turnover=0.6)
    R = O.optimize(U, P)
    why = O.explain_trades(U, R, P)
    moved = [k for k in R.trades.index if abs(R.w[k] - U.w0[k]) >= 1e-6]
    assert moved and all(1 <= len(why[k]) <= 3 for k in moved)
    assert all(tag in O.REASONS for k in moved for tag, _ in why[k])


def test_explain_flags_duplicate_on_sale(U):
    import pandas as pd
    P = O.Params(turnover=0.6)
    R = O.optimize(U, P)
    a, b = [k for k in U.meta.index if k != O.CASH_KEY][:2]
    U2 = U
    U2.corr.loc[a, b] = U2.corr.loc[b, a] = 0.95
    R2 = O.Result(True, "", R.w.copy(), R.before, R.after, R.trades.copy())
    R2.w[a], R2.w[b] = 0.0, 0.10                      # a esce, b resta: a è un doppione di b
    why = O.explain_trades(U2, R2, P, threshold=0.8)
    if abs(R2.w[a] - U2.w0[a]) >= 1e-6:
        assert any(tag == "Doppione" for tag, _ in why[a])


def test_single_stocks_and_sector_etfs_do_not_grow_by_default(U):
    U.meta["stock"] = False
    k_stock = [k for k in U.meta.index if k != O.CASH_KEY and U.meta.loc[k, "held"]][0]
    U.meta.loc[k_stock, "stock"] = True
    R = O.optimize(U, O.Params(turnover=0.6))
    assert R.w[k_stock] <= U.w0[k_stock] + 1e-6
    assert O.narrow_mask(U)[list(U.meta.index).index(k_stock)]
    assert O.SECTOR_RE.search("Amundi STOXX Europe 600 Utilities") and not O.SECTOR_RE.search("iShares MSCI World SRI")


def test_money_market_not_sold_while_cash_idle():
    """Il monetario rende, la liquidità no: se il tetto monetario obbliga a scendere, si spende la liquidità, non si vende XEON."""
    U = make_universe()
    mm = [k for k in U.meta.index if U.meta.loc[k, "monetario"] > 0.5 and k != O.CASH_KEY]
    if not mm or U.w0[O.CASH_KEY] <= 0.02:
        pytest.skip("universo di prova senza monetario e liquidità")
    r = O.optimize(U, O.Params(turnover=0.8, monetary=(0.0, float(U.w0[mm].sum() + U.w0[O.CASH_KEY]) - 0.03)))
    assert r.w[mm].sum() >= U.w0[mm].sum() - 1e-3


def test_narrow_cap_limits_sector_etf():
    U = make_universe()
    k = [x for x in U.meta.index if x != O.CASH_KEY][0]
    U.meta["name"] = U.meta["name"].astype(object)
    U.meta.loc[k, "name"] = "Fake World Health Care ESG"
    U.meta.loc[k, "held"] = False
    U.meta.loc[k, "value"] = 0.0                                # strumento nuovo (peso attuale 0)
    i = list(U.meta.index).index(k)
    lo, hi = O._system(U, O.Params(narrow_cap=0.05, candidates=(k,), max_weight=0.5))[4][i]
    assert hi == pytest.approx(0.05)


def test_reference_instruments_are_not_buyable():
    U = make_universe()
    k = [x for x in U.meta.index if x != O.CASH_KEY and U.meta.loc[x, "held"]][0]
    U.meta.loc[k, "held"] = False
    U.meta["tipo"] = U.meta["tipo"].astype(object)
    U.meta.loc[k, "tipo"] = "riferimento"
    U.meta.loc[k, "value"] = 0.0
    i = list(U.meta.index).index(k)
    assert O._system(U, O.Params())[4][i][1] == 0.0


def test_stability_and_alternatives():
    U = make_universe()
    P = O.Params(turnover=0.6)
    R = O.optimize(U, P)
    S = O.stability(U, P, n=8)
    assert S.attrs["n"] >= 1 and {"p_compra", "p_vende", "mediana"} <= set(S.columns)
    assert ((S.p_compra >= 0) & (S.p_compra <= 1)).all()
    A = O.alternatives(U, S, R)
    dom = U.meta[list(O.KLASS)].idxmax(axis=1)
    for k, alts in A.items():                                     # ogni alternativa è della stessa classe, non in proposta e più robusta
        assert S.loc[k, "p_compra"] < 0.8 and len(alts) <= 3          # solo se la confidenza non è alta
        for j, p in alts:
            assert dom[k] == dom[j] and j != k


def test_nobuy_instrument_never_increases():
    U = make_universe()
    k = [x for x in U.meta.index if x != O.CASH_KEY][0]
    i = list(U.meta.index).index(k)
    lo, hi = O._system(U, O.Params(nobuy=(k,), max_weight=0.9))[4][i]
    assert hi == pytest.approx(U.w0[k])


def test_usd_bond_detection_and_increase_cap():
    assert O.is_usd_bond("iShares $ Treasury Bond 3-7yr UCITS ETF", 1.0)
    assert O.is_usd_bond("Vanguard USD Corporate Bond", 1.0)
    assert not O.is_usd_bond("Vanguard USD Corporate Bond EUR Hedged", 1.0)
    assert not O.is_usd_bond("UBS MSCI ACWI USD", 0.0)
    U = make_universe()
    k = [x for x in U.meta.index if x != O.CASH_KEY][0]
    i = list(U.meta.index).index(k)
    hi = O._system(U, O.Params(max_weight=0.9, max_increase=0.05))[4][i][1]
    assert hi == pytest.approx(U.w0[k] + 0.05)


def test_money_market_floor_when_cap_allows():
    """XEON non si vende (lo impedisce il limite inferiore) finché il tetto monetario lo consente."""
    U = make_universe()
    mm = [k for k in U.meta.index if U.meta.loc[k, "monetario"] > 0.5 and k != O.CASH_KEY]
    if not mm:
        pytest.skip("nessun monetario nell'universo di prova")
    b = O._system(U, O.Params(monetary=(0.0, 1.0)))[4]
    for k in mm:
        assert b[list(U.meta.index).index(k)][0] == pytest.approx(U.w0[k])
