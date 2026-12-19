"""StockCorr: valuta se un titolo ha senso nel tuo portafoglio.   Avvio:  streamlit run app.py   (http://localhost:8501)"""
from __future__ import annotations

import html
from types import SimpleNamespace

import pandas as pd
import streamlit as st
import streamlit.components.v1 as components

import profiles
profiles.sync(st.session_state)       # utente attivo: va deciso PRIMA di importare corrtool/ui (la cartella dati è fissata all'import)

from corrtool import esg as E
from corrtool import etfinfo
from corrtool import history
from corrtool import size as Z
from corrtool import glossary as G
from corrtool import stats as S
from corrtool.config import (config_signature, is_example, load_config, portfolio_rows, save_isin_choice, set_portfolio_source,
                             save_portfolio, validate_portfolio, PORTFOLIO_PATH)
from corrtool import external as X
from corrtool.evaluate import CASH_KEY, FX_KEY, PORT_KEY, evaluate, load_portfolio, load_reference_prices
from corrtool.prices import to_eur, yahoo_info, yahoo_prices
from corrtool.quickview import quick_view, summarize
from corrtool.redundancy import suggest
from corrtool.resolve import is_isin, pick_best, resolve
from ui import charts
from ui import components as C
from ui import theme as T
from ui import optimize_page, recap_page, search_page

st.set_page_config(page_title="StockCorr", page_icon="📈", layout="wide", initial_sidebar_state="collapsed")
T.inject()


# ------------------------------------------------------------ dati (in cache)

@st.cache_data(ttl=6 * 3600, show_spinner="Scarico riferimenti e portafoglio...")
def _base_data(refresh_token: int, signature: tuple):
    """`signature` (impronta dei file di configurazione) serve solo come chiave di cache: se l'utente modifica
    config.yaml o il portafoglio, i dati si ricalcolano senza riavviare l'app."""
    cfg = load_config()
    refs, labels = load_reference_prices(cfg, refresh=refresh_token > 0)
    port, holdings, warns = load_portfolio(cfg, refresh=refresh_token > 0)
    return refs, labels, port, holdings, warns


def base_data(refresh_token: int):
    try:
        return _base_data(refresh_token, config_signature())
    except Exception as e:   # rete assente o ticker non più valido: messaggio chiaro invece di un errore tecnico
        st.error(f"Non riesco a caricare i prezzi di riferimenti e portafoglio: {e}\n\nControlla la connessione a "
                 "internet e i ticker in config.yaml / «Il mio portafoglio», poi premi «Riscarica tutti i prezzi».")
        st.stop()


@st.cache_data(ttl=6 * 3600, show_spinner=False)
def candidate_prices(ticker: str) -> tuple[pd.Series, dict]:
    cfg = load_config()
    return yahoo_prices(ticker, cfg.cache_max_age_hours), yahoo_info(ticker)


SUBJ: dict[str, tuple[pd.Series, dict]] = {}   # posizioni del portafoglio valutate «a ritroso» (serie e info)


def subj(ticker: str) -> tuple[pd.Series, dict]:
    """Serie e info del soggetto della scheda: una posizione del portafoglio oppure un titolo da Yahoo."""
    return SUBJ[ticker] if ticker in SUBJ else candidate_prices(ticker)


@st.cache_data(ttl=24 * 3600, show_spinner="Cerco l'ISIN su Yahoo Finance...")
def find(q: str):
    cfg = load_config()
    ticker, cands = resolve(q, cfg.known_isins)
    best = None
    if cands:
        def f(sym):
            s, info = candidate_prices(sym)
            return s, info.get("currency")
        best = pick_best(cands, f)
    return ticker, best, [(c.symbol, c.exchange, c.name) for c in cands]


# ------------------------------------------------------------ impostazioni di analisi
# Niente barra laterale: le impostazioni stanno nel riquadro «Impostazioni di analisi» della pagina «Cerca un titolo». I valori vivono in
# st.session_state (chiavi dei widget) e vengono riapplicati a `cfg` a ogni esecuzione, così valgono anche nelle altre pagine.

cfg = load_config()
if "refresh" not in st.session_state:
    st.session_state.refresh = 0

SETTING_KEYS = {"redundancy_threshold": "p_red", "require_spearman": "p_rob", "min_history_weeks": "p_min",
                "window_2y_weeks": "p_2y", "window_6m_days": "p_6m", "rolling_weeks": "p_roll"}
CFG_DEFAULTS = {attr: getattr(cfg, attr) for attr in SETTING_KEYS}            # default di config.yaml
if st.session_state.pop("reset_params", False):
    for k in [*SETTING_KEYS.values(), "conf"]:
        st.session_state.pop(k, None)
for k in [*SETTING_KEYS.values(), "conf"]:
    if k in st.session_state:
        st.session_state[k] = st.session_state[k]               # i widget non mostrati in questa pagina non perdono il valore
for attr, k in SETTING_KEYS.items():
    if k in st.session_state:
        setattr(cfg, attr, st.session_state[k])
cfg.alpha = 0.01 if st.session_state.get("conf", "99%") == "99%" else 0.05
cfg.add_weights = [0.05]   # indicatore fisso: effetto sulla volatilità con il 5% in portafoglio


def analysis_settings() -> None:
    """Riquadro chiuso con la prudenza dei test e i parametri di analisi (valgono per la sessione; i default sono in config.yaml)."""
    with st.expander("Impostazioni di analisi"):
        conf = st.segmented_control("Prudenza dei test statistici", ["99%", "95%"], default="99%", key="conf",
                                    help="Livello di confidenza dei test di significatività. 99% = più prudente: una "
                                         "correlazione conta solo se ha meno dell'1% di probabilità di essere casuale.") or "99%"
        cfg.alpha = 0.01 if conf == "99%" else 0.05
        c1, c2, c3 = st.columns(3)
        cfg.redundancy_threshold = c1.number_input(
            "Soglia di ridondanza (correlazione)", 0.30, 0.99, CFG_DEFAULTS["redundancy_threshold"], 0.01, key="p_red",
            help=G.TERMS["redundancy"].short)
        cfg.min_history_weeks = c2.number_input(
            "Storia minima (settimane)", 10, 520, CFG_DEFAULTS["min_history_weeks"], 1, key="p_min",
            help="Sotto questa soglia il titolo non viene valutato.")
        cfg.rolling_weeks = c3.number_input(
            "Correlazione mobile (settimane)", 8, 156, CFG_DEFAULTS["rolling_weeks"], 1, key="p_roll",
            help=G.TERMS["rolling"].short)
        c4, c5, c6 = st.columns(3)
        cfg.window_2y_weeks = c4.number_input(
            "Finestra lunga (settimane)", 26, 520, CFG_DEFAULTS["window_2y_weeks"], 1, key="p_2y",
            help="Colonna «Ultimi 2 anni»: rendimenti settimanali.")
        cfg.window_6m_days = c5.number_input(
            "Finestra breve (sedute)", 30, 504, CFG_DEFAULTS["window_6m_days"], 1, key="p_6m",
            help="Colonna «Ultimi 6 mesi»: rendimenti giornalieri.")
        cfg.require_spearman = c6.checkbox(
            "Richiedi conferma con Spearman", value=CFG_DEFAULTS["require_spearman"], key="p_rob",
            help="Un titolo è candidato solo se anche la correlazione di Spearman (sui ranghi) supera la soglia.")
        if st.button("Ripristina i default"):
            st.session_state.reset_params = True
            st.rerun()
        st.caption("I default sono in config.yaml. Le scelte qui valgono solo per questa sessione.")


def data_box() -> None:
    """Stato dei dati (portafoglio di esempio, file di Portfolio Performance, riferimenti) e ricarica dei prezzi: in «Il mio portafoglio»."""
    with C.box():
        C.section("Dati e prezzi", None, "Da dove arrivano i dati e come aggiornarli")
        if is_example():
            st.info("Stai usando un **portafoglio di esempio**: inserisci il tuo qui sotto.", icon="ℹ️")
        c1, c2 = st.columns([1, 2.4], vertical_alignment="center")
        if c1.button("Riscarica tutti i prezzi", width="stretch"):
            st.session_state.refresh += 1
            st.cache_data.clear()
        c2.markdown("<div class='kpi-s'>"
                    + (f"File Portfolio Performance: <b>{'trovato' if cfg.pp_file.exists() else 'NON trovato'}</b> · " if cfg.pp_file else "")
                    + "Riferimenti: " + ", ".join(r.key for r in cfg.references) + "</div>", unsafe_allow_html=True)


# ------------------------------------------------------------ pagina: valuta un titolo

PERIODS = {"1 anno": 1, "3 anni": 3, "5 anni": 5, "Massimo": None}
DEFAULT_PERIOD = "3 anni"   # periodo di partenza di confronto e giudizio
VERDICT_VERSION = 7         # da incrementare se cambia la regola dei verdetti: invalida la cache dei colori


