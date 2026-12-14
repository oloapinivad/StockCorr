"""Portafoglio letto da Portfolio Performance e candidati aggiunti dall'utente. Senza rete."""
from corrtool import external as X
from corrtool import ppportfolio as PF

from test_recap import pp_xml


def write(tmp_path, isin=True):
    xml = pp_xml()
    if isin:
        xml = xml.replace("<name>ETF Azioni</name>", "<name>ETF Azioni</name><isin>IE00TEST0001</isin>")
    f = tmp_path / "pp.xml"
    f.write_text(xml)
    return f


def test_positions_from_pp_weights_and_class(tmp_path):
    rows, warns = PF.positions_from_pp(write(tmp_path))
    assert not warns and len(rows) == 1
    r = rows[0]
    assert r["name"] == "Azioni" and r["isin"] == "IE00TEST0001" and r["source"] == "pp" and r["pp_isin"] == "IE00TEST0001"
    assert r["weight"] == 100.0 and r["asset_class"] == "azioni"


def test_positions_without_isin_are_excluded_with_a_warning(tmp_path):
    rows, warns = PF.positions_from_pp(write(tmp_path, isin=False))
    assert rows == [] and any("ISIN" in w for w in warns)


def test_missing_or_broken_file_falls_back_quietly(tmp_path):
    assert PF.positions_from_pp(None) == ([], [])
    assert PF.positions_from_pp(tmp_path / "non_esiste.xml") == ([], [])
    bad = tmp_path / "rotto.xml"
    bad.write_text("<client><securities>")
    rows, warns = PF.positions_from_pp(bad)
    assert rows == [] and warns


def test_user_candidates_add_remove_and_dedupe(tmp_path):
    f = tmp_path / "candidati.yaml"
    d = {"isin": "ie00abc00001", "ticker": "ABC.DE", "name": "ETF ABC", "klass": "azioni", "tema": "Salute"}
    assert X.user_candidates(f) == []
    assert X.add_candidate(d, f) is True
    assert X.add_candidate(d, f) is False                      # già presente e identico
    assert [c["isin"] for c in X.user_candidates(f)] == ["IE00ABC00001"]
    assert X.definitions(f)[-1]["isin"] == "IE00ABC00001"       # entra nell'elenco usato da Interventi
    X.remove_candidate("IE00ABC00001", f)
    assert X.user_candidates(f) == []


def test_candidate_without_sfdr_is_rejected(monkeypatch):
    monkeypatch.setattr(X.etfinfo, "get", lambda isin, fetch=True: {"sfdr": False})
    ok, why = X.load([{"isin": "IE00X", "ticker": "X.MI", "name": "Non ESG", "klass": "azioni"}])
    assert ok == [] and "SFDR" in why[0]


def test_candidate_not_on_borsa_italiana_is_rejected(monkeypatch):
    monkeypatch.setattr(X.etfinfo, "get", lambda isin, fetch=True: {"sfdr": True})
    ok, why = X.load([{"isin": "IE00X", "ticker": "X.DE", "name": "Xetra", "klass": "azioni"}])
    assert ok == [] and "ETFplus" in why[0]
    from corrtool.optimize import is_etfplus
    assert is_etfplus("SGLD.MI") and not is_etfplus("IFFF.AS") and not is_etfplus("0P0001.F") and not is_etfplus(None)


def test_saved_isins_map_back_to_universe_keys():
    import pandas as pd
    from types import SimpleNamespace
    from ui.optimize_page import _isin_to_keys
    U = SimpleNamespace(meta=pd.DataFrame({"isin": ["IT1", "", "IE2"]}, index=["a", "b", "c"]))
    assert _isin_to_keys(U, ["IE2", "IT1", "XX"]) == ["c", "a"] and _isin_to_keys(U, None) is None
