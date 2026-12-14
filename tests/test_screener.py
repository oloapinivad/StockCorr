"""Ricerca candidati: parser delle pagine Borsa Italiana e categorie (senza rete)."""
from corrtool import screener as SC

LIST = '<a href="/borsa/etf/scheda/LU1681040496.html">x</a><a href="/borsa/etf/scheda/IE0001Y8Y3Z2.html">y</a><a href="/borsa/etf/scheda/LU1681040496.html">z</a>'
SCHEDA = """<html><head><title>Am Euro High Yield Bond Esg Dr Ucits Etf &amp; Co quotazioni in tempo reale | LU1681040496</title></head><body>
<table><tr><td>Codice Alfanumerico</td><td>AHYE</td></tr><tr><td>Codice Isin</td><td>LU1681040496</td></tr><tr><td>MIC</td><td>ETFP</td></tr>
<tr><td>Commissioni totali annue</td><td>0,35%</td></tr><tr><td>Valuta di Denominazione</td><td>EUR</td></tr>
<tr><td>Stile Benchmark</td><td>Obbligazionario</td></tr><tr><td>Area Benchmark</td><td>CORPORATE BOND - HIGH YIELD</td></tr>
<tr><td>SFDR</td><td>ESG ETF art. 8</td></tr></table></body></html>"""


def test_parse_list_dedups_in_order():
    assert SC.parse_list(LIST) == ["LU1681040496", "IE0001Y8Y3Z2"]


def test_parse_scheda_fields():
    d = SC.parse_scheda(SCHEDA)
    assert d["ticker"] == "AHYE.MI" and d["isin"] == "LU1681040496" and d["mic"] == "ETFP" and d["currency"] == "EUR"
    assert d["ter"] == 0.35 and "&" in d["name"] and "&amp;" not in d["name"]
    assert SC.parse_scheda("<html><title>Cerca ETF</title></html>") == {}


def _d(name, style="", area=""):
    return {"name": name, "style": style, "area": area, "benchmark": ""}


def test_categories_specific_before_generic(monkeypatch):
    monkeypatch.setattr(SC, "user_rules", lambda path=None: [])
    assert SC.categorize(_d("Amundi S&P World Health Care ESG")) == "Salute"        # non «Azioni mondiali»
    assert SC.categorize(_d("MSCI World Min Vol ESG")) == "Bassa volatilità"
    assert SC.categorize(_d("MSCI World Value Factor")) == "Value"
    assert SC.categorize(_d("MSCI World Consumer Staples")) == "Consumi"
    assert SC.categorize(_d("iShares MSCI World SRI")) == "Azioni mondiali"
    assert SC.categorize(_d("Euro Corporate Bond SRI")) == "Corporate"
    assert SC.categorize(_d("Euro High Yield Bond ESG")) == "High yield"
    assert SC.categorize(_d("Zzz Fund")) is None


def test_class_from_name_when_style_missing():
    assert SC.klass_of(_d("Euro Government Bond")) == "obbligazioni"
    assert SC.klass_of(_d("MSCI Europe SRI")) == "azioni"
    assert SC.klass_of(_d("MSCI Europe", style="Obbligazionario")) == "obbligazioni"


def test_user_rules_take_precedence(tmp_path):
    f = tmp_path / "categorie.yaml"
    f.write_text("- {nome: Mia, klass: azioni, regex: 'zzz'}\n")
    rules = SC.user_rules(f) + SC.CATEGORIES
    assert SC.categorize(_d("Zzz World Health"), rules) == "Mia"


def test_to_eur_converts_usd_with_last_known_rate(monkeypatch):
    import pandas as pd
    from corrtool import prices as P
    idx = pd.to_datetime(["2024-01-02", "2024-01-03", "2024-01-04"])
    monkeypatch.setattr(P, "yahoo_prices", lambda t, *a, **k: pd.Series([1.10, 1.25], index=pd.to_datetime(["2024-01-02", "2024-01-04"])))
    s = pd.Series([11.0, 11.0, 25.0], index=idx, name="X")
    out = P.to_eur(s, "USD")
    assert list(out.round(4)) == [10.0, 10.0, 20.0]                                 # 3 gennaio: ultimo cambio noto (1,10)
    assert P.to_eur(s, "EUR") is s and P.to_eur(s, None) is s
    import pytest
    with pytest.raises(ValueError):
        P.to_eur(s, "JPY")


def test_parse_rows_keeps_mic_and_cleans_names():
    html = ('<a href="/borsa/etf/scheda/LU1377381717-ETFP.html?lang=it" title="Accedi alla scheda strumento&nbsp;Bnp Low Vol &amp; Co">x</a>'
            '<a href="/borsa/etf/scheda/LU1377381717-XPAR.html?lang=it" title="Accedi alla scheda strumento&nbsp;Bnp Low Vol">x</a>')
    rows = SC.parse_rows(html)
    assert rows == [("LU1377381717", "ETFP", "Bnp Low Vol & Co"), ("LU1377381717", "XPAR", "Bnp Low Vol")]
