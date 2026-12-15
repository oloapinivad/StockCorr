"""Scheda «Monitor dai massimi» in «Interventi»: calo delle azioni mondiali dal massimo, gradini di acquisto con la liquidità, ribilanciamento.
`prepare()` calcola tutto senza disegnare (serve PRIMA dei cursori di Interventi, che il flag può impostare); `card()` disegna la scheda dopo i cursori.
La logica sta in `corrtool/monitor.py` (testata); qui solo dati e presentazione."""
from __future__ import annotations

import re
from dataclasses import dataclass, field, replace

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from corrtool import monitor as M
from corrtool import optimize as O
from corrtool.config import config_signature
from corrtool.ppdata import load_pp
from corrtool.prices import instrument_prices

from . import components as C
from . import recap_charts as RC
from .recap_page import eur, pct


def num(x: float, d: int = 1, sign: bool = False) -> str:
    return f"{x:{'+' if sign else ''},.{d}f}".replace(",", " ").replace("-", "−")

STATUS_TXT = {
    "nessuno": "Nessun gradino scattato: il mercato è vicino al massimo. Niente da fare con la liquidità, se non tenerla.",
    "attivo": "Gradino scattato: secondo le tue regole puoi investire parte della liquidità spendibile.",
    "completato": "Quanto sbloccato dai gradini scattati è già stato investito. Si riparte al prossimo gradino.",
    "riserva": "Gradino scattato, ma la liquidità è tutta nella riserva (che non si tocca): niente da investire.",
}


@st.cache_data(ttl=6 * 3600, show_spinner="Leggo i prezzi del mercato...")
def _prices(signature: tuple, key: str):
    """Nome e prezzi dell'indice azionario di riferimento (cache legata alla configurazione)."""
    from corrtool.config import load_config
    cfg = load_config()
    ref = next(r for r in cfg.references if r.key == key)
    return ref.name, instrument_prices(ref, cfg)