CASH = "Liquidità"   # nome della serie di liquidità nei grafici di performance (da cfg.cash, di default XEON)
DOLLAR = "Dollaro in €"   # 1/EURUSD ribasato a 100: sale quando il dollaro si rafforza (nome usato anche in ui/charts.PERF_COL)


def perf_inputs(rep, years, refs, port):
    """Serie a confronto (titolo, portafoglio, ACWI, Euro Aggregate, liquidità) sulle date comuni, e relative misure."""
    series = {"Titolo": subj(rep.ticker)[0], "Portafoglio": port, "ACWI": refs[cfg.equity_reference]}
    if "EUROAGG" in refs:
        series["Euro Aggregate"] = refs["EUROAGG"]
    if CASH_KEY in refs:
        series[CASH] = refs[CASH_KEY]
    if FX_KEY in refs:      # solo contesto nel grafico: non entra in misure, giudizio e cattura
        series[DOLLAR] = refs[FX_KEY]
    df = S.aligned_window(series, years)
    if df.empty:
        return df, {}, {}
    cash = df[CASH] if CASH in df else None
    perfs = {k: S.perf_stats(df[k], cash if k != CASH else None) for k in df.columns if k != DOLLAR}
    bench = S.weekly_returns(df["ACWI"])
    caps = {k: S.capture(S.weekly_returns(df[k]), bench) for k in df.columns if k not in ("ACWI", CASH, DOLLAR)}
    return df, perfs, caps


def period_over(rep, years, refs, port, pool):
    """Misure del periodo del giudizio (correlazione con il portafoglio, effetto sul rischio, correlazione nei ribassi,
    sovrapposizione con i singoli titoli). `years` None = storico totale: stesse misure, senza ritaglio."""
    w = int(round(years * S.WEEKS_PER_YEAR)) if years else None
    prices = subj(rep.ticker)[0]
    cand = S.weekly_returns(prices)
    if w:
        cand = cand.tail(w)
    out = {"corr": S.corr_test(cand, S.weekly_returns(port), cfg.alpha),
           "effect": S.add_effect(port, prices, cfg.add_weights[0], w),
           "downside": S.downside_corr(cand, S.weekly_returns(refs[cfg.equity_reference]), cfg.alpha)}
    if pool:
        out["overlap"] = S.overlaps(prices, pool, cfg.alpha, w)
    return out


def role_info(rep, refs, port, perfs, years):
    """Ruolo del titolo e riferimento della sua classe. Posizioni: asset_class di config.yaml; candidati: dedotto dalla
    correlazione (azioni se segue ACWI, obbligazioni se segue l'Euro Aggregate, altrimenti altro)."""
    bond_key = "EUROAGG" if "EUROAGG" in refs else cfg.rates_reference
    kind = next((p.asset_class for p in cfg.portfolio if p.name == rep.ticker), None) if rep.ticker in SUBJ else None
    inferred = kind is None
    if inferred:
        r = S.weekly_returns(subj(rep.ticker)[0])
        ce = S.corr_test(r, S.weekly_returns(refs[cfg.equity_reference]), cfg.alpha)
        cb = S.corr_test(r, S.weekly_returns(refs[bond_key]), cfg.alpha)
        re_, rb = (ce.r if ce and ce.significant else 0.0), (cb.r if cb and cb.significant else 0.0)
        kind = "azioni" if re_ >= 0.5 and re_ >= rb else "obbligazioni" if rb >= 0.5 else "altro"
    if kind == "azioni":
        key, label, pkey = cfg.equity_reference, "ACWI", "ACWI"
    elif kind == "obbligazioni":
        key, label, pkey = bond_key, "Euro Aggregate", "Euro Aggregate"
    else:
        return {"kind": "altro", "ref": "", "inferred": inferred, "ref_perf": None, "ref_effect": None}
    w = int(round(years * S.WEEKS_PER_YEAR)) if years else None   # stesso periodo del titolo (None = storico totale)
    return {"kind": kind, "ref": label, "inferred": inferred, "ref_perf": perfs.get(pkey),
            "ref_effect": S.add_effect(port, refs[key], cfg.add_weights[0], w)}


def overlap_pool(name: str | None, holdings: dict) -> dict:
    """Titoli con cui confrontare la sovrapposizione: per una posizione solo quelli di peso uguale o maggiore (come
    nell'analisi di ridondanza il candidato da rivedere è il più piccolo: ACWI non è «duplicato» da Asia-Pac)."""
    wts = {p.name: p.weight for p in cfg.portfolio}
    if name is None or name not in wts:
        return holdings
    return {k: v for k, v in holdings.items() if k != name and wts.get(k, 0) >= wts[name]}


def judge(rep, years, refs, port, pool):
    """Giudizio completo su un periodo: serie, misure, ruolo, sei verdetti e sintesi. Unica funzione usata ovunque
    (scheda del titolo, posizioni a ritroso, colori del portafoglio): così i giudizi non possono divergere."""
    df, perfs, caps = perf_inputs(rep, years, refs, port)
    over = period_over(rep, years, refs, port, pool)
    role = role_info(rep, refs, port, perfs, years)
    vs = quick_view(rep, {"titolo": perfs.get("Titolo"), "portafoglio": perfs.get("Portafoglio")},
                    (caps.get("Titolo") or (None, None))[1], over, cfg.redundancy_threshold, role)
    return SimpleNamespace(df=df, perfs=perfs, caps=caps, over=over, role=role, vs=vs, summ=summarize(vs), years=years)


def overlap_alert(ov: list | None) -> None:
    """Avviso se il titolo si sovrappone a una posizione esistente: alto = warning, medio = nota."""
    if not ov:
        return
    thr = cfg.redundancy_threshold
    wts = {p.name: p.weight for p in cfg.portfolio}
    fmt = lambda n, c: f"**{C.esc(n)}** (r = {c.r:+.2f}" + (f", {wts[n]:.1f}% del portafoglio" if n in wts else "") + ")"
    hi = [(n, c) for n, c in ov if c.significant and c.r >= thr]
    mid = [(n, c) for n, c in ov if c.significant and thr - 0.2 <= c.r < thr][:3]
    if hi:
        st.warning("**Sovrapposizione:** si muove quasi come " + ", ".join(fmt(n, c) for n, c in hi[:3])
                   + ". Hai già un titolo che fa lo stesso lavoro: aggiungerlo aumenta poco la diversificazione "
                   "(la correlazione con il portafoglio nel suo insieme non basta a dirlo).", icon="⚠️")
    elif mid:
        st.info("Sovrapposizione parziale con " + ", ".join(fmt(n, c) for n, c in mid) + ".")


def stability_strip(rep, refs, port, pool, current) -> None:
    """Lo stesso giudizio sugli altri periodi: se cambia molto con il periodo, non è robusto."""
    cells, levels = [], []
    for lab, yrs in PERIODS.items():
        J = current if yrs == current.years else judge(rep, yrs, refs, port, pool)
        span = (J.df.index[-1] - J.df.index[0]).days / 365.25 if len(J.df) else 0.0
        if J.summ.level is None or (yrs and span < yrs - 0.1):
            cells.append(f"<span class='stab'><b>{lab}</b>{C.pill('n.d.', 'pill-nd')}</span>")
            continue
        levels.append(J.summ.level)
        cells.append(f"<span class='stab {'cur' if yrs == current.years else ''}'><b>{lab}</b>"
                     f"{C.pill(J.summ.text, 'pill-' + ('l' + str(J.summ.level)).replace('-', 'm'))}</span>")
    st.markdown("<div class='stabrow'><span class='kpi-l'>Lo stesso giudizio su altri periodi</span>" + "".join(cells) + "</div>",
                unsafe_allow_html=True)
    if len(levels) >= 2 and max(levels) - min(levels) >= 2:
        st.caption("⚠️ Il giudizio cambia molto con il periodo: non è robusto. Leggi i dettagli prima di decidere.")
    elif len(levels) >= 2:
        st.caption("Il giudizio è coerente tra i periodi disponibili.")


