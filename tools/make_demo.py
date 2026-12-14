"""Crea una cartella di dati DIMOSTRATIVI (portafoglio ideale, file in formato Portfolio Performance) per provare tutte le pagine
senza usare i propri dati, e per le immagini del README.

    python tools/make_demo.py            # crea ./demo
    STOCKCORR_HOME=demo streamlit run app.py

Serve internet (prezzi reali degli ETF da Yahoo Finance, salvati in demo/cache). Il portafoglio è inventato: versamenti mensili costanti,
acquisti ripartiti sui pesi obiettivo, un po' di liquidità, un piccolo fondo pensione. Non contiene dati personali.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path
from xml.sax.saxutils import escape

OUT = Path(sys.argv[1] if len(sys.argv) > 1 else "demo").resolve()
OUT.mkdir(parents=True, exist_ok=True)
os.environ["STOCKCORR_HOME"] = str(OUT)                     # prima di importare corrtool: i prezzi finiscono in demo/cache
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pandas as pd  # noqa: E402

from corrtool.prices import yahoo_prices  # noqa: E402

START, INITIAL, MONTHLY, INVEST_SHARE = "2022-01-03", 40_000, 1_500, 0.90
PENSION_MONTHLY = 250

# nome, isin, ticker, peso obiettivo (0 = candidato non in portafoglio), Kind, Sustainability, rischio 1-7, regione, tipo di titolo
SEC = [
    ("iShares MSCI ACWI SRI UCITS ETF", "IE00BDR55927", "AWSRIE.SW", 0.30, ("Investito", "Azione", "Globale"), ("A", "A"), 4, ("Globale",), "Exchange Traded Fund"),
    ("iShares MSCI Europe SRI UCITS ETF", "IE00B52VJ196", "IESE.MI", 0.10, ("Investito", "Azione", "Europa"), ("A", "A-"), 4, ("Europa",), "Exchange Traded Fund"),
    ("iShares Euro Aggregate Bond ESG UCITS ETF", "IE00B3DKXQ41", "IEAG.MI", 0.22, ("Investito", "Obbligazione", "Misto"), ("A", "A-"), 2, ("Europa",), "Exchange Traded Fund"),
    ("BNP Paribas Euro Corp Bond SRI Fossil Free 3-5Y ETF", "LU2008761053", "SRIC5.MI", 0.10, ("Investito", "Obbligazione", "Corporate"), ("A", "A"), 2, ("Europa",), "Exchange Traded Fund"),
    ("BNP Paribas Euro High Yield SRI Fossil Free ETF", "LU2244386053", "HYSRI.MI", 0.05, ("Investito", "Obbligazione", "Corporate"), ("B", "B+"), 3, ("Europa",), "Exchange Traded Fund"),
    ("Invesco Physical Gold ETC", "IE00B579F325", "SGLD.MI", 0.05, ("Investito", "Materie Prime"), ("ETC",), 4, ("Globale",), "Exchange Traded Fund"),
    ("Xtrackers EUR Overnight Rate Swap ETF", "LU0290358497", "XEON.MI", 0.08, ("Investito", "Monetari"), ("A", "A"), 1, ("Europa",), "Exchange Traded Fund"),
    # candidati: in Portfolio Performance con i prezzi aggiornati, ma non in portafoglio
    ("iShares $ Treasury Bond 3-7yr UCITS ETF", "IE00B3VWN393", "CSBGU7.MI", 0.0, ("Investito", "Obbligazione", "Governativo", "USA"), ("A", "A"), 3, ("America",), "Exchange Traded Fund"),
    ("iShares Euro Government Bond 7-10yr UCITS ETF", "IE00B1FZS830", "IBGM.MI", 0.0, ("Investito", "Obbligazione", "Governativo", "Euro"), ("A", "A"), 3, ("Europa",), "Exchange Traded Fund"),
]


def tree(items: list[tuple[tuple[str, ...], str]]) -> str:
    """Albero di classificazioni annidate: items = [(percorso, uuid)] → XML <children> con le assegnazioni (peso 100%)."""
    root: dict = {"__c": {}, "__u": []}
    for path, uid in items:
        cur = root
        for p in path:
            cur = cur["__c"].setdefault(p, {"__c": {}, "__u": []})
        cur["__u"].append(uid)

    def xml(n: dict, name: str) -> str:
        asg = "".join(f"<assignment><investmentVehicle><uuid>{u}</uuid></investmentVehicle><weight>10000</weight></assignment>" for u in n["__u"])
        ch = "".join(xml(c, k) for k, c in n["__c"].items())
        return f"<classification><name>{escape(name)}</name><assignments>{asg}</assignments><children>{ch}</children></classification>"
    return "<children>" + "".join(xml(c, k) for k, c in root["__c"].items()) + "</children>"


def main() -> None:
    px = {s[2]: yahoo_prices(s[2]) for s in SEC}
    end = min(p.index[-1] for p in px.values())
    start = pd.Timestamp(START)
    months = pd.date_range(start, end, freq="MS")
    uid = {s[2]: f"demo-{i + 1}" for i, s in enumerate(SEC)}

    def price_on(t: str, d: pd.Timestamp) -> float:
        s = px[t]
        s = s[s.index >= d]
        return float(s.iloc[0] if len(s) else px[t].iloc[-1])

    cash_tx, buy_tx, pens_tx = [], [], []
    n = 0
    for i, m in enumerate(months):
        dep = INITIAL if i == 0 else MONTHLY
        cash_tx.append((m, "DEPOSIT", dep, None))
        pens_tx.append((m, PENSION_MONTHLY))
        for name, isin, t, w, *_ in SEC:
            if w <= 0:
                continue
            amt = round(dep * INVEST_SHARE * w / sum(s[3] for s in SEC), 2)
            d = max(m, px[t].index[0])
            buy_tx.append((d, t, amt, amt / price_on(t, d)))
    sec_xml = "".join(
        f"<security><uuid>{uid[t]}</uuid><name>{escape(name)}</name><isin>{isin}</isin><tickerSymbol>{t}</tickerSymbol><currencyCode>EUR</currencyCode>"
        f"<prices>{''.join(f'<price t=\"{d:%Y-%m-%d}\" v=\"{int(round(v * 1e8))}\"/>' for d, v in px[t].items())}</prices></security>"
        for name, isin, t, *_ in SEC)
    acc_xml = ("<account><uuid>demo-a1</uuid><name>Conto corrente</name><transactions>"
               + "".join(f"<account-transaction><uuid>dc{i}</uuid><date>{d:%Y-%m-%d}T00:00</date><amount>{int(a * 100)}</amount><type>DEPOSIT</type></account-transaction>"
                         for i, (d, _, a, _) in enumerate(cash_tx))
               + "</transactions></account>"
               + "<account><uuid>demo-a2</uuid><name>Fondo pensione (demo)</name><transactions>"
               + "".join(f"<account-transaction><uuid>dp{i}</uuid><date>{d:%Y-%m-%d}T00:00</date><amount>{PENSION_MONTHLY * 100}</amount><type>DEPOSIT</type></account-transaction>"
                         for i, (d, _) in enumerate(pens_tx))
               + "</transactions></account>")
    ptx = "".join(
        f"<portfolio-transaction><uuid>db{i}</uuid><date>{d:%Y-%m-%d}T00:00</date><amount>{int(round(a * 100))}</amount><type>BUY</type>"
        f"<security><uuid>{uid[t]}</uuid></security><shares>{int(round(q * 1e8))}</shares></portfolio-transaction>"
        for i, (d, t, a, q) in enumerate(buy_tx))
    taxo = []
    for tname, pick in (("Kind", lambda s: s[4]), ("Sustainability", lambda s: s[5]), ("Rischio", lambda s: (str(s[6]),)),
                        ("Regioni", lambda s: s[7]), ("Tipo di Titolo", lambda s: (s[8],))):
        taxo.append(f"<taxonomy><name>{tname}</name><root><name>{tname}</name>{tree([(pick(s), uid[s[2]]) for s in SEC])}</root></taxonomy>")
    xml = ("<?xml version=\"1.0\" encoding=\"UTF-8\"?><client><baseCurrency>EUR</baseCurrency>"
           f"<securities>{sec_xml}</securities><accounts>{acc_xml}</accounts>"
           f"<portfolios><portfolio><uuid>demo-p1</uuid><name>Deposito</name><transactions>{ptx}</transactions></portfolio></portfolios>"
           f"<taxonomies>{''.join(taxo)}</taxonomies></client>")
    (OUT / "demo.xml").write_text(xml, encoding="utf-8")
    base = (Path(__file__).resolve().parents[1] / "config.example.yaml").read_text(encoding="utf-8")
    base = base.replace("portfolio_performance_file: null", f"portfolio_performance_file: {OUT / 'demo.xml'}")
    (OUT / "config.yaml").write_text(base, encoding="utf-8")
    print(f"Demo creata in {OUT}: {len(buy_tx)} acquisti, dal {START} al {end:%Y-%m-%d}.")
    print(f"Avvio:  STOCKCORR_HOME={OUT} streamlit run app.py")


if __name__ == "__main__":
    main()
