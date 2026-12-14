"""Test della revisione: coerenza dei giudizi, settimana incompleta, configurazione portabile. Senza rete."""
from types import SimpleNamespace as NS

import numpy as np
import pandas as pd
import pytest
import yaml

from corrtool import config as K
from corrtool import etfinfo
from corrtool import stats as S
from corrtool.quickview import quick_view


def test_weekly_returns_ignore_the_unfinished_current_week():
    today = pd.Timestamp.today().normalize()
    idx = pd.bdate_range(end=today, periods=200)
    p = pd.Series(100 * np.exp(np.cumsum(np.random.default_rng(2).normal(0, .01, len(idx)))), index=idx)
    r = S.weekly_returns(p)
    assert len(r) and r.index.max() <= today      # nessuna settimana con venerdì nel futuro
    # il resto della serie non cambia: stesso risultato tagliando i dati all'ultimo venerdì concluso
    last_fri = r.index.max()
    assert S.weekly_returns(p[p.index <= last_fri]).equals(r)


def _rep(corr=0.1):
    c = lambda r: S.Corr(r, 100, 0.001, r - .1, r + .1, True)
    return NS(windows=NS(full={"Portafoglio": c(corr)}), effects_2y=[S.AddEffect(0.05, 0.08, 0.07, 100)],
              effects_full=[], downside=c(0.1)), c


@pytest.mark.parametrize("thr,r,level", [(0.8, 0.80, -2), (0.8, 0.799, -1), (0.8, 0.69, 0), (0.8, 0.39, 2), (0.8, 0.41, 1),
                                         (0.5, 0.50, -2), (0.5, 0.30, 1), (0.5, 0.20, 2)])
def test_overlap_bands_follow_threshold_and_match_redundancy_rule(thr, r, level):
    """r >= soglia = «duplica» (stessa regola dell'avviso e dell'analisi di ridondanza); le fasce scalano con la soglia."""
    rep, c = _rep()
    vs = {x.label: x for x in quick_view(rep, None, None, {"overlap": [("X", c(r))]}, overlap_threshold=thr)}
    assert vs["Sovrapposizione"].level == level


def test_effect_override_for_full_history_is_not_replaced_by_two_year_value():
    """Il giudizio sul «Massimo» deve usare l'effetto sullo storico totale che gli viene passato, non quello a 2 anni."""
    rep, _ = _rep()
    full = S.AddEffect(0.05, 0.08, 0.0803, 600)            # +0.03 punti = neutro
    v = {x.label: x for x in quick_view(rep, None, None, {"effect": full})}["Rischio del portafoglio"]
    assert v.level == 0 and "+0.03" in v.detail
    v2 = {x.label: x for x in quick_view(rep, None, None)}["Rischio del portafoglio"]   # senza override: 2 anni, riduce molto
    assert v2.level == 2


def test_add_effect_without_window_uses_full_history():
    rng = np.random.default_rng(3)
    idx = pd.bdate_range("2018-01-01", periods=1500)
    mk = lambda s: pd.Series(100 * np.exp(np.cumsum(rng.normal(0, s, len(idx)))), index=idx)
    a, b = mk(.01), mk(.012)
    full, last = S.add_effect(a, b, .05), S.add_effect(a, b, .05, 104)
    assert full.n_weeks > 104 and last.n_weeks == 104


# ---------------------------------------------------------------- configurazione portabile

@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(K, "CONFIG_PATH", tmp_path / "config.yaml")
    monkeypatch.setattr(K, "PORTFOLIO_PATH", tmp_path / "portfolio.yaml")
    monkeypatch.setattr(K, "ISIN_MAP_PATH", tmp_path / "isin_map.yaml")
    return tmp_path


def test_example_config_is_valid_and_used_when_user_has_none(home):
    assert K.is_example()
    cfg = K.load_config()
    assert abs(sum(p.weight for p in cfg.portfolio) - 100) < 1e-6
    assert all(p.ticker for p in cfg.portfolio) and cfg.pp_file is None
    assert cfg.cash and cfg.cash.ticker == "XEON.MI"
    assert {r.key for r in cfg.references} >= {cfg.equity_reference, cfg.rates_reference, "EUROAGG"}
    rows, errors, warns = K.validate_portfolio(K.portfolio_rows(cfg))
    assert not errors and not warns and len(rows) == len(cfg.portfolio)