def summary_block(rep, refs, port, holdings, in_pf, isin=None, show_title=True):
    """Parte alta della scheda: chi è il titolo, giudizio (sintesi + sei verdetti), robustezza e numeri chiave."""
    cand = subj(rep.ticker)[1]
    if show_title:
        pills = C.pill(rep.ticker, "pill-accent") + C.pill(cand.get("currency") or "valuta n.d.") + \
            C.pill(f"{rep.weeks} settimane dal {rep.start:%d/%m/%Y}") + (esg_badges(isin, rep.name) if isin else "")
        st.markdown(f"<div class='page-title' style='font-size:1.25rem'>{C.esc(rep.name)}</div><div>{pills}</div>",
                    unsafe_allow_html=True)
    for w in rep.warnings:
        st.warning(w)
    pick = st.segmented_control("Periodo dell'analisi", list(PERIODS),
                                default=st.session_state.get("vperiod", DEFAULT_PERIOD) if in_pf else DEFAULT_PERIOD,
                                key=f"per_{rep.ticker}", help="Vale per giudizio, numeri chiave, grafici e misure di questa "
                                "scheda. Periodi lunghi = più dati e stime più stabili; periodi brevi = più rumore.") or DEFAULT_PERIOD
    if in_pf:
        st.session_state.vperiod = pick
    pool = overlap_pool(rep.ticker if in_pf else None, holdings)
    J = judge(rep, PERIODS[pick], refs, port, pool)
    if J.df.empty:
        st.warning("Il titolo non ha date in comune con portafoglio e riferimenti: impossibile valutarlo.")
        return J
    span = (J.df.index[-1] - J.df.index[0]).days / 365.25
    if PERIODS[pick] and span < PERIODS[pick] - 0.1:
        st.caption(f"Il titolo ha solo {span:.1f} anni di storia in comune con gli altri: il confronto parte da "
                   f"{J.df.index[0]:%d/%m/%Y}.")
    elif not PERIODS[pick]:
        st.caption(f"Storico totale in comune con gli altri: {span:.1f} anni, dal {J.df.index[0]:%d/%m/%Y}.")

    role = J.role
    role_txt = (f"Ruolo: {role['kind']}{' (dedotto dai dati)' if role['inferred'] else ''}"
                + (f"; rischio, rendimento per rischio e calo massimo si confrontano con {role['ref']}, "
                   "il riferimento della sua classe." if role["ref"] else "; confronti con il portafoglio."))
    with C.box():
        C.section("Ha senso nel tuo portafoglio?", ["quick"],
                  "Sei verdetti su cinque livelli, da sfavorevole a molto favorevole (passa il mouse su una scheda per la "
                  "regola). " + role_txt)
        C.verdicts(J.vs, J.summ)
        overlap_alert(J.over.get("overlap"))
        stability_strip(rep, refs, port, pool, J)

    be, bp, br = rep.beta_equity, rep.beta_port, rep.beta_rates
    e = J.over.get("effect")
    ci = lambda b: f"IC {1 - cfg.alpha:.0%} [{b.lo:+.2f}, {b.hi:+.2f}]" if b else ""
    C.kpis([
        ("Volatilità annua", f"{rep.vol:.1%}", "storico totale", G.TERMS["vol"].short, ("Grafici", "a-misure")),
        ("Beta azionario", f"{be.beta:+.2f}" if be else "–", ci(be), G.TERMS["beta"].short, ("Beta e rischio", "a-beta")),
        ("Beta portafoglio", f"{bp.beta:+.2f}" if bp else "–", ci(bp), G.TERMS["beta_port"].short, ("Beta e rischio", "a-beta")),
        ("Sensibilità ai tassi", f"{br.beta:+.2f}" if br else "–", ci(br), G.TERMS["beta_rates"].short, ("Beta e rischio", "a-beta")),
        ("Effetto sul rischio", f"{e.delta * 100:+.2f} pt" if e else "–",
         f"{e.vol_before:.2%} → {e.vol_after:.2%} al {e.weight:.0%} · {pick.lower()}" if e else "",
         G.TERMS["add_effect"].short, ("Grafici", "a-effetto")),
    ])
    return J


def tab_charts(rep, J):
    """Grafici e misure del periodo scelto nella parte alta della scheda."""
    df, perfs, caps = J.df, J.perfs, J.caps
    if df.empty:
        st.info("Nessun periodo in comune con portafoglio e riferimenti.")
        return
    with C.box():
        C.section("Performance a confronto", ["perf"],
                  f"100 € investiti il {df.index[0]:%d/%m/%Y}: titolo, portafoglio, azioni, obbligazioni e liquidità. "
                  "La linea verde tratteggiata è il dollaro in euro: sale quando il dollaro si rafforza")
        st.plotly_chart(charts.perf_chart(S.rebased(df)), width="stretch", key=f"perf_{rep.ticker}")

    left, right = st.columns([3, 2])
    with left, C.box():
        C.section("Cali dal massimo", ["maxdd"], "Distanza dal picco precedente", compact=True)
        st.plotly_chart(charts.drawdown_chart(df), width="stretch", key=f"dd_{rep.ticker}")
    with right, C.box():
        C.section("Lettura", None, "Valori sul periodo indicato in ogni frase", compact=True)
        for line in rep.reading():
            C.insight(line)
        if rep.beta_port:
            C.insight(G.read_beta_port(rep.beta_port))

    with C.box():
        C.section("Misure a confronto", ["cagr", "sharpe", "maxdd", "capture", "poswk"], anchor="a-misure", sub=
                  f"Stesso periodo e stesse date per tutte le serie; {cfg.cash.name if cfg.cash else 'la liquidità'} è la liquidità di riferimento")
        st.plotly_chart(charts.measures_chart(perfs, caps), width="stretch", key=f"meas_{rep.ticker}")
        with st.expander("Tabella completa delle misure"):
            C.perf_table(perfs, caps)
        st.caption("Prezzi in euro con dividendi reinvestiti (prezzi corretti di Yahoo): al netto dei costi interni "
                   "del fondo, prima di imposte e costi di negoziazione.")

    table = []
    for lab, effs in (("Storico", rep.effects_full), ("Ultimi 2 anni", rep.effects_2y)):
        for x in effs:
            table.append([lab, f"{x.weight:.0%}", f"{x.vol_before:.2%}", f"{x.vol_after:.2%}", f"{x.delta * 100:+.2f} punti"])
    if table:
        with C.box():
            C.section("Effetto sulla volatilità del portafoglio", ["add_effect"], anchor="a-effetto")
            C.simple_table(["Periodo", "Peso", "Vol. prima", "Vol. dopo", "Differenza"], table)


def tab_correlations(rep):
    with C.box():
        C.section("Correlazioni con i riferimenti", ["corr", "signif"],
                  "Storico totale e ultimi 2 anni su rendimenti settimanali, ultimi 6 mesi su giornalieri")
        C.corr_table(rep, cfg.alpha, PORT_KEY)
        st.caption(f"Grigio corsivo = non significativa al {1 - cfg.alpha:.0%}: da leggere come zero. "
                   "Passa il mouse su una cella per n, p e intervallo di confidenza.")
    if rep.downside:
        d = rep.downside
        C.insight(f"Nelle settimane in cui l'azionario scende la correlazione è {d.r:+.2f} su {d.n} settimane"
                  f"{'' if d.significant else ' (non significativa)'}.", warn=d.significant and d.r > 0.6)
    with C.box():
        C.section("Correlazione mobile", ["rolling", "downside"], f"Finestra di {cfg.rolling_weeks} settimane")
        st.plotly_chart(charts.rolling_chart(rep, cfg), width="stretch", key=f"roll_{rep.ticker}")


def tab_beta(rep, refs, port):
    eq_lab, rt_lab = rep.labels[cfg.equity_reference], rep.labels[cfg.rates_reference]
    eq_short = eq_lab.split(" (")[0]

    with C.box():
        C.section("Che cos'è il beta", ["beta"], "Spiegazione in breve, con i dati di questo titolo")
        left, right = st.columns([2, 3])
        with left:
            for line in G.BETA_PRIMER:
                st.markdown(line)
            st.markdown("**Come leggere il valore**")
            C.beta_scale()
        with right:
            fx_ok = FX_KEY in refs and getattr(rep, "beta_fx", None) is not None
            pick = st.segmented_control("Riferimento del grafico",
                                        [eq_short, "Tassi", "Portafoglio"] + (["Dollaro"] if fx_ok else []),
                                        default=eq_short, key=f"bsel_{rep.ticker}") or eq_short
            xs, b, xname = {eq_short: (refs[cfg.equity_reference], rep.beta_equity, eq_short),
                            "Tassi": (refs[cfg.rates_reference], rep.beta_rates, "Governativi 7-10"),
                            "Portafoglio": (port, rep.beta_port, "Portafoglio"),
                            "Dollaro": (refs.get(FX_KEY), getattr(rep, "beta_fx", None), "Dollaro in €")}[pick]
            y = S.weekly_returns(subj(rep.ticker)[0])
            st.plotly_chart(charts.beta_scatter(y, S.weekly_returns(xs), b, xname, rep.ticker),
                            width="stretch", key=f"bsc_{rep.ticker}_{pick}")
            C.insight(G.read_beta(b, xname, cfg.alpha))
            st.caption("Ogni punto è una settimana. La retta nera è il beta; la linea tratteggiata è il beta 1. "
                       "Più la retta nera è sotto la tratteggiata, più il titolo reagisce meno del riferimento.")

    with C.box():
        C.section("Beta rispetto ai riferimenti", ["beta", "beta_rates", "beta_port", "r2", "idio", "beta_fx"], anchor="a-beta", sub=
                  "Sui rendimenti settimanali, storico totale. La barra mostra l'intervallo: a destra dello 0 = si muove insieme")
        fxb = getattr(rep, "beta_fx", None)
        C.beta_table([(eq_lab, rep.beta_equity), (rt_lab, rep.beta_rates), ("Portafoglio attuale", rep.beta_port)]
                     + ([("Dollaro in euro (cambio)", fxb)] if FX_KEY in refs else []), cfg.alpha)
        C.insight(G.read_r2(rep.beta_equity, eq_short, rep.vol))
        C.insight(G.read_beta(rep.beta_rates, "i governativi 7-10 anni", cfg.alpha))
        C.insight(G.read_beta_port(rep.beta_port))
        if FX_KEY in refs:
            C.insight(G.read_fx(fxb, cfg.alpha))
    with C.box():
        C.section("Ribassi e rialzi dell'azionario", ["beta_asym", "downside"],
                  "Il beta azionario calcolato separatamente sulle settimane di calo e di rialzo")
        C.beta_table([("Settimane di ribasso", rep.beta_down), ("Settimane di rialzo", rep.beta_up)], cfg.alpha)
        C.insight(G.read_asym(rep.beta_down, rep.beta_up))
    with C.box():
        C.section("Azioni e tassi insieme", ["beta_joint"], "I due beta stimati nella stessa regressione")
        if rep.joint:
            C.beta_table([("Beta azionario (congiunto)", rep.joint[0]), ("Beta tassi (congiunto)", rep.joint[1])], cfg.alpha)
        C.insight(G.read_joint(*(rep.joint or (None, None)), rep.beta_equity, rep.beta_rates))


