"""Test della pagina Recap: lettura del file PP (riferimenti XStream), valore nel tempo, esposizioni. Senza rete."""
import pandas as pd
import pytest

from corrtool import recap as R
from corrtool.ppdata import load_pp, position_table, total_series, values_by_security


def pp_xml(deposit_date="2024-01-02", pension=False):
    prices = "".join(f'<price t="2024-01-{d:02d}" v="{int(p * 1e8)}"/>' for d, p in [(1, 10), (3, 10), (5, 11), (8, 12), (10, 12)])
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<client><baseCurrency>EUR</baseCurrency>
<securities>
  <security><uuid>s1</uuid><name>ETF Azioni</name><currencyCode>EUR</currencyCode><prices>{prices}</prices></security>
  <security><uuid>s2</uuid><name>B.T.P. Test</name><isin>IT0000000001</isin><currencyCode>EUR</currencyCode><prices>{prices}</prices></security>
</securities>
<accounts><account><uuid>a1</uuid><name>Conto</name><transactions>
  <account-transaction><uuid>t1</uuid><date>{deposit_date}T00:00</date><amount>100000</amount><type>DEPOSIT</type></account-transaction>
  <account-transaction><uuid>t2</uuid><date>2024-01-09T00:00</date><amount>1000</amount><type>DIVIDENDS</type>
     <security reference="../../../../../securities/security[1]"/></account-transaction>
</transactions></account>""" + ("""<account><uuid>a2</uuid><name>PerseoSirio</name><transactions>
  <account-transaction><uuid>t3</uuid><date>2024-01-04T00:00</date><amount>20000</amount><type>DEPOSIT</type></account-transaction>
</transactions></account>""" if pension else "") + f"""</accounts>
<portfolios><portfolio><uuid>p1</uuid><name>Dep</name><transactions>
  <portfolio-transaction><uuid>b1</uuid><date>2024-01-03T00:00</date><amount>50000</amount><type>BUY</type>
     <security reference="../../../../../securities/security[1]"/><shares>5000000000</shares></portfolio-transaction>
</transactions></portfolio></portfolios>
<taxonomies><taxonomy><name>Kind</name><root><name>Kind</name><children>
  <classification><name>Azione</name><assignments><assignment>
     <investmentVehicle reference="../../../../../../../../securities/security[1]"/><weight>10000</weight>
  </assignment></assignments></classification></children></root></taxonomy></taxonomies>
