"""Test senza rete: dati sintetici, file PP finto, ricerca Yahoo simulata."""
import numpy as np
import pandas as pd
import pytest

from corrtool import stats as S
from corrtool.config import Config, Instrument
from corrtool.evaluate import PORT_KEY, evaluate
from corrtool.prices import pp_prices
from corrtool.resolve import is_isin, pick_best, resolve, search_candidates


def make_prices(rets: np.ndarray, start="2018-01-01") -> pd.Series:
    idx = pd.bdate_range(start, periods=len(rets))
    return pd.Series(100 * np.exp(np.cumsum(rets)), index=idx)


@pytest.fixture
def market():
    rng = np.random.default_rng(0)
    n = 1500
    f_eq = rng.normal(0, 0.01, n)
    f_rt = rng.normal(0, 0.004, n)
    return {
        "eq": make_prices(f_eq),
        "eq2": make_prices(0.9 * f_eq + rng.normal(0, 0.004, n)),     # molto correlato
        "indep": make_prices(rng.normal(0, 0.01, n)),                  # indipendente
        "hedge": make_prices(-0.6 * f_eq + rng.normal(0, 0.008, n)),   # opposto
        "bond": make_prices(f_rt + rng.normal(0, 0.001, n)),
    }


def test_corr_test_detects_strong_and_null(market):
    w = {k: S.weekly_returns(v) for k, v in market.items()}
    strong = S.corr_test(w["eq"], w["eq2"], 0.01)
    null = S.corr_test(w["eq"], w["indep"], 0.01)
    neg = S.corr_test(w["eq"], w["hedge"], 0.01)
    assert strong.r > 0.8 and strong.significant
    assert abs(null.r) < 0.15 and not null.significant
    assert neg.r < -0.4 and neg.significant
    assert strong.lo < strong.r < strong.hi


def test_critical_r_matches_known_values():
    assert S.critical_r(138, 0.01) == pytest.approx(0.219, abs=0.002)
    assert S.critical_r(56, 0.01) == pytest.approx(0.341, abs=0.002)
    assert S.critical_r(26, 0.01) == pytest.approx(0.496, abs=0.003)


def test_weekly_returns_skip_gaps():
    p = make_prices(np.full(60, 0.001))
    p = p.drop(p.index[20:30])  # due settimane senza prezzi
    r = S.weekly_returns(p)
    assert r.index.to_series().diff().dt.days.max() >= 14  # il buco resta un buco
    assert np.isfinite(r).all()


def test_portfolio_renormalizes_short_history(market):
    short = market["indep"].iloc[800:]
    port = S.portfolio_prices({"a": market["eq"], "b": market["bond"], "c": short}, {"a": 50, "b": 40, "c": 10})
    assert port.index.min() <= market["eq"].index[2]
    assert port.iloc[0] > 0 and np.isfinite(port).all()


def test_add_effect_hedge_reduces_vol(market):
    port = S.portfolio_prices({"a": market["eq"]}, {"a": 100})
    e_hedge = S.add_effect(port, market["hedge"], 0.05)
    e_same = S.add_effect(port, market["eq2"], 0.05)
    assert e_hedge.delta < 0
    assert e_same.delta > e_hedge.delta


def test_downside_and_beta(market):
    w = {k: S.weekly_returns(v) for k, v in market.items()}
    b = S.beta(w["eq2"], w["eq"])
    assert b[0] == pytest.approx(0.9, abs=0.1)
    d = S.downside_corr(w["eq2"], w["eq"])
    assert d is not None and d.r > 0.5


