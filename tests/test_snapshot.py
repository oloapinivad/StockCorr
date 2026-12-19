"""Elenco titoli del broker (Excel) → portafoglio istantanea. Dati sintetici, senza rete e senza file reali."""
import numpy as np
import pandas as pd
import pytest

from corrtool import optimize as O
from corrtool import snapshot as SN
from corrtool.broker_xls import holdings_from_rows, parse_date, parse_number
from corrtool.ppdata import BROKER_EXT, total_series, values_by_security

HEAD = ["Titolo", "Isin", "Mercato", "Quantità", "PrezzoCaricoMedio", "ValutaPrezzoCaricoMedio", "UltimoPrezzo", "ValutaUltimoPrezzo",
        "PerditaProfittoAssoluto", "PerditaProfittoPercentuale", "Data", "Controvalore", "ValutaControvalore"]


def row(name, isin, mkt, q, cost, last, pl, val, cur="EUR"):
    return [name, isin, mkt, q, cost, "EUR", last, cur, pl, "0,00", "18/12/2026 - 17:45", val, cur]


TABLE = [["SOTTODEPOSITO: MARIA ROSSI"] + [""] * 12, ["CONTROVALORE SOTTODEPOSITO: 30.000,00"] + [""] * 12, HEAD,
         row("BTP 01 APR 28 3.4%", "IT0005521981", "MOT", "10.000,00", "100,00", "100,50", "50,00", "10.150,00"),
         row("AM MSCI WORLD SRI", "LU0000000001", "ETF+", "100,00", "100,00", "120,00", "2.000,00", "12.000,00"),
         row("XTRII EURO OVNI SWA", "LU0290358497", "ETF+", "50,00", "150,00", "150,00", "0,00", "7.850,00")]


def test_numeri_e_date_all_italiana():
    assert parse_number("5.000,00") == 5000.0 and parse_number("-132,79") == -132.79 and parse_number("1.195,01") == 1195.01
    assert parse_number(12.5) == 12.5 and parse_number("") is None and parse_number("n.d.") is None
    assert parse_date("18/12/2026 - 17:45") == pd.Timestamp(2026, 12, 18) and parse_date("boh") is None


def test_lettura_tabella():
    h = holdings_from_rows(TABLE)
    assert h.owner == "Maria Rossi" and h.declared_total == 30000.0 and h.asof == pd.Timestamp(2026, 12, 18)
    assert list(h.rows["isin"]) == ["IT0005521981", "LU0000000001", "LU0290358497"]
    assert h.total == pytest.approx(30000.0) and not h.warnings


def test_formato_sbagliato_da_messaggio_chiaro():
    with pytest.raises(ValueError, match="Titolo"):
        holdings_from_rows([["a", "b"], ["1", "2"]])
    with pytest.raises(ValueError, match="Mancano"):
        holdings_from_rows([["Titolo", "Isin"], ["x", "IT0005521981"]])


def test_righe_non_valide_e_duplicati_e_totale_diverso():
    t = [list(r) for r in TABLE]
    t[1][0] = "CONTROVALORE SOTTODEPOSITO: 35.000,00"
    t.append(row("TOTALE", "", "", "", "", "", "", "30.000,00"))                       # senza ISIN: ignorata con avviso
    t.append(row("AM MSCI WORLD SRI", "LU0000000001", "ETF+", "10,00", "100,00", "120,00", "200,00", "1.200,00"))   # stesso ISIN: sommato
    h = holdings_from_rows(t)
    assert len(h.rows) == 3 and h.rows.set_index("isin").loc["LU0000000001", "controvalore"] == pytest.approx(13200.0)
    assert any("senza ISIN" in w for w in h.warnings) and any("differisce" in w for w in h.warnings)


def test_classificazione_dal_nome():
    k = lambda n, i, info=None: SN.classify(n, i, "", info)["Kind"][0][0]
    assert k("BTP 01 APR 28 3.4%", "IT0005521981") == ("Investito", "Obbligazione", "Governativo", "Italia")
    assert SN.classify("BTP ITA SI GIU 31CUM", "IT0005713539")["Obbligazione"][0][0] == ("Inflazione",)
    assert k("XTRII EURO OVNI SWA", "LU0290358497") == ("Investito", "Monetari")
    assert k("WISDOM PH GOLD IN SE", "JE00B1VS3770") == ("Investito", "Materie Prime")
    assert k("AM FLT RT EUR CORP", "LU1681041114")[:3] == ("Investito", "Obbligazione", "Corporate")
    assert SN.classify("AM FLT RT EUR CORP", "LU1681041114")["Obbligazione"][0][0] == ("Mobile",)
    assert k("ISH $ TR BD 3-7Y ACC", "IE00B3VWN393") == ("Investito", "Obbligazione", "Governativo", "USA")
    assert k("ISH NASDAQ 100 ACC", "IE00B53SZB19") == ("Investito", "Azione", "USA")
    assert k("AM MSCI EM MKT SRI", "LU1861138961") == ("Investito", "Azione", "Emergenti")
    assert k("UBS MSCI ACWI SR A H", "IE00BDR55927") == ("Investito", "Azione", "Globale")


def test_rischio_e_sostenibilita_da_justetf():
    t = SN.classify("UBS MSCI ACWI SR A H", "IE00BDR55927", "", {"srri": 4, "sfdr": True})
    assert t["Rischio"][0][0] == ("4",) and t["Sustainability"][0][0][0] == "B"
    assert SN.classify("ISH NASDAQ 100 ACC", "IE00B53SZB19")["Sustainability"][0][0] == ("Unrated",)