</client>"""


@pytest.fixture
def pp(tmp_path):
    def make(deposit_date="2024-01-02", pension=False):
        f = tmp_path / f"p{deposit_date}{pension}.xml"
        f.write_text(pp_xml(deposit_date, pension))
        return load_pp(f)
    return make


def test_reader_resolves_references_and_units(pp):
    d = pp()
    assert list(d.securities["name"]) == ["ETF Azioni", "B.T.P. Test"]
    b = d.trades.iloc[0]
    assert b["uuid"] == "s1" and b["shares"] == 50 and b["amount"] == 500            # quote ×1e8, importi ×1e2
    assert d.cash[d.cash["type"] == "DEPOSIT"]["amount"].iloc[0] == 1000
    assert d.cash[d.cash["type"] == "BUY"]["amount"].iloc[0] == -500                   # lato contanti ricavato dall'operazione
    assert d.taxonomies["Kind"]["s1"] == [(("Azione",), 1.0)]


def test_value_is_securities_plus_cash_and_gain_equals_price_move(pp):
    ts = total_series(pp())
    last = ts.iloc[-1]
    assert last["titoli"] == pytest.approx(50 * 12)
    assert last["liquidita"] == pytest.approx(1000 - 500 + 10)                          # + dividendo
    assert last["valore"] - last["versato"] == pytest.approx(100 + 10)                  # utile = plusvalenza + dividendo
    assert ts.loc["2024-01-02", "valore"] == pytest.approx(1000)                       # il giorno del deposito


def test_purchase_before_first_deposit_leaves_negative_cash_like_pp(pp):
    ts = total_series(pp("2024-01-08"))                                                 # acquisto del 3/1 prima del versamento
    assert ts["liquidita"].min() == pytest.approx(-500)                                 # saldo di PP: negativo finché manca il versamento
    assert ts.iloc[-1]["liquidita"] == pytest.approx(1000 - 500 + 10)                   # poi coincide con PP, senza versamenti inventati
    assert ts.iloc[-1]["versato"] == pytest.approx(1000)
    assert ts.iloc[-1]["valore"] - ts.iloc[-1]["versato"] == pytest.approx(110)


def test_twr_ignores_deposits(pp):
    ts = total_series(pp())                                  # 1000 versati, 500 investiti che salgono del 20% + dividendo 10
    assert (ts["ritorno"].abs() < 0.5).all()
    assert ts["indice_twr"].iloc[-1] == pytest.approx(111.0, abs=0.5)     # (1000 + 100 + 10) / 1000, non influenzato dal versamento


def test_position_table_cost_and_pl(pp):
    p = position_table(pp()).iloc[0]
    assert p["value"] == pytest.approx(600) and p["cost"] == pytest.approx(500) and p["pl"] == pytest.approx(100)
    assert p["dividends"] == pytest.approx(10)


def test_exposure_sums_to_total_and_unclassified_is_explicit(pp):
    d = pp()
    ts, v = total_series(d), values_by_security(d)
    for dim in ("classe", "geografia", "rischio", "strumento", "emittente", "gestore"):
        e = R.exposure(d, v, ts["liquidita"], dim)
        assert (e.sum(axis=1) - ts["valore"]).abs().max() < 1e-6, dim
    e = R.exposure(d, v, ts["liquidita"], "classe")
    assert e.iloc[-1]["Azioni"] == pytest.approx(600) and e.iloc[-1][R.CASH] == pytest.approx(510)
    assert R.UNCL not in e.columns or e.iloc[-1][R.UNCL] == 0                          # s2 non è detenuto


@pytest.mark.parametrize("name,expected", [("B.T.P. Italia 22-30 Premio", "Stato italiano"), ("iShares MSCI EUROPE SRI", "BlackRock (iShares)"),
                                           ("Xtrackers II EUR OvernightRate Swap", "DWS (Xtrackers)"), ("CAMPARI", "Campari")])
def test_issuer_rules(name, expected):
    assert R.issuer_of(name) == expected


def test_projection_matches_compounding():
    s = R.project(1000, 0, 0.06, 5)
    assert s.iloc[-1] == pytest.approx(1000 * 1.06 ** 5, rel=1e-9)
    assert R.project(0, 100, 0.0, 1).iloc[-1] == pytest.approx(1200)
    assert R.project(1000, 100, 0.05, 3).is_monotonic_increasing


def test_concentration():
    c = R.concentration(pd.Series([50.0, 25.0, 25.0]))
    assert c["top1"] == 0.5 and c["n"] == 3 and c["n_eff"] == pytest.approx(1 / (0.25 + 0.0625 * 2))


def test_pension_account_is_not_liquidity(pp):
    d = pp(pension=True)
    ts = total_series(d)
    assert ts.iloc[-1]["pensione"] == pytest.approx(200) and ts.iloc[-1]["liquidita"] == pytest.approx(510)
    assert ts.iloc[-1]["valore"] == pytest.approx(600 + 510 + 200)
    assert ts.iloc[-1]["versato"] == pytest.approx(1200)                                # i versamenti al fondo sono versato
    e = R.exposure(d, values_by_security(d), ts["liquidita"], "classe", ts["pensione"])
    assert e.iloc[-1][R.PENS] == pytest.approx(200) and e.sum(axis=1).iloc[-1] == pytest.approx(ts.iloc[-1]["valore"])


@pytest.mark.parametrize("name,kind,expected", [
    ("B.T.P. Italia 22-30", ("Investito", "Obbligazione", "Governativo", "Italia"), "Governativi"),
    ("BNP Euro Corp Bond SRI", ("Investito", "Obbligazione", "Corporate"), "Societarie (corporate)"),
    ("INTESA SANPAOLO", ("Investito", "Azione", "Milano"), "Banche"),
    ("ENEL", ("Investito", "Azione", "Milano"), "Utilities"),
    ("Amundi STOXX Eur 600 Util UCITS", ("Investito", "Azione", "Europa"), "Utilities"),
    ("ENI", ("Investito", "Azione", "Milano"), "Energia"),
    ("UBS MSCI ACWI SRI", ("Investito", "Azione", "Globale"), "Azioni diversificate (fondi/ETF)"),
    ("INVESCO PHYSICAL GOLD ETC", ("Investito", "Materie Prime"), "Oro e materie prime"),
    ("Xtrackers II EUR OvernightRate Swap", ("Investito", "Monetari"), "Monetario")])
def test_issuer_type(name, kind, expected):
    assert R.issuer_type(name, kind) == expected


def test_restrict_rebases_contributions_and_twr(pp):
    full = total_series(pp())
    r = R.restrict(full, pd.Timestamp("2024-01-05"))
    assert r.index[0] == pd.Timestamp("2024-01-05") and r["indice_twr"].iloc[0] == 100.0
    assert r["versato"].iloc[0] == pytest.approx(r["valore"].iloc[0])                    # il valore iniziale è il capitale di partenza
    assert r["valore"].iloc[-1] - r["versato"].iloc[-1] == pytest.approx(full["valore"].iloc[-1] - full["versato"].iloc[-1]
                                                                         - (full.loc["2024-01-05", "valore"] - full.loc["2024-01-05", "versato"]))


def test_pension_split_goes_to_stocks_and_bonds(pp):
    d = pp(pension=True)
    ts, v = total_series(d), values_by_security(d)
    e = R.exposure(d, v, ts["liquidita"], "classe", ts["pensione"], split_pension=True)
    assert R.PENS not in e.columns
    assert e.iloc[-1]["Obbligazioni"] == pytest.approx(0.30 * 200) and e.iloc[-1]["Azioni"] == pytest.approx(600 + 0.70 * 200)
    assert e.sum(axis=1).iloc[-1] == pytest.approx(ts.iloc[-1]["valore"])
    e2 = R.exposure(d, v, ts["liquidita"], "rischio", ts["pensione"], split_pension=True)      # dimensioni senza scomposizione: invariato
    assert e2.iloc[-1][R.PENS] == pytest.approx(200)


def test_pension_is_italian_and_its_own_manager(pp):
    d = pp(pension=True)
    ts, v = total_series(d), values_by_security(d)
    g = R.exposure(d, v, ts["liquidita"], "gestore", ts["pensione"])
    assert g.iloc[-1]["Fondo Perseo Sirio"] == pytest.approx(200) and R.PENS not in g.columns
    a = R.exposure(d, v, ts["liquidita"], "geografia", ts["pensione"])
    assert a.iloc[-1]["Fondo pensione (Italia)"] == pytest.approx(200)
    assert a.sum(axis=1).iloc[-1] == pytest.approx(ts.iloc[-1]["valore"])
