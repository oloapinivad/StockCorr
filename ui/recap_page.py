"""Pagina «Recap»: il portafoglio reale (da Portfolio Performance) nel tempo, per composizione e per rischio."""
from __future__ import annotations

import pandas as pd
import streamlit as st

from corrtool import glossary as G
from corrtool import recap as R
from corrtool.config import config_signature
from corrtool.ppdata import BROKER_EXT, load_pp, position_table, total_series, values_by_security

from . import components as C
from . import recap_charts as RC
from . import theme as T

DIMS = ["classe", "geografia", "rischio", "strumento", "emittente", "gestore"]
PERIODS = {"Tutto": None, "5 anni": 5, "3 anni": 3, "1 anno": 1}


def eur(x: float, sign: bool = False) -> str:
    s = f"{abs(x):,.0f}".replace(",", " ")
    return (("+" if x > 0 else "−" if x < 0 else "") if sign else ("−" if x < 0 else "")) + s + " €"


def pct(x: float | None, d: int = 1, sign: bool = False) -> str:
    return "–" if x is None or x != x else f"{x * 100:{'+' if sign else ''}.{d}f}%".replace("-", "−")


@st.cache_data(ttl=6 * 3600, show_spinner="Leggo Portfolio Performance...")
def recap_data(pp_file: str, mtime: float, signature: tuple) -> dict:
    """Tutto ciò che serve alla pagina; la chiave di cache contiene data del file e impronta della configurazione."""
    pp = load_pp(pp_file)
    start = R.start_date()
    ts = R.restrict(total_series(pp), start)
    vals = values_by_security(pp)
    vals = vals[vals.index >= ts.index[0]]
    expo = {d: R.exposure(pp, vals, ts["liquidita"], d, ts["pensione"]) for d in DIMS}
    for d in R.PENSION_LABELS:
        expo[d + "_pens"] = R.exposure(pp, vals, ts["liquidita"], d, ts["pensione"], split_pension=True)
    expo["tipo_obbl"] = R.exposure(pp, vals, ts["liquidita"], "tipo_obbl", ts["pensione"])
    pos = position_table(pp)
    return {"ts": ts, "expo": expo, "pos": pos, "year": R.yearly_table(pp, ts), "perf": R.perf_summary(ts),
            "last": vals.index[-1], "monthly": R.avg_monthly_contribution(ts), "n_trades": len(pp.trades)}


def _slice(df, years):
    return df if years is None else df[df.index >= df.index[-1] - pd.DateOffset(years=years)]