def tab_compare(reports):
    if len(reports) < 2:
        st.info("Inserisci più titoli separati da virgola per confrontarli.")
    win = st.segmented_control("Finestra", ["Totale", "Ultimi 2 anni", "Ultimi 6 mesi"], default="Ultimi 2 anni",
                               key="cmp_win") or "Ultimi 2 anni"
    attr = {"Totale": "full", "Ultimi 2 anni": "y2", "Ultimi 6 mesi": "m6"}[win]
    rows = []
    for rep in reports:
        d = getattr(rep.windows, attr)
        row = {"Titolo": f"{rep.name} ({rep.ticker})", "Vol.": f"{rep.vol:.1%}",
               "Beta azionario": f"{rep.beta_equity.beta:+.2f}" if rep.beta_equity else "–",
               "Beta portafoglio": f"{rep.beta_port.beta:+.2f}" if rep.beta_port else "–"}
        for k in rep.labels:
            c = d.get(k)
            row[k] = (f"{c.r:+.2f}" + ("" if c.significant else "°")) if c else "–"
        e = rep.effects_2y[-1] if rep.effects_2y else None
        row["Δ vol. portafoglio"] = f"{e.delta * 100:+.2f} ({e.weight:.0%})" if e else "–"
        rows.append(row)
    with C.box():
        st.dataframe(C.zebra(pd.DataFrame(rows)), hide_index=True, width="stretch")
        st.caption("° = non significativa. Δ vol. = variazione della volatilità annua del portafoglio (ultimi 2 anni).")


def build_matrix_series(reports, refs, port, holdings):
    ser, grp = {}, {}
    for rep in reports:
        k = f"★ {rep.ticker}"
        ser[k], grp[k] = subj(rep.ticker)[0], "Titolo valutato"
    cls = {p.name: T.CLASS_LABEL.get(p.asset_class, "Altro") for p in cfg.portfolio}
    for h, s_ in holdings.items():
        if h in SUBJ:
            continue
        k = f"{h} ({next((p.weight for p in cfg.portfolio if p.name == h), 0):.1f}%)"
        ser[k], grp[k] = s_, cls.get(h, "Altro")
    port_tickers = {p.ticker for p in cfg.portfolio if p.ticker}
    for r in cfg.references:
        if r.ticker not in port_tickers:
            k = f"rif. {r.key}"
            ser[k], grp[k] = refs[r.key], T.CLASS_LABEL.get(r.asset_class, "Altro")
    ser["Portafoglio"], grp["Portafoglio"] = port, "Portafoglio"
    return charts.group_sort(ser, grp), grp


def tab_matrix(reports, refs, port, holdings):
    period = st.segmented_control("Periodo", ["Storico completo", "Ultimi 2 anni"], default="Storico completo",
                                  key="mx_period") or "Storico completo"
    since = None if period == "Storico completo" else port.index.max() - pd.Timedelta(weeks=cfg.window_2y_weeks)
    ser, grp = build_matrix_series(reports, refs, port, holdings)
    with C.box():
        C.section("Matrice delle correlazioni", ["corr", "signif"])
        st.plotly_chart(charts.heatmap(ser, cfg.alpha, since, grp), width="stretch", key="mx_title")
        st.caption("Celle neutre in corsivo = non significative. Ogni coppia usa il periodo comune disponibile "
                   "(almeno 52 settimane).")


def candidate_box(rep, isin: str | None) -> None:
    """Pulsante «Aggiungi ai candidati di Interventi»: il titolo entra nel calcolo dei pesi solo se supera i controlli ESG e di storia."""
    with C.box():
        C.section("Usalo in «Interventi»", None, "Lo aggiunge ai candidati del calcolo dei pesi. Passa solo se SFDR art. 8/9 su justETF, "
                                                    "quotato in EUR e con almeno due anni di storia: il criterio ESG non si allenta.")
        if not isin:
            st.caption("Serve l'ISIN per controllare la sostenibilità: indicalo nella scheda «Profilo ESG» o cerca per ISIN.")
            return
        known = {c["isin"].upper() for c in X.user_candidates()} | {d["isin"].upper() for d in X.BUILTIN}
        if isin.upper() in known:
            st.success("Già tra i candidati di Interventi.")
            return
        c1, c2, c3 = st.columns([1.2, 2, 1.4], vertical_alignment="bottom")
        klass = c1.selectbox("Classe", ["azioni", "obbligazioni", "altro"], key=f"ck_{rep.ticker}")
        tema = c2.text_input("Tema (facoltativo)", key=f"ct_{rep.ticker}", placeholder="es. Salute, Bassa volatilità")
        if c3.button("Aggiungi ai candidati", key=f"ca_{rep.ticker}", type="primary"):
            d = {"isin": isin.upper(), "ticker": rep.ticker, "name": rep.name or rep.ticker, "klass": klass, "tema": tema.strip(),
                 "currency": (yahoo_info(rep.ticker).get("currency") or "EUR")}
            with st.spinner("Controllo SFDR su justETF e storia dei prezzi..."):
                ok, why = X.load([d])
            if ok:
                X.add_candidate(d)
                st.success("Aggiunto. Lo trovi in «Interventi», tra gli strumenti nuovi che il calcolo può proporre.")
            else:
                st.error("Non passa i controlli: " + "; ".join(why))