def test_evaluate_end_to_end(market):
    cfg = Config(pp_file=None, alpha=0.01, min_history_weeks=52, window_2y_weeks=104, window_6m_days=126,
                 rolling_weeks=26, add_weights=[0.03, 0.05], cache_max_age_hours=1,
                 references=[Instrument("EQ", "Azioni"), Instrument("RT", "Tassi")],
                 equity_reference="EQ", rates_reference="RT", portfolio=[])
    refs = {"EQ": market["eq"], "RT": market["bond"]}
    port = S.portfolio_prices({"eq": market["eq"], "bond": market["bond"]}, {"eq": 60, "bond": 40})
    rep = evaluate("X", "X", cfg, refs, {"EQ": "Azioni", "RT": "Tassi"}, port, market["hedge"], "Hedge")
    assert rep.enough_history
    assert rep.windows.full["EQ"].r < -0.4
    assert rep.windows.m6["EQ"].n == 126
    assert PORT_KEY in rep.windows.y2
    assert rep.effects_2y and rep.effects_2y[0].delta < 0
    assert any("opposto" in s for s in rep.reading())
    t = rep.table()
    assert list(t.columns[:2]) == ["Riferimento", "Totale"]


def test_short_history_flagged(market):
    cfg = Config(None, 0.01, 52, 104, 126, 26, [0.03], 1, [Instrument("EQ", "Azioni"), Instrument("RT", "Tassi")],
                 "EQ", "RT", [])
    refs = {"EQ": market["eq"], "RT": market["bond"]}
    port = S.portfolio_prices({"eq": market["eq"]}, {"eq": 100})
    rep = evaluate("Y", "Y", cfg, refs, {"EQ": "Azioni", "RT": "Tassi"}, port, market["eq2"].iloc[-150:])
    assert not rep.enough_history and rep.warnings


PP_XML = """<?xml version="1.0" encoding="UTF-8"?>
<client><securities>
  <security><name>B.T.P. Italia 22-30</name><isin>IT0005496994</isin>
    <prices><price t="2026-11-26" v="10095000000"/><price t="2026-11-27" v="10094000000"/></prices></security>
  <security><name>Senza prezzi</name><isin>IT0000000001</isin><prices/></security>
</securities><portfolios><portfolio><security reference="../../../../securities/security"/></portfolio></portfolios>
</client>"""


def test_pp_reader(tmp_path):
    f = tmp_path / "p.xml"
    f.write_text(PP_XML)
    s = pp_prices(f, "it0005496994")
    assert len(s) == 2 and s.iloc[0] == pytest.approx(100.95)
    with pytest.raises(KeyError):
        pp_prices(f, "IT0000000001")


def test_resolve_known_and_pseudo_listing():
    calls = []

    def fake_search(q, n=20):
        calls.append(q)
        if q == "IE00BJ5JNZ06":
            return [{"symbol": "IE00BJ5JNZ06.SG", "exchange": "STU", "shortname": "iShares MSCI Wrld Health Care S"}]
        return [{"symbol": "WHCA.L", "exchange": "LSE", "quoteType": "ETF", "longname": "x"},
                {"symbol": "CBUF.DE", "exchange": "GER", "quoteType": "ETF", "longname": "x"},
                {"symbol": "WHCS.MI", "exchange": "MIL", "quoteType": "ETF", "longname": "x"}]

    assert is_isin("IE00BJ5JNZ06") and not is_isin("CBUF.DE")
    assert resolve("FR0010754200", {"FR0010754200": "C3M.PA"}, fake_search) == ("C3M.PA", [])
    assert resolve("CBUF.DE", {}, fake_search) == ("CBUF.DE", [])
    cands = search_candidates("IE00BJ5JNZ06", fake_search)
    assert [c.symbol for c in cands] == ["WHCS.MI", "CBUF.DE", "WHCA.L"]   # Milano, Xetra, Londra
    assert len(calls) == 2                                                  # seconda ricerca per nome
    # pick_best: preferisce EUR e lo storico più lungo
    hist = {"WHCS.MI": (pd.Series(range(900)), "EUR"), "CBUF.DE": (pd.Series(range(1700)), "EUR"),
            "WHCA.L": (pd.Series(range(2000)), "USD")}
    assert pick_best(cands, lambda s: hist[s]) == "CBUF.DE"