def render(cfg) -> None:
    snap = cfg.pp_file is not None and cfg.pp_file.suffix.lower() in BROKER_EXT
    C.page_title("Recap del portafoglio",
                 "Valore, composizione e rischio di oggi del portafoglio, dall'elenco titoli del broker (il file è solo letto)." if snap else
                 "Valore, composizione e rischio del portafoglio reale, ricostruiti dalle transazioni e dai prezzi di Portfolio "
                 "Performance (il file è solo letto). Le classificazioni sono quelle attuali dei titoli, applicate anche al passato.")
    if cfg.pp_file is None or not cfg.pp_file.exists():
        st.info("Serve il file di Portfolio Performance: imposta `portfolio_performance_file` in config.yaml o nelle opzioni "
                "avanzate di «Il mio portafoglio».", icon="ℹ️")
        return
    if cfg.pp_file.suffix.lower() in BROKER_EXT:           # elenco titoli del broker: una fotografia, senza storia
        render_snapshot(cfg)
        return
    try:
        D = recap_data(str(cfg.pp_file), cfg.pp_file.stat().st_mtime, config_signature())
    except Exception as e:
        st.error(f"Non riesco a leggere il file di Portfolio Performance: {e}")
        return
    ts, perf, pos = D["ts"], D["perf"], D["pos"]
    last = ts.iloc[-1]
    gain = last["valore"] - last["versato"]
    st.caption(f"Dal {ts.index[0]:%d/%m/%Y} al {D['last']:%d/%m/%Y} · {D['n_trades']} operazioni nel file · file: {cfg.pp_file.name} · "
               "il valore alla data di inizio è il capitale iniziale (cambia con `inizio` in recap.yaml)")

    C.kpis([
        ("Valore attuale", eur(last["valore"]), f"titoli {eur(last['titoli'])} · liquidità {eur(last['liquidita'])} · fondo pensione {eur(last['pensione'])}",
         "Titoli ai prezzi dell'ultimo giorno, liquidità sui conti e fondo pensione (saldo dei versamenti)", "r-valore"),
        ("Versato netto", eur(last["versato"]),
         f"valore al {ts.index[0]:%d/%m/%Y} {eur(ts['valore'].iloc[0])} + versato da allora {eur(last['versato'] - ts['versato'].iloc[0], True)}",
         G.TERMS["versato"].short, "r-valore"),
        (f"Utile dal {ts.index[0]:%d/%m/%Y}", eur(gain, True), pct(gain / last["versato"], 1, True) + " sul versato" if last["versato"] > 0 else "",
         "Valore attuale meno versato netto: guadagno maturato solo dalla data di inizio, non da sempre", "r-valore"),
        ("Rendimento annuo (TWR)", pct(perf["cagr"], 1, True), f"1 anno {pct(perf['r1y'], 1, True)} · 3 anni {pct(perf['r3y'], 1, True)}",
         G.TERMS["twr"].short, "r-rend"),
        ("Volatilità annua", pct(perf["vol"], 1), "da rendimenti settimanali", G.TERMS["vol"].short, "r-rischio"),
        ("Distanza dal massimo", pct(perf["dd_now"], 1), f"calo massimo {pct(perf['maxdd'], 1)}", G.TERMS["maxdd"].short, "r-rend"),
    ])

    # ---------------------------------------------------------------- valore nel tempo
    with C.box():
        C.section("Valore nel tempo", ["versato", "twr", "maxdd"], anchor="r-valore",
                  sub="Quanto vale il portafoglio, quanto ci hai messo e come hanno lavorato gli investimenti")
        per = st.segmented_control("Periodo", list(PERIODS), default="Tutto", key="rc_per") or "Tutto"
        y = PERIODS[per]
        t1, t2 = st.tabs(["Valore e versato", "Rendimento e cali (TWR)"])
        with t1:
            st.plotly_chart(RC.value_chart(_slice(ts[ts.index >= perf["start"]], y)), width="stretch", key="rc_value")
            st.caption(f"**Area colorata** = quanto vale oggi il portafoglio (titoli, liquidità, fondo pensione). **Linea nera** = i soldi messi, cioè il valore al "
                       f"{ts.index[0]:%d/%m/%Y} (capitale iniziale, che include i guadagni di prima) più i versamenti e meno i prelievi da allora. "
                       "Quando l'area sta sopra la linea hai guadagnato, e la distanza è l'utile in euro; passa il mouse sulla linea per leggerlo. "
                       "La linea sale solo con i versamenti: non cresce con i rendimenti. Se la liquidità è negativa (acquisti registrati prima del versamento) l'area scende sotto i titoli: il bordo alto è sempre il valore reale.")
        with t2:
            tw, dd = perf["twr"], perf["dd"]
            tw_s, dd_s = _slice(tw, y), _slice(dd, y)
            tw_s = tw_s / tw_s.iloc[0] * 100
            st.plotly_chart(RC.twr_chart(tw_s, dd_s), width="stretch", key="rc_twr")
            st.caption("Indice base 100 dall'inizio del periodo, senza l'effetto dei versamenti. La liquidità conta a rendimento zero.")

    # ---------------------------------------------------------------- composizione
    with C.box():
        C.section("Come è composto", ["srri"], anchor="r-comp",
                  sub="Oggi e nel tempo, secondo le tassonomie di Portfolio Performance (liquidità e fondo pensione sempre separati)")
        dim = st.segmented_control("Raggruppa per", DIMS, format_func=lambda d: {
            "classe": "Classe", "geografia": "Area geografica", "rischio": "Rischio 1-7", "strumento": "Strumento",
            "emittente": "Tipo di emittente", "gestore": "Gestore"}[d], default="classe", key="rc_dim") or "classe"
        split = False
        if dim in R.PENSION_LABELS:
            mix = R.pension_mix()
            split = st.toggle(f"Scomponi il fondo pensione ({mix['azioni']:.0%} azioni, {mix['obbligazioni']:.0%} obbligazioni)", key="rc_split",
                              help="Perseo Sirio, profilo bilanciato dinamico: il suo valore (versamenti accumulati) è ripartito tra azioni e "
                                   "obbligazioni. Il profilo si cambia con `fondo_pensione` in recap.yaml.")
        e = D["expo"][dim + "_pens" if split else dim]
        e = e[e.index >= perf["start"]]          # prima i valori sono troppo piccoli per una ripartizione sensata
        e = e[R.order_labels(dim, e.columns)] if dim == "rischio" else e
        now = e.iloc[-1]
        st.markdown("**Oggi**")
        st.plotly_chart(RC.donut(now, dim=dim), width="stretch", key=f"rc_donut_{dim}")
        st.markdown("**Nel tempo**")
        mode = st.segmented_control("Scala", ["% del totale", "Euro"], default="% del totale", key="rc_mode") or "% del totale"
        st.plotly_chart(RC.stack_chart(_slice(e, PERIODS[per]), mode == "% del totale", dim), width="stretch", key=f"rc_stack_{dim}")
        _change_table(e)
        for text, warn in _composition_insights(dim, now, D):
            C.insight(text, warn=warn)

    # ---------------------------------------------------------------- rischio
    with C.box():
        C.section("Rischio", ["srri", "vol", "neff"], anchor="r-rischio",
                  sub="Rischio dichiarato dei fondi, volatilità realizzata e concentrazione sulle posizioni")
        c1, c2 = st.columns(2)
        ar = R.avg_risk(D["expo"]["rischio"])
        with c1:
            st.markdown("**Rischio medio dei titoli (scala 1-7)**")
            st.plotly_chart(RC.line_chart(_slice(ar.dropna()[lambda x: x.index >= perf["start"]], PERIODS[per]), "Rischio medio", T.PAL["amber"], ".2f", [1, 7]),
                            width="stretch", key="rc_avgrisk")
        with c2:
            st.markdown("**Volatilità annua (finestra di 26 settimane)**")
            vr = perf["vol_roll"]
            st.plotly_chart(RC.line_chart(_slice(vr, PERIODS[per]) * 100, "Volatilità", T.PAL["indigo"], ".1f", None, "%"),
                            width="stretch", key="rc_vol")
        conc = R.concentration(pos.set_index("uuid")["value"])
        C.kpis([
            ("Rischio medio ora", f"{ar.dropna().iloc[-1]:.1f} / 7" if len(ar.dropna()) else "–", "media pesata, senza liquidità",
             G.TERMS["srri"].short),
            ("Posizioni aperte", str(conc["n"]), f"numero effettivo {conc['n_eff']:.1f}", G.TERMS["neff"].short),
            ("Prima posizione", pct(conc["top1"], 0), "del valore investito", G.TERMS["neff"].short),
            ("Prime cinque", pct(conc["top5"], 0), "del valore investito", G.TERMS["neff"].short),
        ])

    # ---------------------------------------------------------------- posizioni
    with C.box():
        C.section("Posizioni aperte", None, anchor="r-pos",
                  sub="Controvalore, peso sul valore investito e utile non realizzato (costo medio ponderato)")
        p = pos.sort_values("value", ascending=False)
        tot = p["value"].sum()
        C.simple_table(["Posizione", "Valore", "Peso", "Costo", "Utile non realizzato", "Cedole/dividendi incassati"],
                       [[r["name"], eur(r["value"]), pct(r["value"] / tot, 1), eur(r["cost"]),
                         f"{eur(r['pl'], True)} ({pct(r['pl_pct'], 1, True)})", eur(r["dividends"])] for _, r in p.iterrows()])

    # ---------------------------------------------------------------- anno per anno
    with C.box():
        C.section("Anno per anno", ["twr", "versato"], anchor="r-anni", sub="Versamenti, plusvalenze, rendimento e incassi di ogni anno")
        yr = D["year"]
        yr = yr[yr["twr"].notna() | (yr["versato"].abs() > 0)]
        st.plotly_chart(RC.yearly_chart(yr), width="stretch", key="rc_year")
        C.simple_table(["Anno", "Valore a fine anno", "Versato netto", "Plusvalenza", "Rendimento (TWR)", "Cedole e dividendi", "Imposte"],
                       [[str(a), eur(r["valore"]), eur(r["versato"], True), eur(r["plusvalenza"], True), pct(r["twr"], 1, True),
                         eur(r["incassi"]), eur(max(r["imposte"], 0))] for a, r in yr.iterrows()])
        st.caption("L'ultimo anno è parziale. Plusvalenza = variazione di valore − versato netto: include dividendi e cedole accreditati sul conto.")

    # ---------------------------------------------------------------- scenario
    with C.box():
        C.section("Dove stiamo andando", ["scenario"], anchor="r-scenario",
                  sub="Scenario aritmetico, non una previsione: cosa succede se versi e rendi come ipotizzato")
        AVG = {"1 anno": 1, "3 anni": 3, "5 anni": 5, "Massimo": None}
        stats = {k: R.window_averages(ts, perf["twr"], y, perf["start"]) for k, y in AVG.items()}
        ok = [k for k, v in stats.items() if v is not None]
        sel = st.segmented_control("Media storica su", ok, default="Massimo", key="rc_avg",
                                   help="Rendimento e versamento mensile di partenza = media del tuo portafoglio sulla finestra scelta. "
                                        "Le finestre più lunghe della storia disponibile non compaiono. Puoi comunque cambiare i valori a mano.") or "Massimo"
        cagr, mall, yrs_w = stats[sel]
        if st.session_state.get("rc_avg_applied") != sel:                # nuova finestra: i due campi ripartono dalla media storica
            st.session_state["rc_rate"] = round(min(max(cagr * 100, -5.0), 15.0), 1)
            st.session_state["rc_monthly"] = int(min(max(round(mall / 50) * 50, 0), 20000))
            st.session_state["rc_avg_applied"] = sel
        st.caption(" · ".join(f"{k}: {pct(v[0], 1, True)} l'anno, {eur(v[1])} al mese" for k, v in stats.items() if v is not None))
        a, b, c = st.columns(3)
        rate = a.slider("Rendimento annuo ipotizzato", -5.0, 15.0, step=0.1, format="%.1f%%", key="rc_rate",
                        help=f"Predefinito: rendimento annuo medio (TWR) sulla finestra «{sel}»: {pct(cagr, 1)}.") / 100
        monthly = b.number_input("Versamento mensile (€)", 0, 20000, step=50, key="rc_monthly",
                                 help=f"Predefinito: media mensile dei versamenti netti sulla finestra «{sel}»: {eur(mall)} al mese.")
        years = c.slider("Orizzonte (anni)", 1, 30, 10, key="rc_years")
        v0 = float(last["valore"])
        base, lo, hi = (R.project(v0, monthly, rate + d, years) for d in (0, -0.02, 0.02))
        contrib = v0 + monthly * 12 * years
        C.kpis([
            (f"Valore fra {years} anni", eur(base.iloc[-1]), f"fascia {eur(lo.iloc[-1])} – {eur(hi.iloc[-1])}", G.TERMS["scenario"].short),
            ("Di cui versamenti", eur(contrib), f"{eur(monthly * 12 * years)} nuovi", "Valore attuale più i nuovi versamenti"),
            ("Di cui rendimento", eur(base.iloc[-1] - contrib), pct((base.iloc[-1] - contrib) / base.iloc[-1], 0) + " del totale",
             "Quanto aggiunge il rendimento ipotizzato"),
        ])
        st.plotly_chart(RC.projection_chart(_slice(ts["valore"], 5), base, lo, hi), width="stretch", key="rc_proj")
        st.caption("Di default rendimento e versamento mensile sono la media storica del tuo portafoglio; puoi cambiarli. Rendimento costante, nessuna imposta: i rendimenti reali variano da anno ad anno.")