def page_evaluate():
    refs, labels, port, holdings, warns = base_data(st.session_state.refresh)
    C.page_title("Cerca un titolo",
                 "Trova candidati per categoria, oppure inserisci un ISIN: ti diciamo se ha senso aggiungerlo al tuo portafoglio, "
                 "e perché. Prima il giudizio, poi i dettagli.")
    analysis_settings()
    search_page.finder_box([p.isin for p in load_config().portfolio if p.isin])
    with C.box():
        hist = history.load()
        if hist:
            def _open(q):
                st.session_state.q_raw = q

            def _del(t):
                history.remove(t)

            def _clear():
                history.clear()

            c_t, c_x = st.columns([6, 1.3], vertical_alignment="center")
            c_t.markdown("<div class='kpi-l'>Ultimi titoli valutati</div>", unsafe_allow_html=True)
            c_x.button("Svuota tutto", key="hist_clear", on_click=_clear, type="tertiary")
            with st.container(horizontal=True, gap="xsmall", key="hist_row"):
                for i, d in enumerate(hist):
                    with st.container(horizontal=True, gap=None, key=f"hist_chip_{i}"):
                        st.button(f"{d.get('name') or d['ticker']} · {d['ticker']}", key=f"hist_o_{i}", on_click=_open, args=(d["query"],),
                                  help="Rivaluta questo titolo")
                        st.button("✕", key=f"hist_x_{i}", on_click=_del, args=(d["ticker"],), help="Togli dalla cronologia")
        q_raw = st.text_input("ISIN o ticker Yahoo (più titoli separati da virgola)", placeholder="IE00BJ5JNZ06, C3M.PA",
                              key="q_raw")
        queries = [q.strip() for q in q_raw.split(",") if q.strip()]
        reports = []
        isins: dict = {}
        for q in queries:
            try:
                ticker, best, cands = find(q)
            except Exception as e:
                st.error(f"{q}: ricerca su Yahoo Finance non riuscita ({type(e).__name__}). Controlla la connessione "
                         "o inserisci direttamente il ticker Yahoo.")
                continue
            chosen = best or ticker
            if cands:
                opts = [c[0] for c in cands]
                default = opts.index(chosen) if chosen in opts else 0
                col1, col2 = st.columns([4, 1], vertical_alignment="bottom")
                chosen = col1.selectbox(f"Quotazione per {q}", opts, index=default,
                                        format_func=lambda s: next(f"{c[0]} · {c[1]} · {c[2]}" for c in cands if c[0] == s),
                                        key=f"sel_{q}")
                if is_isin(q) and col2.button("Ricorda", key=f"save_{q}", help="Salva la scelta in isin_map.yaml"):
                    save_isin_choice(q, chosen)
                    st.toast(f"{q} → {chosen} salvato")
            if not chosen:
                st.error(f"{q}: nessuna quotazione trovata. Prova a inserire direttamente il ticker Yahoo.")
                continue
            held = next((p for p in cfg.portfolio if p.name in holdings and (
                (p.ticker and p.ticker == chosen) or (is_isin(q) and p.isin and p.isin.upper() == q.upper()))), None)
            if held:   # già in portafoglio: confrontarla con un portafoglio che la contiene darebbe correlazioni gonfiate
                st.info(f"**{held.name}** è già nel tuo portafoglio ({held.weight:.1f}%): confrontata con se stessa "
                        "darebbe un giudizio falsato. La valutazione corretta è «a ritroso», contro il portafoglio senza di lei.")
                if st.button("Valuta a ritroso →", key=f"held_{held.name}"):
                    st.session_state.pos = held.name
                    st.session_state.scroll_top = True
                    st.switch_page(PAGES["recap"])
                continue
            try:
                s, info = candidate_prices(chosen)
            except Exception as e:
                st.error(f"{q} ({chosen}): {e}")
                continue
            if info.get("currency") == "USD":
                s = to_eur(s, "USD")
                st.info(f"{chosen} è quotato in USD: i prezzi sono convertiti in EUR con il cambio EURUSD di Yahoo, quindi i rendimenti includono "
                        "il rischio di cambio (come per chi lo compra in euro).")
            elif info.get("currency") and info["currency"] != "EUR":
                st.warning(f"{chosen} è quotato in {info['currency']}: i rendimenti includono il cambio e non sono "
                           "confrontabili con i riferimenti in euro. Meglio una quotazione in EUR.")
            reports.append(evaluate(q, chosen, cfg, refs, labels, port, s, info.get("name")))
            isins[reports[-1].ticker] = q.upper() if is_isin(q) else isin_for_ticker(chosen)
            history.record(q, reports[-1].ticker, reports[-1].name or reports[-1].ticker)
    if not queries:
        st.info("Inserisci un ISIN per iniziare (per esempio IE00BJ5JNZ06).")
        return
    if not reports:
        return

    Js = {rep.ticker: summary_block(rep, refs, port, holdings, False, isins.get(rep.ticker)) for rep in reports}
    for rep in reports:
        isin_r = isins.get(rep.ticker)
        if isin_r or len(reports) == 1:
            if len(reports) > 1:
                st.markdown(f"**{rep.name}**")
            fund_card(rep.name, isin_r, rep.ticker)
        candidate_box(rep, isin_r)
    names = ["Grafici", "Correlazioni", "Beta e rischio", "Profilo ESG"] + (["Confronto"] if len(reports) > 1 else []) + ["Matrice"]
    tabs = dict(zip(names, st.tabs(names)))
    with tabs["Grafici"]:
        for rep in reports:
            if len(reports) > 1:
                st.markdown(f"**{rep.name}**")
            tab_charts(rep, Js[rep.ticker])
    with tabs["Correlazioni"]:
        for rep in reports:
            if len(reports) > 1:
                st.markdown(f"**{rep.name}**")
            tab_correlations(rep)
    with tabs["Beta e rischio"]:
        for rep in reports:
            if len(reports) > 1:
                st.markdown(f"**{rep.name}**")
            tab_beta(rep, refs, port)
    with tabs["Profilo ESG"]:
        for rep in reports:
            isin = isins.get(rep.ticker)
            if not isin:   # ticker senza ISIN noto: lo si può indicare a mano per avere TER e composizione
                typed = st.text_input(f"ISIN di {rep.name} (per TER, composizione e profilo ESG)", key=f"isin_{rep.ticker}",
                                      placeholder="es. IE00BJ5JNZ06")
                isin = typed.strip().upper() if is_isin(typed.strip()) else None
            esg_panel(rep.name, isin, rep.ticker, with_card=False)
    if "Confronto" in tabs:
        with tabs["Confronto"]:
            tab_compare(reports)
    with tabs["Matrice"]:
        tab_matrix(reports, refs, port, holdings)


# ------------------------------------------------------------ pagina: posizione (validazione a ritroso)

def position_rep(name, refs, labels, holdings, wts):
    """Report di una posizione valutata senza di lei nel portafoglio (pesi rinormalizzati) e portafoglio «senza»."""
    port_ex = S.portfolio_without(holdings, wts, name)
    SUBJ[name] = (holdings[name], {"currency": "EUR", "name": name})
    return evaluate(name, name, cfg, refs, labels, port_ex, holdings[name], name), port_ex


def position_summary(name, refs, labels, holdings, wts, period=DEFAULT_PERIOD):
    """Report e sintesi del colpo d'occhio (periodo scelto) di una posizione valutata senza di lei nel portafoglio."""
    rep, port_ex = position_rep(name, refs, labels, holdings, wts)
    J = judge(rep, PERIODS[period], refs, port_ex, overlap_pool(name, holdings))
    return rep, port_ex, J.summ


@st.cache_data(ttl=6 * 3600, show_spinner="Valuto le posizioni a ritroso...")
def _position_levels(refresh: int, signature: tuple, alpha: float, min_h: int, w2y: int, w6m: int, roll: int,
                     thr: float, period: str, version: int) -> dict[str, int | None]:
    """Livello (−2..+2) del colpo d'occhio di ogni posizione; i parametri servono solo come chiave di cache
    (tutto ciò che può cambiare il giudizio deve comparirvi)."""
    refs, labels, _, holdings, _ = base_data(refresh)
    wts = {p.name: p.weight for p in cfg.portfolio if p.name in holdings}
    out = {}
    for k in wts:
        try:
            out[k] = position_summary(k, refs, labels, holdings, wts, period)[2].level
        except Exception:
            out[k] = None
    SUBJ.clear()
    return out


def position_levels(refresh: int, period: str) -> dict[str, int | None]:
    return _position_levels(refresh, config_signature(), cfg.alpha, cfg.min_history_weeks, cfg.window_2y_weeks,
                            cfg.window_6m_days, cfg.rolling_weeks, cfg.redundancy_threshold, period, VERDICT_VERSION)


def isin_for_ticker(ticker: str) -> str | None:
    """ISIN noto per un ticker: da portafoglio, riferimenti e mappe ISIN→ticker (config.yaml, isin_map.yaml)."""
    for p in list(cfg.portfolio) + list(cfg.references):
        if p.ticker == ticker and p.isin:
            return p.isin.upper()
    return next((i for i, t in cfg.known_isins.items() if t == ticker), None)


def fund_card(name: str, isin: str | None, ticker: str | None, refresh: bool = False, boxed: bool = True) -> None:
    """Scheda del titolo: patrimonio o capitalizzazione, TER, lancio, volumi e composizione (prime partecipazioni, paesi, settori)."""
    import contextlib
    with (C.box() if boxed else contextlib.nullcontext()):
        if boxed:
            C.section("Scheda del titolo: dimensioni, costi e composizione",
                      sub="Da justETF e Yahoo Finance (patrimonio, TER, partecipazioni, paesi, settori).")
        if not isin and boxed:
            st.caption("Per TER e composizione serve l'ISIN: indicalo nella scheda «Profilo ESG».")
        info = etfinfo.get(isin, refresh=refresh) if isin else {}
        sz = Z.get(ticker, refresh=refresh) if ticker else {}
        items = []
        if sz.get("market_cap") and sz.get("type") == "EQUITY":
            cur = sz.get("currency") or ""
            items.append(("Capitalizzazione", f"{Z.fmt_money(sz['market_cap'])} {cur}".strip(),
                          Z.cap_class(sz["market_cap"]) or "", "Valore di borsa dell'azienda: prezzo × azioni. Micro < 0,3 mld, "
                          "small < 2, mid < 10, large < 200, mega oltre (miliardi)."))
        elif info.get("patrimonio_mln"):
            fc = Z.fund_class(info["patrimonio_mln"])
            items.append(("Patrimonio del fondo", Z.fmt_money(info["patrimonio_mln"] * 1e6) + " €",
                          f"fondo {fc[0]}" if fc else "", fc[1] if fc else "Patrimonio gestito dal fondo."))
        if info.get("ter") is not None:
            items.append(("TER annuo", f"{info['ter']:.2f}%".replace(".", ","), "",
                          "Costo annuo di gestione del fondo (Total Expense Ratio), già incluso nel prezzo: più è basso meglio è, a parità di indice."))
        if info.get("srri"):
            items.append(("Rischio (KID)", f"{info['srri']} su 7", "", "Indicatore sintetico di rischio del KID: 1 = molto basso, 7 = molto alto."))
        if info.get("lancio"):
            items.append(("Lanciato il", info["lancio"], "", "Data di lancio del fondo: più storia = dati più affidabili."))
        if sz.get("avg_volume"):
            items.append(("Volume medio", f"{sz['avg_volume']:,.0f}".replace(",", "."), "pezzi al giorno",
                          "Quantità media scambiata ogni giorno sulla borsa di riferimento: indica quanto è facile "
                          "comprare e vendere senza muovere il prezzo."))
        if items:
            C.kpis(items)
        if info.get("top"):
            meta = []
            if info.get("n_titoli"):
                meta.append(f"{info['n_titoli']} titoli" + (f", i primi 10 pesano {info['peso_top10']:.1f}%".replace(".", ",")
                                                         if info.get("peso_top10") else ""))
            if info.get("data"):
                meta.append(f"composizione al {info['data']}")
            st.markdown("<div class='kpi-s'>" + " · ".join(meta) + "</div>", unsafe_allow_html=True)
            cols = st.columns(3)
            for col, key, tit, color in ((cols[0], "top", "Prime 5 partecipazioni", T.ACCENT),
                                         (cols[1], "paesi", "Paesi", T.PAL["teal"]), (cols[2], "settori", "Settori", T.PAL["amber"])):
                col.markdown(f"<div class='sec-s' style='margin:6px 0 0'>{tit}</div>", unsafe_allow_html=True)
                col.plotly_chart(charts.share_bars(info[key][:5 if key == 'top' else 6], color), width="stretch",
                                 key=f"cmp_{key}_{name}_{int(boxed)}", config={"displayModeBar": False})
        elif isin:
            st.caption("Nessuna composizione disponibile su justETF (non è un ETF o la pagina non è raggiungibile).")