def test_redundancy_flags_lower_weight_of_correlated_pair(market):
    from corrtool.redundancy import suggest
    weights = {"eq": 40.0, "eq2": 10.0, "indep": 30.0, "bond": 20.0}
    sugg, pairs = suggest(market, weights, threshold=0.8, alpha=0.01)
    assert [(p.a, p.b) for p in pairs] == [("eq2", "eq")] or [(p.a, p.b) for p in pairs] == [("eq", "eq2")]
    assert len(sugg) == 1
    s = sugg[0]
    assert (s.sell, s.keep) == ("eq2", "eq")
    assert s.weight_sell == 10.0 and s.weight_keep == 40.0
    assert s.vol_before is not None and s.vol_after is not None


def test_redundancy_threshold_is_a_parameter(market):
    from corrtool.redundancy import suggest
    weights = {"eq": 40.0, "eq2": 10.0, "indep": 30.0}
    assert suggest(market, weights, threshold=0.99)[0] == []
    assert len(suggest(market, weights, threshold=0.5)[0]) == 1


def test_redundancy_does_not_chain_removals(market):
    from corrtool.redundancy import suggest
    # tre titoli quasi identici: se ne segnala uno per volta, mai A e B insieme contro C
    m = dict(market)
    m["eq3"] = m["eq2"] * 1.0
    weights = {"eq": 50.0, "eq2": 10.0, "eq3": 5.0}
    sugg, _ = suggest(m, weights, threshold=0.8)
    sold = {s.sell for s in sugg}
    assert "eq" not in sold and sold <= {"eq2", "eq3"}


def test_redundancy_reports_spearman(market):
    from corrtool.redundancy import suggest
    sugg, pairs = suggest(market, {"eq": 40.0, "eq2": 10.0, "indep": 30.0}, threshold=0.8)
    assert pairs[0].rho is not None and pairs[0].rho > 0.8
    assert sugg[0].robust(0.8)


def test_require_spearman_filters_non_robust_pairs(market):
    from corrtool.redundancy import suggest
    w = {"eq": 40.0, "eq2": 10.0, "indep": 30.0}
    assert len(suggest(market, w, 0.8, require_robust=True)[0]) == 1
    # soglia tra Pearson e Spearman: il controllo scarta la coppia, ma la lista delle coppie resta completa
    pairs = suggest(market, w, 0.8)[1]
    thr = (pairs[0].r + pairs[0].rho) / 2 if pairs[0].rho < pairs[0].r else None
    if thr is not None:
        sugg, all_pairs = suggest(market, w, thr, require_robust=True)
        assert sugg == [] and len(all_pairs) == 1


def test_beta_ci_matches_polyfit_and_covers_truth(market):
    w = {k: S.weekly_returns(v) for k, v in market.items()}
    b = S.beta_ci(w["eq2"], w["eq"], 0.01)
    df = pd.concat([w["eq2"], w["eq"]], axis=1).dropna()
    slope = np.polyfit(df.iloc[:, 1], df.iloc[:, 0], 1)[0]
    assert b.beta == pytest.approx(slope)
    assert b.lo < b.beta < b.hi and b.significant
    assert 0.5 < b.r2 < 1 and b.resid_vol > 0
    assert b.r2 == pytest.approx(np.corrcoef(df.iloc[:, 0], df.iloc[:, 1])[0, 1] ** 2)
    null = S.beta_ci(w["indep"], w["eq"], 0.01)
    assert not null.significant and null.lo < 0 < null.hi


def test_beta_split_and_joint(market):
    w = {k: S.weekly_returns(v) for k, v in market.items()}
    down, up = S.beta_split(w["eq2"], w["eq"], 0.01)
    assert down.n + up.n <= len(w["eq"]) and down.beta > 0 and up.beta > 0
    eq, rt = S.beta_joint(w["eq2"], w["eq"], w["bond"], 0.01)
    assert eq.beta == pytest.approx(S.beta_ci(w["eq2"], w["eq"]).beta, abs=0.15)
    assert not rt.significant          # eq2 non dipende dal fattore dei tassi
    assert eq.r2 >= S.beta_ci(w["eq2"], w["eq"]).r2 - 1e-9