def _change_table(e: pd.DataFrame) -> None:
    """Peso oggi contro un anno fa e contro l'inizio del 2022, per vedere dove si sta spostando il portafoglio."""
    sh = e.div(e.sum(axis=1).where(lambda s: s > 0), axis=0)
    now = sh.iloc[-1]
    ref = sh[sh.index <= sh.index[-1] - pd.DateOffset(years=1)]
    if ref.empty:
        return
    before = ref.iloc[-1].reindex(now.index).fillna(0.0)
    rows = []
    for k in now.index:
        if now[k] < 0.0005 and before[k] < 0.0005:
            continue
        d = (now[k] - before[k]) * 100
        rows.append([str(k), eur(e.iloc[-1][k]), pct(now[k], 1), pct(before[k], 1), f"{d:+.1f} pt".replace("-", "−")])
    C.simple_table(["", "Valore", "Peso oggi", "Peso 1 anno fa", "Variazione"], rows)


def _composition_insights(dim: str, now: pd.Series, D: dict) -> list[tuple[str, bool]]:
    w = (now / now.sum()).sort_values(ascending=False)
    out = []
    liq = float(w.get(R.CASH, 0.0))
    if liq >= 0.15 and dim == "classe":
        out.append((f"Il {liq:.0%} del patrimonio è in liquidità: tiene bassa la volatilità ma, restando ferma, rende meno degli investimenti.", False))
    inv = w.drop([R.CASH, R.UNCL, R.PENS, *R.PENS_AS.values()], errors="ignore")
    if dim == "gestore" and len(inv):
        top = inv.index[0]
        if inv.iloc[0] >= 0.15:
            out.append((f"{top} pesa il {inv.iloc[0]:.0%} del patrimonio: più fondi dello stesso gestore sono prodotti diversi, ma legano la "
                        "scelta a un solo emittente.", inv.iloc[0] >= 0.25))
    if dim == "geografia" and "Italia" in w and w["Italia"] > 0.1:
        out.append((f"L'Italia pesa il {w['Italia']:.0%} (BTP, azioni e fondi italiani): più di quanto pesi nel mondo azionario.", False))
    if w.get(R.UNCL, 0) > 0.02:
        out.append((f"Il {w[R.UNCL]:.0%} non ha questa classificazione in Portfolio Performance: assegnala nelle tassonomie per completare il quadro.", False))
    return out