def esg_badges(isin: str | None, name: str, refresh: bool = False, fetch: bool = True) -> str:
    """Pillole ESG: etichetta SFDR (justETF) e rating inseriti a mano in esg.yaml. Senza `fetch` legge solo la cache."""
    if not isin:
        return C.pill("ESG: ISIN mancante")
    e = E.get_esg(isin, fetch=fetch, refresh=refresh)
    out = ""
    if e.sfdr is True:
        out += C.pill("SFDR art. 8/9 · sostenibile", "pill-l1")
    elif e.sfdr is False:
        out += C.pill("SFDR: non classificato sostenibile", "pill-lm1")
    else:
        out += C.pill("SFDR n.d." if fetch else "SFDR: non ancora letto", "pill-nd")
    m = e.manual or {}
    for k, lab in (("msci", "MSCI"), ("sustainalytics", "Sustainalytics"), ("morningstar", "Morningstar")):
        if m.get(k) not in (None, ""):
            out += C.pill(f"{lab}: {m[k]}", "pill-accent")
    return out


def esg_panel(name: str, isin: str | None, ticker: str | None = None, with_card: bool = True):
    with C.box():
        C.section("Profilo ESG, dimensioni e composizione", [], "Etichetta SFDR, dimensioni e composizione da justETF e Yahoo; rating (MSCI, Sustainalytics, Morningstar) da esg.yaml")
        if st.button("Aggiorna dati ESG", key=f"esg_ref_{name}"):
            st.session_state[f"esg_r_{name}"] = True
        refresh = st.session_state.pop(f"esg_r_{name}", False)
        st.markdown(esg_badges(isin, name, refresh), unsafe_allow_html=True)
        st.caption("L'etichetta SFDR (art. 8/9) dice che il prodotto dichiara criteri ESG: non è un punteggio e non "
                   "dice quanto sia «verde». Per un giudizio vero consulta i rating qui sotto e annotali in esg.yaml.")
        if with_card:
            fund_card(name, isin, ticker, refresh, boxed=False)
        if isin:
            st.markdown(" · ".join(f"[{k}]({v})" for k, v in E.links(isin, name).items()))


def page_position(name: str):
    refs, labels, port_full, holdings, warns = base_data(st.session_state.refresh)
    wts = {p.name: p.weight for p in cfg.portfolio if p.name in holdings}
    if name not in holdings:
        st.session_state.pop("pos", None)
        st.rerun()
    if st.button("← Torna al Recap", key="pos_back"):
        st.session_state.pop("pos", None)
        st.rerun()
    pos = next((p for p in cfg.portfolio if p.name == name), None)
    cls = T.CLASS_LABEL.get(pos.asset_class if pos else "altro", "Altro")
    C.page_title(name, "Validazione a ritroso: la posizione è valutata come se non fosse in portafoglio.")
    C.insight(f"Peso attuale: {wts[name]:.1f}% · classe: {cls}. Il «portafoglio» di questa pagina è quello senza "
              f"{name} ({len(wts) - 1} posizioni, pesi rinormalizzati): le misure rispondono a «se non l'avessi, avrebbe "
              "senso aggiungerlo?». Il peso di prova resta il 5%.")
    rep, port_ex = position_rep(name, refs, labels, holdings, wts)
    if st.session_state.pop("scroll_top", False):   # appena aperta dal clic: torna in cima
        components.html("<script>const m = window.parent.document.querySelector('[data-testid=\"stMain\"]');"
                        "if (m) m.scrollTo(0, 0);</script>", height=0)
    if pos and pos.isin:
        st.markdown(esg_badges(pos.isin, name), unsafe_allow_html=True)
    J = summary_block(rep, refs, port_ex, holdings, True, show_title=False)
    names = ["Grafici", "Correlazioni", "Beta e rischio", "Profilo ESG", "Matrice"]
    tabs = dict(zip(names, st.tabs(names)))
    with tabs["Grafici"]:
        tab_charts(rep, J)
    with tabs["Correlazioni"]:
        tab_correlations(rep)
    with tabs["Beta e rischio"]:
        tab_beta(rep, refs, port_ex)
    with tabs["Profilo ESG"]:
        esg_panel(name, pos.isin if pos else None, pos.ticker if pos else None)
    with tabs["Matrice"]:
        tab_matrix([rep], refs, port_ex, holdings)


# ------------------------------------------------------------ pagina: portafoglio