def test_risk_contributions_sum_to_100_and_beta_weighted_is_one(market):
    weights = {"eq": 40.0, "eq2": 10.0, "indep": 30.0, "bond": 20.0}
    rt = S.risk_contributions(market, weights)
    t = rt.table
    assert t["quota"].sum() == pytest.approx(100.0)
    assert (t["peso"] * t["beta_port"] / 100).sum() == pytest.approx(1.0)
    assert t["peso"].sum() == pytest.approx(100.0) and rt.port_vol > 0 and not rt.dropped
    # il titolo ad alta volatilità e correlato pesa nel rischio più del peso in capitale
    assert t.loc["eq", "rapporto"] > t.loc["bond", "rapporto"]


def test_risk_contributions_drops_short_history(market):
    short = market["indep"].iloc[-120:]       # ~24 settimane
    rt = S.risk_contributions({**market, "short": short}, {"eq": 40, "eq2": 10, "indep": 20, "short": 10})
    assert rt.dropped == ["short"] and "short" not in rt.table.index


def test_glossary_covers_every_term_and_reads_values(market):
    from corrtool import glossary as G
    for k, t in G.TERMS.items():
        assert all([t.name, t.short, t.what, t.read, t.caution]), k
    w = {k: S.weekly_returns(v) for k, v in market.items()}
    b = S.beta_ci(w["eq2"], w["eq"], 0.01)
    assert "−10%" in G.read_beta(b, "ACWI") and "ACWI" in G.read_r2(b, "ACWI", 0.15)
    assert "non è distinguibile" in G.read_beta(S.beta_ci(w["indep"], w["eq"], 0.01), "ACWI")
    assert "concentra" in G.read_risk("X", 5.0, 12.0) and "diversifica" in G.read_risk("X", 5.0, 1.0)
    assert "riduce" in G.read_risk("X", 5.0, -2.0) and "trascurabile" in G.read_risk("X", 5.0, 0.1)


def test_performance_stats_and_capture(market):
    df = S.aligned_window({k: market[k] for k in ("eq", "eq2", "bond")}, years=3)
    rb = S.rebased(df)
    assert np.allclose(rb.iloc[0], 100) and len(df) < 3 * 262
    p = S.perf_stats(df["eq"], df["bond"])
    dd = S.drawdown(df["eq"])
    assert p.max_dd == pytest.approx(dd.min()) and p.max_dd <= p.dd_now <= 0
    assert p.total == pytest.approx(df["eq"].iloc[-1] / df["eq"].iloc[0] - 1)
    assert p.cagr == pytest.approx((1 + p.total) ** (1 / p.years) - 1) and p.sharpe is not None
    assert S.perf_stats(df["eq"].iloc[:10]) is None
    w = {k: S.weekly_returns(v) for k, v in market.items()}
    up, dn = S.capture(w["eq2"], w["eq"])
    assert 0.6 < up < 1.2 and 0.6 < dn < 1.2
    up_h, dn_h = S.capture(w["hedge"], w["eq"])
    assert up_h < 0 and dn_h < 0                      # il titolo di copertura sale quando l'azionario scende