@st.cache_data(ttl=6 * 3600, show_spinner="Leggo l'elenco titoli e i prezzi...")
def snapshot_data(path: str, mtime: float, signature: tuple) -> dict:
    pp = load_pp(path)
    vals = values_by_security(pp).iloc[-1:]
    ts = total_series(pp).iloc[-1:]
    expo = {d: R.exposure(pp, vals, ts["liquidita"], d, ts["pensione"]) for d in DIMS}
    expo["tipo_obbl"] = R.exposure(pp, vals, ts["liquidita"], "tipo_obbl", ts["pensione"])
    pos = position_table(pp)
    br = pp.broker
    pos["pl"] = [float(br.loc[i, "pl_abs"]) if i in br.index and pd.notna(br.loc[i, "pl_abs"]) else p for i, p in zip(pos["isin"], pos["pl"])]
    pos["pl_pct"] = [float(br.loc[i, "pl_pct"]) / 100 if i in br.index and pd.notna(br.loc[i, "pl_pct"]) else p for i, p in zip(pos["isin"], pos["pl_pct"])]
    sec = pp.securities.set_index("isin") if "isin" in pp.securities else pp.securities
    return {"ts": ts, "expo": expo, "pos": pos, "asof": pp.asof, "owner": pp.owner, "warnings": list(pp.warnings),
            "hist": {r["isin"]: len(pp.prices.get(u, [])) for u, r in pp.securities.iterrows()}}