def portfolio_analysis(sections: tuple, show_period: bool = True) -> None:
    """Analisi delle posizioni (portafoglio da PP): `sections` ⊂ {posizioni, rischio, sovrapposizioni, esg, matrice}."""
    refs, labels, port, holdings, warns = base_data(st.session_state.refresh)
    if warns:
        with st.expander(f"Avvisi sul portafoglio ({len(warns)})"):
            for w in warns:
                st.write("• " + w)
    if show_period:
        period = st.segmented_control("Periodo per rischio e sovrapposizioni", ["Storico completo", "Ultimi 2 anni"],
                                      default="Storico completo", key="pa_period",
                                      help="Vale per il contributo al rischio, le sovrapposizioni e la matrice. I colori delle posizioni "
                                           "usano invece il «periodo del giudizio».") or "Storico completo"
    else:
        period = st.session_state.get("pa_period") or "Storico completo"
    last = None if period == "Storico completo" else cfg.window_2y_weeks
    since = None if last is None else port.index.max() - pd.Timedelta(weeks=last)
    wts = {p.name: p.weight for p in cfg.portfolio if p.name in holdings}
    cls = {p.name: T.CLASS_LABEL.get(p.asset_class, "Altro") for p in cfg.portfolio}
    sugg, pairs = suggest(holdings, wts, cfg.redundancy_threshold, cfg.alpha, since, last,
                          require_robust=cfg.require_spearman)
    risk = S.risk_contributions(holdings, wts, last, min_n=104)

    if "posizioni" in sections:
        with C.box():
            C.section("Le tue posizioni", None, anchor="p-pos", sub=
                      "Clicca una posizione per valutarla come se non l'avessi (validazione a ritroso)")
            vp = st.segmented_control("Periodo del giudizio sulle posizioni", list(PERIODS), key="vp_main",
                                      default=st.session_state.get("vperiod", DEFAULT_PERIOD),
                                      help="Periodo su cui si calcolano i cinque verdetti di ogni posizione: correlazione con il resto "
                                           "del portafoglio, effetto sul rischio, ribassi, rendimento per rischio, calo massimo.") or DEFAULT_PERIOD
            st.session_state.vperiod = vp
            order = sorted(wts, key=lambda k: -wts[k])
            lv = position_levels(st.session_state.refresh, vp)
            css = []
            for i, k in enumerate(order):
                if lv.get(k) is None:   # dati insufficienti: tratteggiato, distinto dal grigio pieno di «Dipende»
                    css.append(f".st-key-pos_{i} button {{background: transparent; color: {T.FAINT}; border: 1.5px dashed #9ca3af;}}")
                else:
                    full, bg, fg = T.LV[lv[k]]
                    css.append(f".st-key-pos_{i} button {{background: {bg}; color: {fg}; border: 1.5px solid {full};}}"
                               f".st-key-pos_{i} button:hover {{background: {full}; color: #fff; border-color: {full};}}")
            st.markdown("<style>" + "".join(css) + "</style>", unsafe_allow_html=True)
            cols = st.columns(4)
            for i, k in enumerate(order):
                if cols[i % 4].button(f"{k} · {wts[k]:.1f}%", key=f"pos_{i}", width="stretch"):
                    st.session_state.pos = k
                    st.session_state.scroll_top = True
                    st.rerun()
            st.markdown("<div class='kpi-s'>Colore = verdetto del colpo d'occhio a ritroso: "
                        + " ".join(f"<span class='pill pill-l{abs(l) if l >= 0 else 'm' + str(abs(l))}'>{t}</span>"
                                   for l, t in ((-2, "Non ha senso"), (-1, "Poco sensato"), (0, "Dipende"),
                                                (1, "Ha senso"), (2, "Ha molto senso")))
                        + " · bordo tratteggiato = dati insufficienti.</div>", unsafe_allow_html=True)

    if "rischio" in sections:
    if "cambio" in sections:
        with C.box():
            C.section("Esposizione al dollaro", ["beta_fx"], anchor="p-fx", sub=
                      "Quanto il valore in euro di ogni posizione e del portafoglio segue il cambio euro-dollaro")
            fx = refs.get(FX_KEY)
            ft = S.fx_exposure(holdings, wts, fx, cfg.alpha, last) if fx is not None else None
            if ft is None:
                st.info("Esposizione al cambio non calcolabile: serve la serie EUR/USD (rete) e almeno un anno di storia.")
            else:
                C.insight(G.read_fx_port(ft.port))
                t = ft.table.sort_values("peso", ascending=False)
                C.beta_table([(f"{k} · {r['peso']:.1f}%", ft.betas[k]) for k, r in t.iterrows()]
                             + [("Portafoglio", ft.port)], cfg.alpha)
                if ft.dropped:
                    st.caption("Esclusi perché con meno di un anno di storia: " + ", ".join(ft.dropped) + ".")
                st.caption("Beta ~1 = in dollari non coperto, ~0 = coperto o in euro. Misurato sui rendimenti settimanali in euro: "
                           "mostra cosa è successo davvero, non cosa dichiara il prodotto.")

        with C.box():
            C.section("Contributo al rischio", ["risk", "beta_port"], anchor="p-risk", sub=
                      "Quanta parte della varianza del portafoglio viene da ciascuna posizione, rispetto al suo peso")
            if risk is None:
                st.info("Dati insufficienti per stimare il contributo al rischio.")
            else:
                if risk.dropped:
                    st.caption(f"Stima su {risk.n} settimane. Escluse perché con meno di 2 anni di storia: " + ", ".join(risk.dropped) + ".")
                st.plotly_chart(charts.risk_bars(risk.table, cls), width="stretch", key="risk_bars")
                hot = risk.table[risk.table["rapporto"] > 1.5].sort_values("quota", ascending=False).head(3)
                cold = risk.table[risk.table["rapporto"] < 0.5].sort_values("quota").head(3)
                for k, r in hot.iterrows():
                    C.insight(G.read_risk(k, r["peso"], r["quota"]), warn=True)
                for k, r in cold.iterrows():
                    C.insight(G.read_risk(k, r["peso"], r["quota"]))
                with st.expander("Tabella completa"):
                    t = risk.table.sort_values("quota", ascending=False)
                    st.dataframe(C.zebra(pd.DataFrame({
                        "Posizione": t.index, "Peso %": t["peso"].round(1), "Quota di rischio %": t["quota"].round(1),
                        "Rischio/peso": t["rapporto"].round(2), "Beta verso portafoglio": t["beta_port"].round(2),
                        "Volatilità annua": (t["vol"] * 100).round(1)})), hide_index=True, width="stretch")

    if "sovrapposizioni" in sections:
        with C.box():
            C.section("Candidati da rivedere", ["redundancy", "spearman"], anchor="p-cand", sub=
                      f"Coppie con correlazione ≥ {cfg.redundancy_threshold:.2f}: si segnala la posizione più piccola. "
                      f"Periodo: {period.lower()} (si cambia nel Recap); le correlazioni sono su rendimenti settimanali.")
            st.caption(f"Analizzate {len(holdings)} posizioni su {len(cfg.portfolio)} · fonte del portafoglio: "
                       + ("Portfolio Performance" if cfg.portfolio_source == "pp" else "manuale (config.yaml / portfolio.yaml)")
                       + (f" · senza serie di prezzi: {', '.join(p.name for p in cfg.portfolio if p.name not in holdings)}"
                          if len(holdings) < len(cfg.portfolio) else ""))
            if not pairs:
                st.success(f"Nessuna coppia con correlazione ≥ {cfg.redundancy_threshold:.2f} nel periodo scelto.")
            elif not sugg:
                st.info("Nessun candidato: le coppie sopra soglia non superano il controllo con Spearman.")
            else:
                rows = [{"Da rivedere": f"{x.sell} ({x.weight_sell:.1f}%)", "Già coperto da": f"{x.keep} ({x.weight_keep:.1f}%)",
                         "Correlazione": f"{x.r:+.2f}", "Spearman": f"{x.rho:+.2f}" if x.rho is not None else "–",
                         "Robusta": "sì" if x.robust(cfg.redundancy_threshold) else "solo Pearson", "Settimane": x.n,
                         "Vol. portafoglio": (f"{x.vol_before:.2%} → {x.vol_after:.2%} ({x.delta * 100:+.2f} punti)"
                                              if x.delta is not None else "–")} for x in sugg]
                st.dataframe(C.zebra(pd.DataFrame(rows)), hide_index=True, width="stretch")
                st.caption("Vol. portafoglio = volatilità annua se il peso del candidato passa alla posizione che resta "
                           "(rendimenti settimanali, stesso periodo). «solo Pearson» = il valore sui ranghi è sotto soglia.")
            if pairs:
                with st.expander(f"Tutte le coppie sopra soglia ({len(pairs)})"):
                    st.dataframe(C.zebra(pd.DataFrame([{"A": f"{p.a} ({wts[p.a]:.1f}%)", "B": f"{p.b} ({wts[p.b]:.1f}%)",
                                                "Correlazione": f"{p.r:+.2f}",
                                                "Spearman": f"{p.rho:+.2f}" if p.rho is not None else "–",
                                                "Robusta": "sì" if p.robust(cfg.redundancy_threshold) else "solo Pearson",
                                                "Settimane": p.n} for p in pairs])), hide_index=True, width="stretch")

    if "esg" in sections:
        with C.box():
            C.section("Profilo ESG delle posizioni", [], "Etichetta SFDR da justETF e rating annotati in esg.yaml")
            load = st.button("Carica / aggiorna dati ESG da justETF", key="esg_all",
                             help="Legge la pagina justETF di ogni posizione (una richiesta ciascuna, poi in cache per 30 giorni).")
            rows = []
            for p in sorted(cfg.portfolio, key=lambda q: -q.weight):
                if p.name not in holdings:
                    continue
                rows.append(f"<tr><td>{C.esc(p.name)}</td><td>{p.weight:.1f}%</td>"
                            f"<td>{esg_badges(p.isin, p.name, refresh=load, fetch=load)}</td></tr>")
            st.markdown("<table class='tbl'><tr><th>Posizione</th><th>Peso</th><th>ESG</th></tr>" + "".join(rows)
                        + "</table>", unsafe_allow_html=True)
            st.caption("Titoli singoli (Campari, Iren), BTP e ETC sull'oro non hanno l'etichetta SFDR di justETF: per "
                       "loro serve un rating a mano in esg.yaml. L'etichetta SFDR non è un punteggio ESG.")

    if "matrice" in sections:
        with C.box():
            C.section("Matrice delle posizioni", ["corr", "signif"])
            ser = {f"{h} ({wts[h]:.1f}%)": s for h, s in holdings.items() if h in wts}
            grp = {f"{h} ({wts[h]:.1f}%)": cls.get(h, "Altro") for h in holdings if h in wts}
            st.plotly_chart(charts.heatmap(charts.group_sort(ser, grp), cfg.alpha, since, grp),
                            width="stretch", key="mx_port")


# ------------------------------------------------------------ pagina: guida

GUIDE = [
    ("Correlazioni", "Quanto due titoli si muovono insieme", ["corr", "signif", "spearman", "downside", "rolling"]),
    ("Beta e rischio azionario", "Quanto il titolo reagisce ai riferimenti", ["beta", "beta_rates", "r2", "idio",
                                                                              "beta_asym", "beta_joint", "beta_port"]),
    ("Performance", "Rendimento e cali", ["perf", "cagr", "maxdd", "sharpe", "capture", "poswk", "vol"]),
    ("Portafoglio", "Effetto sul rischio e sovrapposizioni", ["add_effect", "risk", "redundancy", "quick"]),
    ("Recap", "Il portafoglio reale nel tempo", ["versato", "twr", "srri", "neff", "scenario"]),
    ("Interventi", "Come riequilibrare il portafoglio", ["interventi", "overlap_port", "ai_bubble", "scenari"]),
]


def page_guide():
    C.page_title("Guida agli indicatori",
                 "Cosa misura ogni indicatore, come si legge e quali sono i suoi limiti. Gli stessi testi sono nel "
                 "pulsante «Come si legge» di ogni sezione.")
    for title, sub, keys in GUIDE:
        with C.box():
            C.section(title, None, sub)
            for k in keys:
                with st.expander(f"{G.TERMS[k].name} — {G.TERMS[k].short}"):
                    st.markdown(C.term_md(k).split("\n\n", 1)[1], unsafe_allow_html=True)