def test_quickview_five_levels_and_summary():
    from types import SimpleNamespace as NS
    from corrtool.quickview import quick_view, summarize
    c = lambda r, sig=True: S.Corr(r, 100, 0.001 if sig else 0.5, r - .1, r + .1, sig)
    eff = lambda d: S.AddEffect(0.05, 0.08, 0.08 + d, 100)
    P = lambda sh, dd: S.Perf(.2, .06, .15, dd, dd / 3, sh, .55, 3)
    bad = NS(windows=NS(full={"Portafoglio": c(0.85)}), effects_2y=[eff(0.0020)], effects_full=[], downside=c(0.7))
    v = {x.label: x for x in quick_view(bad, {"titolo": P(0.0, -.30), "portafoglio": P(0.6, -.10)}, capture_dn=1.2)}
    assert v["Diversificazione"].level == -1 and v["Rischio del portafoglio"].level == -2
    assert v["Nei ribassi azionari"].level == -2 and v["Rendimento per rischio"].level == -2
    assert v["Calo massimo"].level == -2 and v["Calo massimo"].text == "Molto più profondo"
    s = summarize(list(v.values()))
    assert s.level == -2 and s.text == "Non ha senso" and s.n == 3   # sovrapposizione n.d. senza `over`; rendimento e calo massimo sono solo contesto
    good = NS(windows=NS(full={"Portafoglio": c(0.1)}), effects_2y=[eff(-0.0020)], effects_full=[], downside=c(0.1))
    v2 = {x.label: x for x in quick_view(good, {"titolo": P(0.9, -.04), "portafoglio": P(0.5, -.10)}, capture_dn=-0.1)}
    assert [x.level for x in v2.values() if x.level is not None] == [2, 2, 2, 2, 2] and summarize(list(v2.values())).text == "Ha molto senso"
    mid = NS(windows=NS(full={"Portafoglio": c(0.5)}), effects_2y=[eff(0.0)], effects_full=[], downside=None)
    v3 = {x.label: x for x in quick_view(mid, {"titolo": P(0.5, -.10), "portafoglio": P(0.5, -.10)}, capture_dn=0.5)}
    assert [x.level for x in v3.values() if x.level is not None] == [0, 0, 0, 0, 0] and summarize(list(v3.values())).text == "Dipende"
    for r, lv in ((0.1, 2), (0.3, 1), (0.5, 0), (0.7, 0), (0.9, -1)):   # alta correlazione col portafoglio: al massimo -1
        rep = NS(windows=NS(full={"Portafoglio": c(r)}), effects_2y=[], effects_full=[], downside=None)
        assert quick_view(rep)[0].level == lv
    none = NS(windows=NS(full={}), effects_2y=[], effects_full=[], downside=None)
    vn = quick_view(none)
    assert all(x.level is None for x in vn) and summarize(vn).level is None


def test_portfolio_without_and_backward_evaluation(market):
    prices = {"eq": market["eq"], "bond": market["bond"], "hedge": market["hedge"]}
    w = {"eq": 50.0, "bond": 30.0, "hedge": 20.0}
    ex = S.portfolio_without(prices, w, "hedge")
    assert np.allclose(ex.values, S.portfolio_prices({"eq": market["eq"], "bond": market["bond"]},
                                                     {"eq": 50.0, "bond": 30.0}).reindex(ex.index).values)
    cfg = Config(pp_file=None, alpha=0.01, min_history_weeks=52, window_2y_weeks=104, window_6m_days=126,
                 rolling_weeks=26, add_weights=[0.05], cache_max_age_hours=1,
                 references=[Instrument("EQ", "Azioni"), Instrument("RT", "Tassi")],
                 equity_reference="EQ", rates_reference="RT", portfolio=[])
    refs = {"EQ": market["eq"], "RT": market["bond"]}
    rep = evaluate("hedge", "hedge", cfg, refs, {"EQ": "Azioni", "RT": "Tassi"}, ex, market["hedge"], "Hedge")
    full = evaluate("hedge", "hedge", cfg, refs, {"EQ": "Azioni", "RT": "Tassi"},
                    S.portfolio_prices(prices, w), market["hedge"], "Hedge")
    # senza il titolo la correlazione con il portafoglio resta definita e diversa da quella con il portafoglio completo
    assert rep.windows.full[PORT_KEY].r != full.windows.full[PORT_KEY].r


def test_quickview_period_override():
    from types import SimpleNamespace as NS
    from corrtool.quickview import quick_view
    c = lambda r: S.Corr(r, 100, 0.001, r - .1, r + .1, True)
    rep = NS(windows=NS(full={"Portafoglio": c(0.9)}), effects_2y=[], effects_full=[], downside=None)
    assert quick_view(rep)[0].level == -1
    assert quick_view(rep, over={"corr": c(0.1)})[0].level == 2        # il periodo breve sostituisce lo storico
    assert quick_view(rep, over={"corr": None})[0].level is None       # dati insufficienti nel periodo