def test_correzioni_dell_utente_vincono(tmp_path):
    f = tmp_path / "classificazione.yaml"
    f.write_text("LU0000000001:\n  kind: Azione/Europa\n  rischio: 6\n  nome: Mio fondo\n", encoding="utf-8")
    pp = SN.build(holdings_from_rows(TABLE), overrides_path=f)
    assert pp.taxonomies["Kind"]["LU0000000001"][0][0] == ("Investito", "Azione", "Europa")
    assert pp.taxonomies["Rischio"]["LU0000000001"][0][0] == ("6",) and pp.securities.loc["LU0000000001", "name"] == "Mio fondo"


def test_portafoglio_istantanea():
    series = {"AMW.MI": pd.Series(np.linspace(90, 119, 200), index=pd.date_range(end="2026-12-17", periods=200, freq="D"))}
    pp = SN.build(holdings_from_rows(TABLE), cash=2000.0, tickers={"LU0000000001": "AMW.MI"}, price_fn=lambda t: series[t])
    assert pp.snapshot and pp.owner == "Maria Rossi" and set(BROKER_EXT) == {".xls", ".xlsx"}
    v = values_by_security(pp).iloc[-1]
    assert v["IT0005521981"] == pytest.approx(10150.0)                    # BTP: il controvalore del file (include il rateo)
    assert v["LU0000000001"] == pytest.approx(12000.0)                    # ultimo prezzo = quello del file, non quello di Yahoo
    ts = total_series(pp).iloc[-1]
    assert ts["titoli"] == pytest.approx(30000.0) and ts["liquidita"] == pytest.approx(2000.0) and ts["valore"] == pytest.approx(32000.0)
    assert len(pp.prices["LU0000000001"]) > 100 and len(pp.prices["IT0005521981"]) == 1       # BTP: solo l'ultimo prezzo
    assert pp.broker.loc["LU0000000001", "pl_abs"] == 2000.0


def test_ticker_solo_in_euro_e_ricordati():
    from corrtool import resolve as R
    cands = [R.Candidate("AAA.L", "x", "LSE", "ETF"), R.Candidate("AAA.MI", "x", "MIL", "ETF")]
    saved = {}
    out = SN.resolve_tickers([("LU0000000001", "AM MSCI WORLD"), ("IT0005521981", "BTP 01 APR 28 3.4%"), ("XX0000000009", "ZZZ")], {},
                             search=lambda q: [{"symbol": c.symbol, "longname": "x", "exchange": c.exchange, "quoteType": "ETF"} for c in cands]
                             if q == "LU0000000001" else [],
                             fetch=lambda s: (pd.Series([1.0, 2.0, 3.0]) if s.endswith(".MI") else pd.Series([1.0]), "EUR" if s.endswith(".MI") else "JPY"),
                             save=lambda i, t: saved.update({i: t}))
    assert out == {"LU0000000001": "AAA.MI"} and saved == out              # BTP senza ticker; ISIN ignoto senza ticker; vince la quotazione in EUR


def _universe_con_btp():
    """Universo sintetico: due BTP senza storia + due ETF azionari/obbligazionari con storia."""
    h = holdings_from_rows(TABLE[:5] + [row("BTP 1 MAR 2032 1.65%", "IT0005094088", "MOT", "10.000,00", "95,00", "90,00", "-500,00", "9.000,00"),
                                         row("BNP EU CB SRI PA 3-5", "LU2008761053", "ETF+", "1.000,00", "9,00", "9,00", "0,00", "9.000,00")])
    rng = np.random.default_rng(1)
    idx = pd.date_range(end="2026-12-17", periods=1500, freq="D")
    mk = lambda mu, sd: pd.Series(100 * np.exp(np.cumsum(rng.normal(mu, sd, len(idx)))), index=idx)
    ser = {"A.MI": mk(0.0003, 0.01), "B.MI": mk(0.0001, 0.003)}
    return SN.build(h, tickers={"LU0000000001": "A.MI", "LU2008761053": "B.MI"}, price_fn=lambda t: ser[t])


def test_titoli_senza_storia_restano_nell_universo_ma_fuori_dalla_sovrapposizione():
    pp = _universe_con_btp()
    U = O.build_universe(pp, external=[], etfplus=False)
    btp = [k for k, n in U.meta["name"].items() if n.startswith("BTP")]
    assert len(btp) == 2 and U.meta.loc[btp, "proxy"].all() and not U.meta.loc[["LU0000000001", "LU2008761053"], "proxy"].any()
    assert U.meta["value"].sum() == pytest.approx(pp.broker["controvalore"].sum())          # nessun peso perso né rinormalizzato
    assert U.corr.loc[btp[0], btp[1]] > 0.99                                               # rendimenti presi dai simili: correlazione fittizia...
    w = U.w0
    assert O.duplicates(U, w, 0.8).empty and O.top_pairs(U, w).query("a.str.startswith('BTP') or b.str.startswith('BTP')").empty   # ...che non emerge


def test_ottimizzatore_non_tocca_i_titoli_senza_storia():
    pp = _universe_con_btp()
    U = O.build_universe(pp, external=[], etfplus=False)
    btp = tuple(k for k, n in U.meta["name"].items() if n.startswith("BTP"))
    r = O.optimize(U, O.Params(locked=btp, nobuy=btp, turnover=0.5, min_eur=0.0))
    w0 = U.w0
    for k in btp:
        assert r.w[k] == pytest.approx(w0[k], abs=1e-6)