# ------------------------------------------------------------ pagina: il mio portafoglio (inserimento guidato)

CLASSES = ["azioni", "obbligazioni", "altro"]


def page_setup():
    C.page_title("Il mio portafoglio",
                 "Inserisci le tue posizioni: l'app costruisce il portafoglio con questi pesi e giudica ogni nuovo titolo "
                 "rispetto a lui. I dati restano sul tuo computer.")
    pp_ok = cfg.pp_file is not None and cfg.pp_file.exists()
    broker = pp_ok and cfg.pp_file.suffix.lower() in (".xls", ".xlsx")        # elenco titoli del broker invece di Portfolio Performance
    src_label = "Elenco titoli del broker (pesi reali)" if broker else "Portfolio Performance (pesi reali)"
    data_box()

    def _set_src():
        set_portfolio_source("pp" if st.session_state.pf_src == src_label else "manuale")
        st.cache_data.clear()
        st.session_state.pop("pf_df", None)
        st.session_state.refresh += 1

    st.radio("Da dove leggere il portafoglio", [src_label, "Manuale (lo scrivo io)"], horizontal=True,
             index=0 if cfg.portfolio_source == "pp" else 1, key="pf_src", on_change=_set_src, disabled=not pp_ok,
             help="Con Portfolio Performance le posizioni e i pesi sono quelli reali (titoli con quote > 0, fondo pensione escluso), "
                  "aggiornati a ogni apertura del file: Cerca un titolo, Recap e Interventi usano lo stesso portafoglio.")
    if not pp_ok:
        st.caption("Per leggere il portafoglio da Portfolio Performance imposta `portfolio_performance_file` in config.yaml.")
    for w_ in cfg.portfolio_warnings:
        st.warning(w_)
    if cfg.portfolio_source == "pp":
        with C.box():
            C.section("Posizioni lette dall'elenco titoli del broker" if broker else "Posizioni lette da Portfolio Performance", None,
                      "Nessuna modifica da fare qui: cambiano quando cambia il file (sostituisci titoli.xls con una nuova esportazione). I pesi sono sul valore dei titoli (liquidità esclusa)." if broker else
                      "Nessuna modifica da fare qui: cambiano quando cambia il file. I pesi sono sul valore dei titoli (liquidità e fondo pensione esclusi).")
            st.dataframe(C.zebra(pd.DataFrame([{"Posizione": p.name, "ISIN": p.isin, "Peso %": round(p.weight, 2), "Classe": p.asset_class}
                                       for p in cfg.portfolio])), hide_index=True, width="stretch")
            st.caption(f"{len(cfg.portfolio)} posizioni · file: {cfg.pp_file}")
        return
    if is_example():
        st.info("Ora vedi un **portafoglio di esempio**. Sostituisci le righe con le tue posizioni e premi «Salva».", icon="ℹ️")
    if "pf_df" not in st.session_state:
        st.session_state.pf_df = pd.DataFrame(portfolio_rows(cfg), columns=[
            "name", "isin", "ticker", "weight", "asset_class", "source", "pp_isin"])
        st.session_state.pf_ver = 0
    with C.box():
        C.section("Posizioni", None,
                  "Una riga per titolo. Basta nome, ISIN, peso (in %) e classe; il ticker Yahoo si può cercare dall'ISIN.")
        edited = st.data_editor(
            st.session_state.pf_df, num_rows="dynamic", hide_index=True, width="stretch",
            key=f"pf_ed_{st.session_state.pf_ver}",
            column_config={
                "name": st.column_config.TextColumn("Nome", required=True, help="Nome breve, unico (compare nei grafici)."),
                "isin": st.column_config.TextColumn("ISIN", help="12 caratteri, es. IE00BDR55927."),
                "ticker": st.column_config.TextColumn("Ticker Yahoo", help="Quotazione in EUR, es. IEAG.MI. Si può cercare dall'ISIN."),
                "weight": st.column_config.NumberColumn("Peso %", min_value=0.0, max_value=100.0, step=0.1, format="%.2f",
                                                        required=True, help="Quota del capitale. La somma dovrebbe fare circa 100."),
                "asset_class": st.column_config.SelectboxColumn("Classe", options=CLASSES, required=True,
                                                                help="Azioni, obbligazioni oppure altro (oro, commodity, monetario)."),
                "source": st.column_config.SelectboxColumn("Fonte prezzi", options=["yahoo", "pp"],
                                                           help="yahoo = da Yahoo Finance; pp = dal file di Portfolio Performance."),
                "pp_isin": st.column_config.TextColumn("ISIN in PP", help="Solo se diverso dall'ISIN ufficiale."),
            })
        rows = edited.where(edited.notna(), None).to_dict("records")
        for r in rows:
            r["source"] = r.get("source") or "yahoo"
        with st.expander("Opzioni avanzate: file di Portfolio Performance"):
            pp = st.text_input("Percorso del file .xml (facoltativo)", value=str(cfg.pp_file or ""),
                               help="Serve solo per titoli senza ticker Yahoo, come i BTP (fonte prezzi = pp). Il file è solo letto.")
        clean, errors, warns_ = validate_portfolio(rows)
        total = sum(r["weight"] for r in clean)
        c1, c2, c3 = st.columns([1.2, 1.2, 3], vertical_alignment="center")
        if c1.button("Trova i ticker dagli ISIN", help="Cerca su Yahoo il ticker delle righe con ISIN e senza ticker."):
            missing = [r for r in rows if r.get("isin") and not r.get("ticker") and r["source"] == "yahoo"]
            done = 0
            with st.spinner("Cerco i ticker..."):
                for r in missing:
                    try:
                        ticker, best, _ = find(str(r["isin"]).strip().upper())
                    except Exception:
                        continue
                    if best or ticker:
                        r["ticker"], done = best or ticker, done + 1
            st.session_state.pf_df = pd.DataFrame(rows, columns=st.session_state.pf_df.columns)
            st.session_state.pf_ver += 1
            st.session_state.pf_msg = f"Trovati {done} ticker su {len(missing)} da cercare. Controllali prima di salvare."
            st.rerun()
        if st.session_state.get("pf_msg"):
            st.info(st.session_state.pop("pf_msg"))
        save = c2.button("Salva portafoglio", type="primary", disabled=bool(errors))
        c3.markdown(f"<div class='kpi-s'>{len(clean)} posizioni · somma pesi <b>{total:.2f}%</b></div>", unsafe_allow_html=True)
        for e in errors:
            st.error(e)
        for w in warns_:
            st.warning(w)
        if save:
            save_portfolio(clean, pp.strip() or None, source="manuale")
            st.cache_data.clear()
            st.session_state.pop("pf_df", None)
            st.session_state.refresh += 1
            st.success("Portafoglio salvato. Scarico i prezzi alla prossima analisi.")
            st.rerun()
    if PORTFOLIO_PATH.exists():
        with st.expander("Tornare al portafoglio di config.yaml / di esempio"):
            st.caption("Elimina il file portfolio.yaml creato dall'app: tornano le posizioni scritte in config.yaml "
                       "(o quelle di esempio).")
            if st.button("Ripristina"):
                PORTFOLIO_PATH.unlink()
                st.cache_data.clear()
                st.session_state.pop("pf_df", None)
                st.rerun()


# ------------------------------------------------------------ navigazione

def page_recap():
    if st.session_state.get("pos"):                # valutazione a ritroso di una posizione (si apre cliccandola più sotto)
        return page_position(st.session_state.pos)
    recap_page.render(cfg)
    portfolio_analysis(("posizioni", "cambio", "rischio", "esg", "matrice"))


def open_title(isin: str, name: str) -> None:
    """Apre la scheda di un titolo: in portafoglio → valutazione a ritroso (Recap); altrimenti → «Cerca un titolo» con l'ISIN già inserito."""
    held = next((p for p in cfg.portfolio if (isin and p.isin and p.isin.upper() == str(isin).upper()) or p.name == name), None)
    if held:
        st.session_state.pos = held.name
        st.session_state.scroll_top = True
        st.switch_page(PAGES["recap"])
    st.session_state.q_raw = isin
    st.switch_page(PAGES["evaluate"])


def page_interventi():
    optimize_page.render(cfg, open_title)
    portfolio_analysis(("sovrapposizioni",), show_period=False)


PAGES = {
    "evaluate": st.Page(page_evaluate, title="Cerca un titolo", icon="🔎", url_path="valuta", default=True),
    "recap": st.Page(page_recap, title="Recap", icon="🧭", url_path="recap"),
    "interventi": st.Page(page_interventi, title="Interventi", icon="🛠️", url_path="interventi"),
    "setup": st.Page(page_setup, title="Il mio portafoglio", icon="✏️", url_path="mio-portafoglio"),
    "guide": st.Page(page_guide, title="Guida", icon="📖", url_path="guida"),
}
C.header()
C.profile_selector()
C.reset_boxes()
C.enable_links()
st.navigation(list(PAGES.values()), position="top").run()