def test_esg_parse_and_manual(tmp_path):
    from corrtool import esg
    assert esg.parse_justetf("<td>Sostenibilità</td><td> Si </td>") is True
    assert esg.parse_justetf("<td>Sostenibilità</td><td>No</td>") is False
    assert esg.parse_justetf("<html>nulla</html>") is None
    f = tmp_path / "esg.yaml"
    f.write_text("ie00bdr55927:\n  msci: AA\n")
    assert esg.load_manual(f)["IE00BDR55927"]["msci"] == "AA"
    assert esg.load_manual(tmp_path / "manca.yaml") == {}


def test_etfinfo_parse_synthetic():
    from corrtool import etfinfo
    html = ("<div>TER</div><div>0,28% p.a.</div><td>Sostenibilità</td><td>Si</td>"
            "<div data-testid='etf-holdings_top-holdings_container'>Prime 10 partecipazioni su 526 31,56% Al 30/10/2026"
            "<table><tr data-testid=\"etf-holdings_top-holdings_row\"><td>NVIDIA Corp.</td><td>4,78%</td></tr>"
            "<tr data-testid=\"etf-holdings_top-holdings_row\"><td>Tesla</td><td>4,61%</td></tr></table></div>")
    d = etfinfo.parse(html)
    assert d["ter"] == 0.28 and d["sfdr"] is True and d["n_titoli"] == 526 and d["peso_top10"] == 31.56
    assert d["top"][0] == {"nome": "NVIDIA Corp.", "peso": 4.78} and d["data"] == "30/10/2026"
    assert etfinfo.parse("<html></html>")["top"] == []


def test_size_classes_and_fund_size_parse():
    from corrtool import etfinfo, size
    assert size.cap_class(8.7e9) == "mid cap" and size.cap_class(5e8) == "small cap" and size.cap_class(None) is None
    assert size.fund_class(630)[0] == "grande" and size.fund_class(50)[0] == "piccolo"
    assert size.fmt_money(8.7e9) == "8,7 mld" and size.fmt_money(630e6) == "630 mln"
    d = etfinfo.parse("<div>Dimensione del fondo</div><div>EUR 1.611 mln</div><div>Data di lancio</div><div>20 dicembre 2017</div>")
    assert d["patrimonio_mln"] == 1611 and d["lancio"] == "20 dicembre 2017"


def test_history_keeps_last_20_without_duplicates(tmp_path):
    from corrtool import history
    f = tmp_path / "h.json"
    for i in range(25):
        history.record(f"Q{i}", f"T{i}", f"Nome {i}", f, now=i)
    items = history.load(f)
    assert len(items) == 20 and items[0]["ticker"] == "T24" and items[-1]["ticker"] == "T5"
    history.record("Q10", "T10", "Nome 10", f, now=99)
    items = history.load(f)
    assert items[0]["ticker"] == "T10" and len(items) == 20 and [d["ticker"] for d in items].count("T10") == 1
    assert history.load(tmp_path / "manca.json") == []