def test_saved_portfolio_overrides_config_and_can_be_restored(home):
    (home / "config.yaml").write_text(K.EXAMPLE_PATH.read_text(encoding="utf-8"), encoding="utf-8")
    assert not K.is_example()
    rows = [{"name": "A", "ticker": "AAA.MI", "weight": 60.0, "asset_class": "azioni", "source": "yahoo"},
            {"name": "B", "ticker": "BBB.MI", "weight": 40.0, "asset_class": "obbligazioni", "source": "yahoo"}]
    K.save_portfolio(rows)
    cfg = K.load_config()
    assert [p.name for p in cfg.portfolio] == ["A", "B"] and cfg.portfolio[0].weight == 60.0
    assert len(cfg.references) >= 3                       # il resto della configurazione resta quello di config.yaml
    K.PORTFOLIO_PATH.unlink()
    assert len(K.load_config().portfolio) == 7


def test_validate_portfolio_reports_clear_errors():
    nan = float("nan")
    rows = [{"name": "Uno", "ticker": "U.MI", "weight": 50, "asset_class": "azioni", "isin": "IE00BDR55927", "source": "yahoo"},
            {"name": "Uno", "ticker": "V.MI", "weight": 30, "asset_class": "azioni", "isin": None, "source": "yahoo"},
            {"name": "Due", "ticker": None, "weight": 20, "asset_class": "boh", "isin": "XX", "source": "yahoo"},
            {"name": "Tre", "ticker": "T.MI", "weight": 0, "asset_class": "altro", "source": "yahoo"},
            {"name": None, "isin": nan, "ticker": nan, "weight": nan, "asset_class": None, "source": None}]   # riga vuota
    _, errors, _ = K.validate_portfolio(rows)
    text = " | ".join(errors)
    for needle in ("ripetuto", "classe «boh»", "ISIN «XX»", "manca il ticker", "peso"):
        assert needle in text, needle
    _, errors, _ = K.validate_portfolio([{"name": "Solo", "ticker": "S.MI", "weight": 100, "asset_class": "azioni"}])
    assert any("almeno due" in e for e in errors)
    ok, errors, warns = K.validate_portfolio([
        {"name": "A", "ticker": "A.MI", "weight": 50, "asset_class": "azioni"},
        {"name": "B", "ticker": "B.MI", "weight": 45, "asset_class": "altro", "source": "yahoo"}])
    assert not errors and len(ok) == 2 and warns and "95.00%" in warns[0]
    ok, _, _ = K.validate_portfolio([{"name": "BTP", "isin": "IT0005496994", "weight": 50, "asset_class": "obbligazioni", "source": "pp"},
                                     {"name": "B", "ticker": "B.MI", "weight": 50, "asset_class": "azioni"}])
    assert ok[0]["source"] == "pp"


def test_config_signature_changes_when_files_change(home):
    s0 = K.config_signature()
    (home / "isin_map.yaml").write_text("IE00BKVL7778: MVEW.DE\n")
    assert K.config_signature() != s0


def test_etfinfo_404_is_cached_and_network_errors_are_not_retried_at_once(tmp_path, monkeypatch):
    monkeypatch.setattr(etfinfo, "CACHE_DIR", tmp_path)
    calls = []

    class Resp:
        def __init__(self, code):
            self.status_code, self.text = code, ""

    class Sess:
        def __init__(self, code):
            self.code = code

        def get(self, *a, **k):
            calls.append(1)
            if self.code == "boom":
                raise OSError("rete assente")
            return Resp(self.code)

    d = etfinfo.get("IT0003027817", session=Sess(404))      # azione: justETF non la conosce
    assert d["top"] == [] and len(calls) == 1
    etfinfo.get("IT0003027817", session=Sess(404))           # seconda volta: dalla cache, nessuna richiesta
    assert len(calls) == 1
    etfinfo._FAILED.clear()
    etfinfo.get("IE00BDR55927", session=Sess("boom"))
    etfinfo.get("IE00BDR55927", session=Sess("boom"))        # rete giù: non si riprova a ogni clic
    assert len(calls) == 2
    etfinfo._FAILED.clear()


def test_summary_ignores_backward_looking_context_verdicts():
    from corrtool.quickview import Verdict, summarize
    V = lambda lab, lv: Verdict(lab, "x", lv, "", "")
    good = [V("Diversificazione", 2), V("Sovrapposizione", 2), V("Rischio del portafoglio", 1), V("Nei ribassi azionari", 1)]
    bad_context = [V("Rendimento per rischio", -2), V("Calo massimo", -2)]
    assert summarize(good + bad_context).level == summarize(good).level == 2 and summarize(good + bad_context).n == 4