def render_snapshot(cfg) -> None:
    """Recap per un portafoglio letto da un elenco titoli del broker: valore, composizione e rischio di OGGI. Niente rendimento nel tempo,
    versato, anno per anno o proiezione (il file non ha operazioni né storia: inventarli sarebbe sbagliato)."""
    try:
        D = snapshot_data(str(cfg.pp_file), cfg.pp_file.stat().st_mtime, config_signature())
    except Exception as e:
        st.error(f"Non riesco a leggere l'elenco titoli: {e}")
        return
    ts, pos = D["ts"].iloc[-1], D["pos"]
    for w in D["warnings"]:
        C.insight(w, warn=True)
    st.caption(f"Fotografia al {D['asof']:%d/%m/%Y} da {cfg.pp_file.name}. Il file non contiene operazioni né storia: rendimento nel tempo, versato e "
               "anno per anno non ci sono. La liquidità non è nel file: si indica con `cash_eur` nel config del profilo.")
    gain = float(pos["pl"].sum())
    C.kpis([
        ("Valore attuale", eur(ts["valore"]), f"titoli {eur(ts['titoli'])} · liquidità {eur(ts['liquidita'])}", "Titoli ai prezzi dell'ultimo giorno più la liquidità indicata", "r-comp"),
        ("Utile non realizzato", eur(gain, True), pct(gain / float(pos["cost"].sum()), 1, True) + " sul costo" if pos["cost"].sum() > 0 else "",
         "Come dichiarato dal broker: valore meno prezzo di carico medio", "r-pos"),
        ("Posizioni", str(len(pos)), "titoli in portafoglio", G.TERMS["neff"].short, "r-rischio"),
    ])
    with C.box():
        C.section("Come è composto", ["srri"], anchor="r-comp", sub="Oggi, secondo le classificazioni dedotte dal nome e da justETF (correggibili in classificazione.yaml)")
        dim = st.segmented_control("Raggruppa per", DIMS, format_func=lambda d: {
            "classe": "Classe", "geografia": "Area geografica", "rischio": "Rischio 1-7", "strumento": "Strumento",
            "emittente": "Tipo di emittente", "gestore": "Gestore"}[d], default="classe", key="rc_dim") or "classe"
        e = D["expo"][dim]
        e = e[R.order_labels(dim, e.columns)] if dim == "rischio" else e
        now = e.iloc[-1]
        st.plotly_chart(RC.donut(now, dim=dim), width="stretch", key=f"rc_donut_{dim}")
        for text, warn in _composition_insights(dim, now, D):
            C.insight(text, warn=warn)
    with C.box():
        C.section("Rischio", ["srri", "neff"], anchor="r-rischio", sub="Rischio dichiarato dei fondi (scala 1-7) e concentrazione sulle posizioni")
        ar = R.avg_risk(D["expo"]["rischio"])
        conc = R.concentration(pos.set_index("uuid")["value"])
        C.kpis([
            ("Rischio medio ora", f"{ar.dropna().iloc[-1]:.1f} / 7" if len(ar.dropna()) else "–", "media pesata, senza liquidità", G.TERMS["srri"].short),
            ("Posizioni aperte", str(conc["n"]), f"numero effettivo {conc['n_eff']:.1f}", G.TERMS["neff"].short),
            ("Prima posizione", pct(conc["top1"], 0), "del valore investito", G.TERMS["neff"].short),
            ("Prime cinque", pct(conc["top5"], 0), "del valore investito", G.TERMS["neff"].short),
        ])
    with C.box():
        C.section("Posizioni aperte", None, anchor="r-pos", sub="Controvalore, peso e utile non realizzato dichiarati dal broker")
        p = pos.sort_values("value", ascending=False)
        tot = p["value"].sum()
        C.simple_table(["Posizione", "Valore", "Peso", "Costo", "Utile non realizzato", "Storia prezzi"],
                       [[r["name"], eur(r["value"]), pct(r["value"] / tot, 1), eur(r["cost"]),
                         f"{eur(r['pl'], True)} ({pct(r['pl_pct'], 1, True)})",
                         f"{D['hist'].get(r['isin'], 0) // 52} anni" if D['hist'].get(r['isin'], 0) > 1 else "solo ultimo prezzo"] for _, r in p.iterrows()])
        st.caption("«Solo ultimo prezzo»: titolo senza quotazione utilizzabile su Yahoo (es. BTP): conta nel valore e nella composizione, non nelle correlazioni. "
                   "Per associare un ticker a mano: `isin_map.yaml` del profilo.")