def test_overlap_verdict_and_summary_cap(market):
    from types import SimpleNamespace as NS
    from corrtool.quickview import quick_view, summarize
    ov = S.overlaps(market["eq"], {"gemello": market["eq"] * 1.01, "bond": market["bond"]}, 0.01)
    assert ov[0][0] == "gemello" and ov[0][1].r > 0.99          # un titolo quasi identico: sovrapposizione massima
    assert ov[0][1].r >= ov[1][1].r
    c = lambda r: S.Corr(r, 100, 0.001, r - .1, r + .1, True)
    P = lambda sh, dd: S.Perf(.2, .06, .15, dd, dd / 3, sh, .55, 3)
    rep = NS(windows=NS(full={"Portafoglio": c(0.1)}), effects_2y=[S.AddEffect(0.05, 0.08, 0.07, 100)], effects_full=[],
             downside=c(0.1))
    perf = {"titolo": P(0.9, -.04), "portafoglio": P(0.5, -.10)}
    vs = {x.label: x for x in quick_view(rep, perf, -0.1, {"overlap": [("Europe SRI", c(0.9))]})}
    assert vs["Sovrapposizione"].level == -2 and "Europe SRI" in vs["Sovrapposizione"].detail
    s = summarize(list(vs.values()))
    assert s.level == -1 and s.text == "Poco sensato" and s.note       # gli altri verdetti sono ottimi, ma duplica
    low = {x.label: x for x in quick_view(rep, perf, -0.1, {"overlap": [("Oro", c(0.2))]})}
    assert low["Sovrapposizione"].level == 2 and not summarize(list(low.values())).note
    assert quick_view(rep, perf, -0.1)[1].level is None                # senza titoli: n.d.


def test_quickview_by_role_does_not_punish_equity_for_being_equity():
    from types import SimpleNamespace as NS
    from corrtool.quickview import quick_view, summarize
    c = lambda r: S.Corr(r, 100, 0.001, r - .1, r + .1, True)
    P = lambda sh, dd: S.Perf(.2, .06, .15, dd, dd / 3, sh, .55, 3)
    rep = NS(windows=NS(full={"Portafoglio": c(0.5)}), effects_2y=[S.AddEffect(0.05, 0.05, 0.053, 100)],
             effects_full=[], downside=c(0.95))
    perf = {"titolo": P(0.6, -.11), "portafoglio": P(0.5, -.036)}
    # senza ruolo: azionario contro portafoglio prudente = rischio più alto, calo più profondo, ribassi amplificati
    plain = {x.label: x for x in quick_view(rep, perf, 1.0)}
    assert plain["Calo massimo"].level == -2 and plain["Nei ribassi azionari"].level == -2
    # per ruolo: confronto con ACWI (stesse misure del titolo) = «come il riferimento»
    role = {"kind": "azioni", "ref": "ACWI", "ref_perf": P(0.6, -.11), "ref_effect": S.AddEffect(0.05, 0.05, 0.053, 100)}
    byr = {x.label: x for x in quick_view(rep, perf, 1.0, role=role)}
    assert byr["Calo massimo"].level == 0 and byr["Rischio del portafoglio"].level == 0
    assert byr["Rendimento per rischio"].level == 0 and byr["Nei ribassi azionari"].level == 0
    assert byr["Nei ribassi azionari"].text == "Come l'azionario"
    # un'obbligazione che amplifica i ribassi azionari resta penalizzata (il suo ruolo è difendere)
    bond_role = {"kind": "obbligazioni", "ref": "Euro Aggregate", "ref_perf": P(0.6, -.11), "ref_effect": None}
    assert {x.label: x for x in quick_view(rep, perf, 1.0, role=bond_role)}["Nei ribassi azionari"].level == -2


def test_perf_sharpe_available_on_one_year_window():
    idx = pd.date_range("2025-12-12", periods=52, freq="W-FRI")  # ~0,98 anni
    p = pd.Series(100 * np.exp(np.cumsum(np.r_[0, np.random.default_rng(1).normal(0.002, 0.01, 51)])), index=idx)
    cash = pd.Series(np.linspace(100, 102, 52), index=idx)
    st_ = S.perf_stats(p, cash)
    assert st_ is not None and st_.sharpe is not None


def test_history_remove_and_clear(tmp_path):
    from corrtool import history
    f = tmp_path / "h.json"
    history.record("IE1", "A.MI", "A", f)
    history.record("IE2", "B.MI", "B", f)
    assert [d["ticker"] for d in history.remove("A.MI", f)] == ["B.MI"]
    assert [d["ticker"] for d in history.load(f)] == ["B.MI"]
    history.clear(f)
    assert history.load(f) == []