@st.cache_data(ttl=6 * 3600)
def _backtest(signature: tuple, key: str, levels: tuple, shares: tuple) -> tuple:
    prices = _prices(signature, key)[1]
    horizon = min(756, len(prices) // 2)
    bt = M.backtest(prices, M.MonitorConfig(levels=levels, shares=shares), horizon_days=horizon) if len(prices) > 400 else None
    return bt, horizon, len(prices) / 252


def _dd_chart(state: M.DDState, cfg: M.MonitorConfig, years: float = 3.0) -> go.Figure:
    dd = state.dd[state.dd.index >= state.dd.index[-1] - pd.DateOffset(years=years)] * 100
    fig = go.Figure(go.Scatter(x=dd.index, y=dd.values, mode="lines", line=dict(color="#5b6ef5", width=2), fill="tozeroy",
                               fillcolor="rgba(91,110,245,0.12)", hovertemplate="%{x|%d/%m/%Y}: %{y:.1f}%<extra></extra>", name="Calo dal massimo"))
    for i, l in enumerate(cfg.levels):
        reached = i < sum(1 for x in cfg.levels if -state.episode_min * 100 >= x)
        fig.add_hline(y=-l, line=dict(color="#d9534f" if reached else "#b8bec9", dash="dot", width=1.2),
                      annotation_text=f"gradino {i + 1}: −{num(l, 0)}%", annotation_position="bottom right", annotation_font_size=11)
    fig.update_layout(height=300, margin=dict(l=10, r=10, t=20, b=10), showlegend=False,
                      yaxis=dict(ticksuffix="%", range=[min(-cfg.levels[-1] - 3, dd.min() - 2), 1], **RC.GRID), xaxis=dict(**RC.GRID), **RC.BASE)
    return fig


KEEP = ["mon_levels", "mon_shares", "mon_res", "mon_rearm", "mon_cap", "mon_band", "iv_follow", "iv_follow_eq"]


def _keepalive() -> None:
    """Streamlit cancella lo stato dei widget non disegnati in un ciclo (es. cambiando pagina): lo rimetto, così le regole restano per la sessione."""
    ss = st.session_state
    saved = ss.setdefault("_mon_keep", {})
    for k in KEEP:
        if k in ss:
            saved[k] = ss[k]
        elif k in saved:
            ss[k] = saved[k]


def _floats(text: str) -> list[float]:
    return [float(x) for x in re.split(r"[;,\s]+", str(text).strip()) if x]


def _rules_from_state(base: M.MonitorConfig) -> tuple[M.MonitorConfig, list[str], bool]:
    """Regole dai widget (o dai default di config.yaml): (regole, avvisi, valide)."""
    ss = st.session_state
    for k, v in {"mon_levels": ", ".join(f"{x:g}" for x in base.levels), "mon_shares": ", ".join(f"{x:g}" for x in base.shares),
                 "mon_res": float(base.reserve_eur), "mon_rearm": float(base.rearm), "mon_cap": float(base.max_position), "mon_band": float(base.band)}.items():
        ss.setdefault(k, v)
    notes: list[str] = []
    try:
        try:
            lv, sh = _floats(ss["mon_levels"]), _floats(ss["mon_shares"])
        except ValueError:
            raise ValueError("scrivi solo numeri separati da virgola o spazio, decimali con il punto")
        if not lv or len(lv) != len(sh):
            raise ValueError("serve lo stesso numero di gradini e di quote")
        pairs = sorted(zip(lv, sh))
        lv, sh = [a for a, _ in pairs], [b for _, b in pairs]
        if sum(sh) <= 0:
            raise ValueError("le quote sono tutte zero")
        if abs(sum(sh) - 100) > 0.5:
            notes.append(f"Le quote sommavano a {num(sum(sh), 0)}%: riproporzionate a 100.")
            sh = [x / sum(sh) * 100 for x in sh]
        mc = M.MonitorConfig(reserve_eur=float(ss["mon_res"]), levels=tuple(lv), shares=tuple(sh), rearm=float(ss["mon_rearm"]),
                             band=float(ss["mon_band"]), max_position=float(ss["mon_cap"]))
        return mc, notes, True
    except ValueError as e:
        return base, [f"Regole non valide ({e}): uso quelle di config.yaml."], False


@dataclass
class Monitor:
    error: str | None = None
    name: str = ""
    mc: M.MonitorConfig | None = None
    notes: list = field(default_factory=list)
    valid: bool = True
    state: M.DDState | None = None
    plan: M.Plan | None = None
    held: object = None
    total: float = 0.0
    years: float = 0.0
    pp_date: object = None
    cfg: object = None
    follow: dict | None = None        # valori dei cursori di Interventi se il flag è acceso


def prepare(cfg, U: O.Universe, pp_file: str) -> Monitor:
    """Calcola il monitor (nessun disegno). `follow` è non vuoto solo se il flag «Usa il monitor per la liquidità» è acceso."""
    _keepalive()
    st.session_state.setdefault("iv_follow_eq", True)
    try:
        base = M.from_dict(cfg.monitor)
    except ValueError as e:
        return Monitor(error=f"Configurazione del monitor non valida: {e}")
    mc, notes, valid = _rules_from_state(base)
    try:
        name, prices = _prices(config_signature(), cfg.equity_reference)
        state = M.drawdown_state(prices, mc.rearm)
    except Exception as e:
        return Monitor(error=f"Non riesco a leggere i prezzi dell'indice azionario di riferimento: {e}")
    held = U.meta[U.meta["held"]]
    liquid = float((held["value"] * held["monetario"]).sum())
    money_ids = frozenset(k for k in held.index if k != O.CASH_KEY and held.loc[k, "monetario"] >= 0.5)
    pp = load_pp(pp_file)
    plan = M.make_plan(state, mc, liquid, M.spent_in_episode(pp.trades, state.episode_start, money_ids))
    follow = None
    if st.session_state.get("iv_follow", False):
        delta, rng = M.follow_settings(plan, U.total)
        eq_on = st.session_state.get("iv_follow_eq", True) and plan.to_invest >= 1.0
        follow = {"extra": plan.to_invest / U.total if eq_on and U.total > 0 else None, "mon": rng}
    return Monitor(None, name, mc, notes, valid, state, plan, held, U.total, len(prices) / 252,
                   pp.trades["date"].max() if len(pp.trades) else None, cfg, follow)


def _raise_target(weight_pct: float) -> None:
    st.session_state["iv_eq"] = int(min(max(weight_pct, 0), 100))


def card(m: Monitor) -> None:
    """La scheda: stato in breve (sempre visibile), flag, e sotto i dettagli."""
    with C.box():
        C.section("Monitor dai massimi: quanta liquidità investire", ["monitor_picco", "gradini"],
                  "Quanto è scesa l'azionario mondiale dal massimo e che cosa dicono le tue regole sulla liquidità. Si aggiorna da solo con Portfolio Performance.")
        if m.error:
            st.error(m.error)
            return
        s, p, mc = m.state, m.plan, m.mc
        share = p.to_invest / p.deployable if p.deployable > 0 else 0.0
        C.kpis([
            ("Calo dal massimo", pct(s.dd_now, 1), f"massimo del {s.peak_date:%d/%m/%Y}",
             "Distanza dell'indice dal suo massimo storico. Zero = al massimo."),
            ("Gradini scattati", f"{p.reached} di {p.total_levels}",
             (f"prossimo a −{num(p.next_level, 0)}%" if p.next_level else "sono scattati tutti"),
             "Un gradino scatta quando il calo dell'episodio supera la sua soglia e resta scattato finché l'indice non torna vicino al massimo."),
            ("Da investire ora", eur(p.to_invest), f"{pct(share, 0)} della liquidità spendibile ({eur(p.deployable)})",
             "Quota cumulata sbloccata × (liquidità spendibile + già investito nell'episodio) − già investito. Mai oltre la parte spendibile."),
            ("Liquidità e monetario", eur(p.liquid), f"dopo {eur(p.liquidity_after)} · riserva {eur(p.reserve)}",
             "Conto + fondi monetari. La riserva non viene mai proposta per acquisti."),
        ])
        C.insight(STATUS_TXT[p.status], warn=p.status == "riserva")
        if p.below_reserve:
            C.insight(f"Attenzione: la liquidità ({eur(p.liquid)}) è sotto la riserva ({eur(p.reserve)}).", warn=True)
        if m.follow:
            st.caption(("«Interventi» parte da: " + (f"azioni {pct(m.follow['extra'], 1, True)} di patrimonio rispetto a oggi, " if m.follow["extra"] else "")
                        + f"liquidità e monetario dopo tra {m.follow['mon'][0]}% e {m.follow['mon'][1]}%.") if p.to_invest >= 1.0
                       else "Nessun gradino da eseguire: la liquidità resta com'è.")
        st.caption(f"Ultima operazione in Portfolio Performance: {m.pp_date:%d/%m/%Y}. Appena registri gli acquisti e il file si aggiorna, la liquidità scende e «già investito» "
                   f"sale ({eur(p.spent)} dal {s.episode_start:%d/%m/%Y}), quindi l'importo da investire si ricalcola." if m.pp_date is not None else "")
        with st.expander("Grafico, regole, ribilanciamento e prova storica"):
            t1, t3, t4 = st.tabs(["Grafico", "Ribilanciamento", "Prova storica"])
            with t1:
                st.plotly_chart(_dd_chart(s, mc), width="stretch", config={"displayModeBar": False})
                st.caption(f"Il calo di oggi è più profondo di quello del {pct(s.percentile, 0)} dei giorni della storia disponibile ({m.years:.0f} anni). "
                           "«Già investito» = acquisti − vendite di titoli non monetari da PP; include anche i versamenti periodici, che contano come gradino già in parte eseguito.")
            with t3:
                _rebalance(mc, m.held, m.total, p.invested_episode / m.total if p.reached else 0.0, p.to_invest)
            with t4:
                _backtest_view(m.cfg, mc, {"years": m.years})


def rules_panel(m: Monitor) -> None:
    """Regole degli acquisti sui cali (sempre disponibili, anche con il flag spento) e, in una riga, cosa dicono oggi."""
    if m.error:
        st.caption(m.error)
    else:
        p = m.plan
        st.caption(f"Oggi: calo dal massimo {pct(m.state.dd_now, 1)}, gradini scattati {p.reached} di {p.total_levels}, da investire "
                   f"{eur(p.to_invest)} ({pct(p.to_invest / p.deployable if p.deployable > 0 else 0.0, 0)} della liquidità spendibile, {eur(p.deployable)}).")
    for n in m.notes:
        st.caption(n)
    st.caption("Valgono per la sessione; i valori fissi stanno in config.yaml (`monitor:`). Numeri separati da virgola o spazio, decimali con il punto.")
    c1, c2 = st.columns(2)
    c1.text_input("Gradini: calo dal massimo (punti %)", key="mon_levels", help="Es. «7, 12, 20, 30». Aggiungi o togli gradini a piacere.")
    c2.text_input("Quota della liquidità spendibile a ogni gradino (%)", key="mon_shares", help="Una per gradino, es. «20, 25, 25, 30». Se non sommano a 100 le riproporziono.")
    c1, c2, c3, c4 = st.columns(4)
    c1.number_input("Riserva intoccabile (€)", 0.0, 1e7, key="mon_res", step=500.0, help="Mai proposta per acquisti.")
    c2.number_input("Riarmo (punti dal massimo)", 0.5, 20.0, key="mon_rearm", step=0.5,
                    help="Quando l'indice torna entro questi punti dal massimo l'episodio finisce e i gradini si riarmano.")
    c3.number_input("Tetto per posizione (%)", 5.0, 100.0, key="mon_cap", step=1.0)
    c4.number_input("Fascia sul target (punti)", 1.0, 30.0, key="mon_band", step=1.0,
                    help="Segnale di ribilanciamento se una classe si scosta dal target di più di così.")
    st.caption("Target di classe: non si impostano qui. Azioni = il cursore «Aggressività» (quota azionaria obiettivo), obbligazioni = il resto dopo liquidità e oro; "
               "i segnali di ribilanciamento usano questi.")


def _rebalance(mc: M.MonitorConfig, held, total: float, uplift: float = 0.0, to_invest: float = 0.0) -> None:
    st.markdown("<div class='sec-s'><b>Ribilanciamento (unica forma di vendita suggerita)</b></div>", unsafe_allow_html=True)
    cls = {k: float((held["value"] * held[k]).sum()) for k in M.CLASSES}
    pos = {r.name: float(r.value) for r in held.itertuples() if r.Index != O.CASH_KEY}
    eq = st.session_state.get("iv_eq")
    if eq is not None:                                           # un solo selettore: azioni = «Aggressività», obbligazioni = il resto dopo liquidità e oro
        rest = (cls["monetario"] - to_invest + cls["altro"]) / total * 100
        mc = replace(mc, targets={"azioni": float(eq), "obbligazioni": max(100 - eq - uplift * 100 - rest, 0.0)})
    sig = M.rebalance_signals(cls, pos, mc, uplift)
    if mc.targets and uplift > 0.0005:
        st.caption(f"Target azioni = {num(mc.targets.get('azioni', 0), 0)}% (cursore «Aggressività») + {num(uplift * 100, 1)} punti per gli acquisti dai massimi (già fatti e da fare): "
                   "non vanno rivenduti.")
    if not mc.targets:
        st.caption(f"Controllo solo il tetto di peso per posizione ({num(mc.max_position, 0)}%).")
    if not sig:
        st.caption("Tutto dentro le fasce: niente da ribilanciare." if mc.targets else "Nessuna posizione sopra il tetto.")
        return
    lab = {"azioni": "Azioni", "obbligazioni": "Obbligazioni", "monetario": "Liquidità e monetario", "altro": "Oro e materie prime"}
    rows = []
    for s in sig:
        what = ("Alleggerisci" if s.direction == "sopra" else "Rafforza") + f" · {lab.get(s.name, s.name)}"
        rows.append([what, f"{pct(s.weight, 1)} vs {'target' if s.kind == 'classe' else 'tetto'} {pct(s.target, 0)}", eur(s.euro)])
    C.simple_table(["Segnale", "Peso", "Importo per rientrare"], rows)
    over = next((x for x in sig if x.kind == "classe" and x.name == "azioni" and x.direction == "sopra"), None)
    if over is not None:
        st.caption("Se l'eccesso di azioni viene dagli acquisti fatti sui cali, non serve vendere: usa i nuovi versamenti, oppure accetta il peso attuale come nuovo target.")
        st.button(f"Porta il target azioni al peso attuale ({num(over.weight * 100, 0)}%)", key="mon_raise", on_click=_raise_target, args=(round(over.weight * 100),))
    st.caption("Prima di vendere, usa nuovi versamenti o la liquidità spendibile per rafforzare ciò che è sotto: una vendita in utile paga imposte "
               "(26%, 12,5% sui titoli di Stato) e costi. È un segnale, non un ordine.")


def _backtest_view(cfg, mc: M.MonitorConfig, mk: dict) -> None:
    bt, horizon, years = _backtest(config_signature(), cfg.equity_reference, mc.levels, mc.shares)
    mk = {**mk, "horizon": horizon, "years": years}
    if True:
        if bt is None or bt.empty:
            st.caption("Storia troppo corta per la prova.")
            return
        sm = M.backtest_summary(bt)
        yrs = mk["horizon"] / 252
        C.kpis([("Gradini meglio di «tutto subito»", pct(sm["win"], 0), f"su {sm['n']} partenze",
                 f"Quota delle date di partenza in cui investire a gradini ha reso più che investire tutto il primo giorno, su {yrs:.0f} anni."),
                ("Differenza mediana", f"{num(sm['median'], 1, True)} €", "ogni 100 € investiti",
                 "Valore finale a gradini meno valore finale con tutto subito, mediana sulle partenze."),
                ("Caso peggiore", f"{num(sm['worst'], 1, True)} €", f"migliore {num(sm['best'], 1, True)} €",
                 "Differenza nella partenza più sfavorevole e in quella più favorevole.")])
        st.caption(f"Ogni mese una partenza: 100 € da investire entro {yrs:.0f} anni sull'indice di riferimento ({mk['years']:.0f} anni di storia); "
                   f"i gradini investono le quote delle tue regole, il resto entra comunque dopo 12 mesi. La liquidità in attesa rende 0 (prudente). "
                   "Nei mercati che salgono aspettare di solito rende meno: il pregio dei gradini è la disciplina (non comprare tutto prima di un calo, "
                   "né restare fermi dopo), non un rendimento in più. Poche date indipendenti: indicativo.")
