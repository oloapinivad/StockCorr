"""Pagina «Interventi»: spunti algebrici per riequilibrare il portafoglio reale (vincoli scelti dall'utente, ESG sempre rispettato)."""
from __future__ import annotations

import re

import math
from dataclasses import replace

import plotly.graph_objects as go
import streamlit as st
import yaml

from corrtool import external as X
from corrtool import optimize as O
from corrtool.config import DATA, config_signature
from corrtool.ppdata import BROKER_EXT, load_pp, total_series

from . import components as C
from . import monitor_view
from . import recap_charts as RC
from . import theme as T
from .recap_page import eur, pct

CLASS_COL = {"azioni": T.PAL["indigo"], "obbligazioni": T.PAL["amber"], "monetario": T.PAL["teal"], "altro": T.PAL["gold"]}
CLASS_LAB = {"azioni": "Azioni", "obbligazioni": "Obbligazioni", "monetario": "Liquidità e monetario", "altro": "Oro e materie prime"}
ESG_LAB = {O.ESG_OK: "ESG ok", O.ESG_NO: "non ESG", O.ESG_NEUTRAL: "neutro (BTP, oro, liquidità)", O.ESG_UNK: "non valutato"}


@st.cache_data(ttl=6 * 3600, show_spinner="Costruisco l'universo dei titoli...")
def _fixed(U: "O.Universe", key: str, name: str) -> bool:
    """Posizione da non toccare di default: BTP (si tengono a scadenza) e titoli senza storia vera dei prezzi (il calcolo non sa come si muovono)."""
    return bool(re.match(r"B\.?T\.?P\b", name.strip(), re.I)) or bool("proxy" in U.meta and U.meta.loc[key, "proxy"])


def universe(pp_file: str, mtime: float, signature: tuple, use_external: bool, cand_stamp: float = 0.0, etfplus: bool = True) -> tuple[O.Universe, list[str]]:
    ext, why = X.load(etfplus=etfplus) if use_external else ([], [])
    return O.build_universe(load_pp(pp_file), external=ext, etfplus=etfplus), why


SETTINGS = DATA / "interventi.yaml"
_KEYS = ["iv_cost", "iv_ter_cap", "iv_tc", "iv_eq", "iv_ai", "iv_ai_free", "iv_scen", "iv_cap", "iv_mon", "iv_ext", "iv_mi", "iv_grow", "iv_narrow", "iv_usd", "iv_step", "iv_unk", "iv_esg_no", "iv_follow", "iv_follow_eq",
         *[f"iv_p{i}" for i in range(5)]]
_SAVED: dict = {}


def _load_saved() -> dict:
    try:
        d = yaml.safe_load(SETTINGS.read_text(encoding="utf-8")) if SETTINGS.exists() else {}
    except Exception:
        d = {}
    return d if isinstance(d, dict) else {}


def _isin_to_keys(U, isins):
    """ISIN salvati → chiavi dell'universo attuale (None se non c'è nulla di salvato)."""
    if isins is None:
        return None
    by = {i: k for k, i in U.meta["isin"].items() if isinstance(i, str) and i}
    return [by[i] for i in isins if i in by]


def _save_settings(U) -> None:
    """Ricorda le ultime scelte (cursori, posizioni da non vendere, strumenti nuovi) in interventi.yaml: il prossimo intervento riparte da lì."""
    cur = {k: (list(st.session_state[k]) if isinstance(st.session_state.get(k), tuple) else st.session_state.get(k)) for k in _KEYS if k in st.session_state}
    isin = U.meta["isin"]
    cur["locked_isin"] = [isin[k] for k in st.session_state.get("iv_locked", []) if k in isin.index and isin[k]]
    cur["nobuy_isin"] = [isin[k] for k in st.session_state.get("iv_nobuy", []) if k in isin.index and isin[k]]
    cur["use_isin"] = [isin[k] for k in st.session_state.get("iv_use", []) if k in isin.index and isin[k]]
    cur["seen_isin"] = sorted(i for k, i in isin.items() if i and not U.meta.loc[k, "held"])       # candidati già visti: quelli nuovi partono attivi
    if cur != st.session_state.get("_iv_saved"):
        try:
            SETTINGS.write_text("# Ultime scelte in «Interventi» (scritto dall'app)\n" + yaml.safe_dump(cur, allow_unicode=True, sort_keys=True), encoding="utf-8")
            st.session_state["_iv_saved"] = cur
        except OSError:
            pass


def _reset(m0: dict) -> None:
    """Torna al portafoglio attuale: stessa quota azionaria, stessa esposizione AI, il calcolo riduce solo sovrapposizione e rischio negli scenari."""
    for k in ("iv_locked", "iv_use", "iv_nobuy"):                           # posizioni da non vendere e strumenti nuovi tornano ai default
        st.session_state.pop(k, None)
    _SAVED.pop("locked_isin", None)
    _SAVED.pop("nobuy_isin", None)
    _SAVED.pop("use_isin", None)
    st.session_state.update(iv_unk=False, iv_esg_no=False, iv_ext=True, iv_mi=True, iv_grow=False, iv_narrow=5, iv_usd=10, iv_step=5, iv_cost=30, iv_ter_cap=True, iv_tc=0.19, iv_eq=round(m0["azioni"] * 100), iv_ai=100, iv_ai_free=False, iv_scen=50, iv_cap=25,
                            iv_mon=(0, math.ceil(m0["monetario"] * 100)),
                            **{f"iv_p{i}": round(O.DEFAULT_PROBS[n] * 100) for i, n in enumerate(O.SCENARIOS)})


UP, DOWN = T.LV[2][0], T.LV[-2][0]            # verde = aumenta/migliora, rosso = diminuisce/peggiora
UP_TXT, DOWN_TXT = T.LV[2][2], T.LV[-2][2]
NEW, NEW_TXT = "#8a5fb0", "#5b3a8a"            # viola = strumento nuovo, non ancora in portafoglio


WHY_COL = {"Doppione": ("#fde4e4", "#b42323"), "Anticorrelazione": ("#d7f0e1", "#14663a"), "Volatilità": ("#e3e7ff", "#3b4bc0"),
           "Scenari": ("#fdf1e3", "#8f4f0a"), "Quota": ("#eceef2", "#374151"), "Costo": ("#e1f1ed", "#1f6b66"), "Nuovo": ("#efe5f7", "#5b3a8a")}


def _why_html(items) -> str:
    """Chip colorati «Tag · dettaglio» per le motivazioni di un'operazione."""
    import html as _h
    return "<div style='text-align:left'>" + "".join(f"<span style='display:inline-block;background:{WHY_COL[t][0]};color:{WHY_COL[t][1]};border-radius:999px;padding:1px 9px;margin:1px 4px 1px 0;"
                   f"font-size:.78rem;font-weight:600'>{_h.escape(t)}</span><span style='font-size:.8rem;color:#4b5563;margin-right:8px'>{_h.escape(d)}</span>"
                   for t, d in items) + "</div>"


CONF = {"alta": ("#d7f0e1", "#14663a"), "media": ("#fdf1e3", "#8f4f0a"), "bassa": ("#fde4e4", "#b42323")}

_CSS = """<style>
.tg{display:grid;grid-template-columns:minmax(220px,2.2fr) 1fr 1.3fr 1.1fr;gap:6px 16px;align-items:center;padding:10px 14px;border-radius:12px;margin:6px 0;border-left:5px solid var(--c)}
.tg.buy{--c:#2f9e6b;background:linear-gradient(90deg,#eaf7f0,#fff)}.tg.sell{--c:#d1495b;background:linear-gradient(90deg,#fdeeee,#fff)}.tg.new{--c:#8a5fb0;background:linear-gradient(90deg,#f3ecfa,#fff)}
.tg .nm{font-weight:700;font-size:.95rem;color:#1f2937}.tg .sub{font-size:.78rem;color:#4b5563}.tg .amt{font-weight:800;font-size:1.15rem;color:var(--c)}
.tg .bar{height:8px;border-radius:6px;background:#e5e7eb;position:relative;overflow:hidden}.tg .bar i{position:absolute;left:0;top:0;height:100%;border-radius:6px}
.tg .b0{background:#c7cbd4}.tg .b1{background:var(--c);opacity:.85}
.tg .why{grid-column:1/-1}.tg .alt{grid-column:1/-1;font-size:.82rem;background:#fff;border:1px dashed #8a5fb0;border-radius:8px;padding:4px 10px;color:#3b2b57}
.tg-h{font-weight:800;font-size:.85rem;letter-spacing:.04em;text-transform:uppercase;margin:14px 0 2px}
.cf{display:inline-block;border-radius:999px;padding:1px 10px;font-weight:700;font-size:.8rem}
</style>"""


def _trades_html(U, mv, WHY, ST, ALT) -> list:
    """Operazioni come righe-scheda: gruppo «Compra» e «Vendi», importo in evidenza, barre dei pesi, confidenza e motivazioni."""
    import html as _h
    names = U.meta["name"]

    def card(r) -> str:
        buy = r.var_euro > 0
        k = r.Index
        cash = k == O.CASH_KEY
        new = r.tipo in ("candidato", "esterno") and buy
        verb = ("Accantona" if buy else "Libera") if cash else ("Compra" if buy else "Vendi")
        what = "Liquidità" if cash else r.name
        isin = U.meta["isin"].get(k, "") if not cash else ""
        isin = isin if isinstance(isin, str) else ""
        share = float(ST.loc[k, "p_compra" if buy else "p_vende"]) if k in ST.index else float("nan")
        lab = "alta" if share >= 0.8 else "media" if share >= 0.5 else "bassa"
        conf = (f"<span class='cf' style='background:{CONF[lab][0]};color:{CONF[lab][1]}'>Confidenza {lab}</span>"
                f"<div class='sub'>{share:.0%} delle prove</div>") if share == share else "<span class='sub'>n.d.</span>"
        mx = max(r.peso_oggi, r.peso_nuovo, 0.05)
        bars = (f"<div class='sub'>{r.peso_oggi:.1%} → <b>{r.peso_nuovo:.1%}</b></div>".replace(".", ",") +
                f"<div class='bar'><i class='b0' style='width:{r.peso_oggi / mx * 100:.0f}%'></i></div><div class='bar' style='margin-top:3px'><i class='b1' style='width:{r.peso_nuovo / mx * 100:.0f}%'></i></div>")
        tag = " <span class='cf' style='background:#efe5f7;color:#5b3a8a'>NUOVO</span>" if new else ""
        alt = ""
        if k in ALT:
            a = ALT[k]
            lst = "; ".join(f"<b>{_h.escape(names[j])}</b> (+{eur(v)})" for j, v in a["items"])
            low = share < 0.5
            (v0, v1), (o0, o1) = a["vol"], a["overlap"]
            eff = f" Senza questo titolo: volatilità {v0:.1%} → {v1:.1%}, sovrapposizione {o0:.2f} → {o1:.2f}.".replace(".", ",")
            alt = (f"<div class='alt'>💡 {'Confidenza bassa' if low else 'Confidenza media'}: se non lo compri, il calcolo investe invece in · {lst}.{eff}</div>")
        return (f"<div class='tg {'new' if new else 'buy' if buy else 'sell'}'>"
                f"<div><div class='nm'>{verb} · {_h.escape(what)}{tag}</div><div class='sub'>{_h.escape(isin)} {_h.escape(ESG_LAB.get(r.esg, r.esg))}</div></div>"
                f"<div class='amt'>{'+' if buy else '−'}{eur(abs(r.var_euro))}</div><div>{bars}</div><div>{conf}</div>"
                f"<div class='why'>{_why_html(WHY.get(k, []))}</div>{alt}</div>")

    out = []
    for title, sel, col in (("Da comprare", mv[mv["var_euro"] > 0].sort_values("var_euro", ascending=False), "#2f9e6b"),
                            ("Da vendere", mv[mv["var_euro"] < 0].sort_values("var_euro"), "#d1495b")):
        if len(sel):
            out.append(("h", f"<div class='tg-h' style='color:{col}'>{title}</div>", None))
            out += [("c", card(r), r.Index) for r in sel.itertuples()]
    return out


def _delta_colors(deltas, eps: float, good_if_up: bool = True, new=None) -> list[str]:
    up, down = (UP, DOWN) if good_if_up else (DOWN, UP)
    new = list(new) if new is not None else [False] * len(deltas)
    return [NEW if (n and d > eps) else up if d > eps else down if d < -eps else "#a5b0f8" for d, n in zip(deltas, new)]


def _pairs_table(U, w, title: str) -> None:
    p = O.top_pairs(U, w, 5)
    st.markdown(f"<div class='sec-s'><b>{title}</b></div>", unsafe_allow_html=True)
    if p.empty:
        st.caption("Nessuna coppia con peso rilevante.")
        return
    C.simple_table(["Coppia", "Correlazione"], [[f"{r.a} · {r.b}", f"{r.corr:+.2f}".replace("-", "−").replace(".", ",")] for r in p.itertuples()])


def _compare_chart(before: dict, after: dict) -> go.Figure:
    fig = go.Figure()
    for k in O.KLASS:
        fig.add_trace(go.Bar(y=["Oggi", "Dopo"], x=[before[k] * 100, after[k] * 100], name=CLASS_LAB[k], orientation="h",
                             marker_color=CLASS_COL[k], hovertemplate="%{x:.1f}%<extra>" + CLASS_LAB[k] + "</extra>",
                             text=[f"{before[k] * 100:.0f}%", f"{after[k] * 100:.0f}%" + (f" ({(after[k] - before[k]) * 100:+.0f})".replace("-", "−") if abs(after[k] - before[k]) >= 0.005 else "")],
                             textposition="inside"))
    fig.update_layout(barmode="stack", height=190, margin=dict(l=10, r=10, t=40, b=10), separators=". ",
                      legend=dict(orientation="h", yanchor="bottom", y=1.0, x=0), xaxis=dict(range=[0, 100], ticksuffix="%", **RC.GRID),
                      yaxis=dict(autorange="reversed"), **RC.BASE)
    return fig


def _weights_chart(tr) -> go.Figure:
    t = tr[(tr["peso_oggi"] > 0.002) | (tr["peso_nuovo"] > 0.002)].sort_values("peso_nuovo")
    d = (t["peso_nuovo"] - t["peso_oggi"]) * 100
    isnew = (t["tipo"].isin(["candidato", "esterno"])).tolist()
    fig = go.Figure()
    fig.add_trace(go.Bar(y=t["name"], x=t["peso_oggi"] * 100, name="Oggi", orientation="h", marker_color="#c7ccd6",
                         hovertemplate="%{x:.1f}%<extra>Oggi</extra>"))
    fig.add_trace(go.Bar(y=t["name"], x=t["peso_nuovo"] * 100, name="Dopo", orientation="h", marker_color=_delta_colors(d, 0.05, new=isnew),
                         text=[(f"{v:+.1f} pt".replace("-", "−") + (" · nuovo" if n else "")) if abs(v) >= 0.05 else "" for v, n in zip(d, isnew)],
                         textposition="outside",
                         textfont=dict(color=[NEW_TXT if (n and v > 0.05) else UP_TXT if v > 0.05 else DOWN_TXT if v < -0.05 else T.MUTED
                                              for v, n in zip(d, isnew)], size=12),
                         hovertemplate="%{x:.1f}%<extra>Dopo</extra>", cliponaxis=False))
    fig.update_layout(barmode="group", height=max(320, 30 * len(t) + 80), margin=dict(l=10, r=50, t=40, b=10), separators=". ",
                      legend=dict(orientation="h", yanchor="bottom", y=1.0, x=0), xaxis=dict(ticksuffix="%", **RC.GRID),
                      yaxis=dict(automargin=True), **RC.BASE)
    return fig


def render(cfg, opener=None) -> None:
    C.page_title("Possibili interventi",
                 "Spunti matematici per riequilibrare il portafoglio reale: scegli quanto essere azionario e quanto esposto all'onda AI, il calcolo "
                 "cerca i pesi con meno sovrapposizione e che reggono meglio la media di cinque scenari macro. Il criterio ESG/SRI resta sempre un vincolo.")
    if cfg.pp_file is None or not cfg.pp_file.exists():
        st.info("Serve il file di Portfolio Performance: imposta `portfolio_performance_file` in config.yaml.", icon="ℹ️")
        return
    try:
        U, ext_why = universe(str(cfg.pp_file), cfg.pp_file.stat().st_mtime, config_signature(), st.session_state.get("iv_ext", True), X.stamp(), st.session_state.get("iv_mi", True))
    except Exception as e:
        st.error(f"Non riesco a costruire l'universo dei titoli: {e}")
        return
    m0 = O.metrics(U, U.w0)
    st.markdown("<div class='insight warn'>Non è consulenza finanziaria: il calcolo usa solo correlazioni e volatilità degli ultimi tre anni, "
                "ignora costi, tasse e rendimenti futuri. Sono idee da valutare, non ordini.</div>", unsafe_allow_html=True)

    # ------------------------------------------------------------ controlli
    if "iv_eq" not in st.session_state:
        _reset(m0)
        _SAVED.clear()
        _SAVED.update(_load_saved())
        for k in _KEYS:                                          # riparti dalle ultime scelte salvate
            if k in _SAVED:
                st.session_state[k] = tuple(_SAVED[k]) if isinstance(_SAVED[k], list) else _SAVED[k]
        if "iv_eq" not in _SAVED and "iv_delta" in _SAVED:        # vecchio salvataggio (aggressività relativa a oggi) → quota azionaria assoluta
            st.session_state["iv_eq"] = int(min(max(round((m0["azioni"] + _SAVED["iv_delta"] / 100) * 100), 0), 100))
    snap = cfg.pp_file.suffix.lower() in BROKER_EXT          # elenco titoli del broker: niente operazioni, quindi niente monitor dai massimi
    mnt = monitor_view.Monitor() if snap else monitor_view.prepare(cfg, U, str(cfg.pp_file))
    if snap:
        st.session_state["iv_follow"] = False
    follow = mnt.follow                                          # flag «Usa il monitor per la liquidità»: liquidità (e azioni) vengono dal gradino attivo
    if follow:
        st.session_state["iv_mon"] = tuple(follow["mon"])
    nq0 = m0["beta_nq"]
    with C.box():
        C.section("1 · Che portafoglio vuoi?", ["interventi", "scenari"],
                  "Il punto di partenza è il portafoglio attuale (o le tue ultime scelte, ricordate): con i cursori fermi il calcolo cambia il meno possibile.")
        c1, c2 = st.columns(2)
        eq_extra = follow["extra"] if follow and follow.get("extra") else None   # monitor acceso: oggi + importo da investire, il cursore non conta
        eq_sel = c1.slider("Aggressività: quota azionaria obiettivo", 0, 100, key="iv_eq", format="%d%%", disabled=bool(eq_extra),
                           help=f"Azioni ↔ obbligazioni, in assoluto. Oggi le azioni sono il {m0['azioni']:.0%} (comprese quelle dei fondi misti); la quota dopo gli "
                                "interventi resta entro ±2 punti dal valore scelto. Lo stesso valore è il target azionario del monitor dai massimi: le obbligazioni "
                                "sono il resto dopo liquidità e oro.")
        if eq_extra:
            c1.caption(f"Monitor acceso: obiettivo azioni {min(m0['azioni'] + eq_extra, 1):.0%} (oggi {m0['azioni']:.0%} + importo da investire); "
                       f"il cursore ({eq_sel}%) vale quando non c'è nulla da investire.")
        else:
            c1.caption(f"Obiettivo: azioni {eq_sel}% (oggi {m0['azioni']:.0%}), obbligazioni il resto (liquidità e oro seguono i loro tetti).")
        ai = c2.slider("Esposizione all'onda AI rispetto a oggi", 30, 150, key="iv_ai", format="%d%%", disabled=st.session_state.get("iv_ai_free", False),
                       help=f"Sensibilità al Nasdaq-100: oggi il portafoglio perderebbe circa {pct(abs(m0['stress_nq']))} se calasse del 30%. "
                            "100% = come oggi; sopra, più esposto al boom (e alla bolla); sotto, più protetto.")
        c2.toggle("Non vincolare l'esposizione AI", key="iv_ai_free", help="Lascia decidere al calcolo.")
        free_ai = st.session_state.get("iv_ai_free", False)
        c2.caption("Esposizione AI libera." if free_ai else
                   f"Perdita se il Nasdaq-100 cala del 30%: tra {pct(0.3 * nq0 * ai / 100 * 0.9)} e {pct(0.3 * nq0 * ai / 100 * 1.1)} (oggi {pct(0.3 * nq0)}).")
        mon = st.slider("Liquidità e monetario dopo", 0, 100, key="iv_mon", format="%d%%", disabled=bool(follow),
                        help=f"Conto + fondi monetari (XEON): oggi {m0['monetario']:.0%}. Di default non può crescere: il calcolo li vedrebbe come "
                             "rifugio gratuito e ne accumulerebbe troppi.")
        if not snap:
            f1, f2 = st.columns([3, 2], vertical_alignment="center")
            f1.toggle("Segui il monitor dai massimi per la liquidità", key="iv_follow",
                      help="Acceso: appare la scheda «Monitor dai massimi» sotto e «Liquidità e monetario dopo» si imposta da sola secondo il gradino attivo "
                           "(non sotto la riserva); il cursore si blocca. Spento: la liquidità la decidi tu.")
            if st.session_state.get("iv_follow", False):
                f2.checkbox("e alza le azioni di pari importo", key="iv_follow_eq",
                            help="Se la liquidità scende, i soldi vanno in azioni: l'aggressività sale di conseguenza. Senza, il calcolo li distribuisce dove vuole.")
            with st.expander("Regole degli acquisti sui cali: gradini, riserva, target"):
                monitor_view.rules_panel(mnt)
        names = {k: n for k, n in U.meta["name"].items() if U.meta.loc[k, "held"] and k != O.CASH_KEY}
        if "iv_locked" not in st.session_state:
            sv = _isin_to_keys(U, _SAVED.get("locked_isin"))
            st.session_state.iv_locked = sv if sv is not None else [k for k, n in names.items() if _fixed(U, k, n)]
        st.session_state.iv_locked = [k for k in st.session_state.iv_locked if k in names]
        locked = st.multiselect("Posizioni da non vendere", list(names), key="iv_locked", format_func=names.get,
                                help="Non si vendono né si riducono, ma il calcolo può comprarne ancora. Di default i BTP (si tengono fino alla scadenza). "
                                     "La scelta viene ricordata per le prossime volte.")
        allnames = {k: n for k, n in U.meta["name"].items() if k != O.CASH_KEY and U.meta.loc[k, "tipo"] != "riferimento"}
        if "iv_nobuy" not in st.session_state:
            sv = _isin_to_keys(U, _SAVED.get("nobuy_isin"))
            st.session_state.iv_nobuy = sv if sv is not None else [k for k, n in allnames.items() if _fixed(U, k, n)]
        st.session_state.iv_nobuy = [k for k in st.session_state.iv_nobuy if k in allnames]
        nobuy = st.multiselect("Titoli che non si possono comprare", list(allnames), key="iv_nobuy", format_func=allnames.get,
                               help="Non acquistabili (es. i BTP Premio, non più sul mercato, o fondi che il tuo broker non offre): possono restare o scendere, "
                                    "mai salire, e non vengono proposti nemmeno come alternativa. Di default i BTP. La scelta viene ricordata.")
        with st.expander("Opzioni avanzate: scenari, costi, tetti, ESG, strumenti nuovi"):
            sw = st.slider("Peso degli scenari macro nel calcolo", 0, 100, key="iv_scen", format="%d%%",
                           help="Quanto conta la perdita media nei cinque scenari (sezione 6) rispetto al solo rischio storico. 0% = ignorati.")
            c6, c7 = st.columns(2)
            cap = c6.slider("Tetto per posizione", 5, 60, key="iv_cap", format="%d%%",
                            help="Una posizione già sopra il tetto non viene costretta a scendere: può solo non crescere.")
            cost = c7.slider("Attenzione ai costi e alla rotazione", 0, 100, key="iv_cost", format="%d%%",
                             help="Quanto pesano nel calcolo il costo delle operazioni e il TER dei fondi: più è alto, meno si compra e si vende. "
                                  "Con 0% il calcolo muove fino al 30% del patrimonio; a 100% di solito non cambia niente, perché ogni operazione "
                                  "deve valere il suo costo.")
            c9, c10 = st.columns(2)
            c9.toggle("Il costo annuo (TER) non deve aumentare", key="iv_ter_cap",
                      help=f"TER ponderato oggi: {m0['ter']:.2%}".replace(".", ",") + (" (manca il costo di: " + ", ".join(U.ter_missing) + ", conteggiato a 0)" if U.ter_missing else "") + ".")
            tc = c10.number_input("Costo per euro negoziato (%)", 0.0, 2.0, key="iv_tc", step=0.05, format="%.2f",
                                  help="Spread + commissioni per ogni acquisto o vendita (default 0,19%, il costo delle tue operazioni).")
            if U.ter_missing:
                st.caption("TER non noto per " + ", ".join(U.ter_missing) + ": aggiungilo in `costi.yaml` (ISIN: costo annuo %) per includerlo.")
            st.button("↺ Torna al portafoglio attuale", on_click=_reset, args=(m0,))
            c1, c2 = st.columns(2)
            unk = c1.toggle("Consenti di aumentare i titoli non ancora valutati ESG", key="iv_unk",
                            help="Titoli senza classificazione di sostenibilità in PP (oggi: azioni singole). Spento = non aumentano.")
            esg_no = c2.toggle("Consenti titoli non ESG (art. 6, esclusioni)", key="iv_esg_no",
                               help="Spento (consigliato): nessun titolo classificato non ESG entra in portafoglio.")
            st.toggle("Consenti di aumentare azioni singole ed ETF settoriali già in portafoglio", key="iv_grow",
                      help="Spento (consigliato): azioni singole (es. Campari, Iren) ed ETF settoriali o tematici (utilities, energia...) possono restare o "
                           "scendere, non salire. Il calcolo guarda solo il passato e li preferirebbe perché oggi poco correlati con il mercato, "
                           "ma sono scommesse concentrate: per diversificare meglio usare ETF larghi (mondo, bassa volatilità).")
            c8, c9 = st.columns(2)
            c8.slider("Tetto alle obbligazioni in dollari (%)", 0, 30, key="iv_usd",
                      help="Somma dei fondi obbligazionari in dollari non coperti dal cambio (nome con «$» o «USD», senza «hedged»): rischio di cambio puro. "
                           "Chi è già sopra il tetto non è costretto a scendere.")
            c9.slider("Aumento massimo per posizione (punti di patrimonio)", 1, 25, key="iv_step",
                      help="Una posizione non può salire di più di così in un solo intervento; uno strumento nuovo non supera questo peso. La liquidità è esclusa.")
            st.slider("Tetto per ogni azione singola o ETF settoriale (%)", 1, 25, key="iv_narrow",
                      help="Vale per azioni singole ed ETF settoriali o tematici (salute, utilities, energia...), anche nuovi: nessuno supera questa quota del portafoglio.")
            st.toggle("Solo strumenti quotati su Borsa Italiana (ETFplus)", key="iv_mi",
                      help="I nuovi acquisti proposti devono avere un ticker «.MI» su Yahoo (Borsa Italiana). Spento: ammette anche altre borse "
                           "(Xetra, Amsterdam, Parigi, Svizzera) e fondi comuni. Le posizioni che hai già non sono toccate da questo filtro.")
            st.toggle("Includi ETF esterni a PP (bassa volatilità, salute), verificati SFDR art. 8/9", key="iv_ext",
                      help="Elenco in corrtool/external.py più eventuale candidati.yaml. Ogni candidato è ricontrollato su justETF (SFDR) e Yahoo (EUR, "
                           "almeno due anni di storia): se non passa, è scartato.")
            mine = X.user_candidates()
            if mine:
                with st.expander(f"Candidati aggiunti da te ({len(mine)})"):
                    for c in mine:
                        c1_, c2_ = st.columns([5, 1], vertical_alignment="center")
                        c1_.write(f"{c['name']} · {c['isin']} · {c.get('tema') or c.get('klass', '')}")
                        if c2_.button("Rimuovi", key=f"rm_{c['isin']}"):
                            X.remove_candidate(c["isin"])
                            st.rerun()
            for w_ in ext_why:
                st.caption("Scartato: " + w_)
            notes = [f"{n}: {m}" for n, m in zip(U.meta["name"], U.meta.get("nota", [])) if isinstance(m, str) and m]
            if notes:
                st.caption("Attenzione, " + "; ".join(notes) + ". Un fondo piccolo può chiudere o avere spread larghi.")
            cands = {k: n for k, n in U.meta["name"].items() if not U.meta.loc[k, "held"] and U.meta.loc[k, "tipo"] != "riferimento"}
            dflt = [k for k in cands if U.meta.loc[k, "esg"] in (O.ESG_OK, O.ESG_NEUTRAL) and not U.meta.loc[k].get("nota")]
            if "iv_use" not in st.session_state:
                sv = _isin_to_keys(U, _SAVED.get("use_isin"))
                if sv is not None:        # un candidato mai visto prima (nuovo ETF, filtro cambiato) parte attivo: la lista salvata non lo esclude
                    seen = set(_SAVED.get("seen_isin") or [])
                    sv = sv + [k for k in dflt if k not in sv and U.meta.loc[k, "isin"] not in seen]
                st.session_state.iv_use = sv if sv is not None else dflt
            st.session_state.iv_use = [k for k in st.session_state.iv_use if k in cands]
            use = st.multiselect("Strumenti nuovi che il calcolo può proporre (ETF già in PP ma non in portafoglio e ETF esterni, tutti ESG-compatibili)",
                                 list(cands), key="iv_use", format_func=cands.get)
            with st.expander("Quanto è probabile ciascuno scenario (pesi nella funzione costo)"):
                cols = st.columns(len(O.SCENARIOS))
                for i, n in enumerate(O.SCENARIOS):
                    cols[i].slider(n, 0, 100, key=f"iv_p{i}", format="%d")
                st.caption("I pesi si normalizzano a 100. Alzare «Bolla AI» fa pesare di più quel rischio nella ricerca dei pesi: è il modo per dire quanto ci credi.")
    if st.session_state.get("iv_follow", False):             # la scheda compare solo con il flag acceso
        monitor_view.card(mnt)
    probs = {n: st.session_state.get(f"iv_p{i}", 0) for i, n in enumerate(O.SCENARIOS)}
    e_t = min(m0["azioni"] + eq_extra, 1.0) if eq_extra else eq_sel / 100
    nq_cap = None if (free_ai or not U.nq_name) else nq0 * ai / 100 * 1.1
    nq_floor = None if (free_ai or not U.nq_name) else nq0 * ai / 100 * 0.9
    P = O.Params(equity=(min(max(e_t - 0.02, 0.0), 1.0), min(max(e_t + 0.02, 0.0), 1.0)), max_weight=cap / 100, turnover=0.6,
                 monetary=(mon[0] / 100, mon[1] / 100), pair_threshold=cfg.redundancy_threshold, nq_cap=nq_cap, nq_floor=nq_floor, scen_weight=sw / 100,
                 scen_probs=probs, cost_weight=cost / 100 * 0.6, trade_cost=tc / 100, ter_cap=(m0["ter"] + 1e-6) if st.session_state.get("iv_ter_cap", True) else None,
                  esg_no_cap=1.0 if esg_no else 0.0, narrow_cap=st.session_state.get("iv_narrow", 5) / 100, grow_narrow=bool(st.session_state.get("iv_grow", False)), esg_unk_cap=1.0 if unk else None, locked=tuple(locked), nobuy=tuple(nobuy), usd_cap=st.session_state.get("iv_usd", 10) / 100, max_increase=st.session_state.get("iv_step", 5) / 100, candidates=tuple(use))
    R = O.optimize(U, P)
    _save_settings(U)

    # ------------------------------------------------------------ risultato
    with C.box():
        C.section("3 · Cosa cambierebbe", ["overlap_port", "ai_bubble"], f"Calcolo su {U.meta['held'].sum() - 1} posizioni in portafoglio, "
                  f"{(~U.meta['held']).sum()} candidati, {len(U.ret)} settimane.")
        if not R.ok:
            C.insight(R.message, warn=True)
            return
        b, a = R.before, R.after
        imp = O.scenario_impacts(U, {"Oggi": U.w0, "Dopo": R.w})
        sm = O.scenario_summary(imp, probs) if imp is not None else None
        d = lambda k, f=pct: f(a[k] - b[k], 1, True) if f is pct else None
        C.kpis([
            ("Volatilità annua", pct(a["vol"]), f"oggi {pct(b['vol'])}", "Deviazione standard annualizzata dei rendimenti settimanali del portafoglio."),
            ("Sovrapposizione", f"{a['overlap']:.2f}".replace("-", "−").replace(".", ","), f"oggi {b['overlap']:.2f}".replace("-", "−").replace(".", ","),
             "Correlazione media tra le posizioni rischiose, pesata."),
            ("Perdita con Nasdaq −30%", pct(a["stress_nq"]), f"oggi {pct(b['stress_nq'])}", "Beta verso il Nasdaq-100 × −30%."),
            ("Calo massimo storico", pct(a["maxdd"]), f"oggi {pct(b['maxdd'])}", "Peggior calo dal massimo, con questi pesi, negli ultimi tre anni."),
            ("Rischio medio 1-7", f"{a['srri']:.1f}".replace(".", ","), f"oggi {b['srri']:.1f}".replace(".", ","),
             "Indicatore sintetico di rischio dei KID, pesato sulle posizioni rischiose."),
            ("Costo annuo fondi (TER)", f"{a['ter']:.2%}".replace(".", ","), f"oggi {b['ter']:.2%}".replace(".", ","),
             "Costo di gestione medio dei fondi, ponderato. Per i fondi senza TER noto conta 0."),
            ("Costo delle operazioni", eur(R.trades.attrs.get("costo_operazioni", 0.0)), f"{tc:.2f}% per euro negoziato".replace(".", ","),
             "Stima una tantum di spread e commissioni su tutto ciò che viene comprato o venduto."),
        ] + ([("Scenario peggiore", pct(sm.loc["peggiore", "Dopo"], 1, True), f"oggi {pct(sm.loc['peggiore', 'Oggi'], 1, True)}",
               "Il peggiore dei cinque scenari macro (sezione 6)."),
              ("Scenario medio", pct(sm.loc["media", "Dopo"], 1, True), f"oggi {pct(sm.loc['media', 'Oggi'], 1, True)}",
               "Media dei cinque scenari con le probabilità scelte.")] if imp is not None else []))
        st.plotly_chart(_compare_chart(b, a), width="stretch", config={"displayModeBar": False})
        try:
            pens = float(total_series(load_pp(str(cfg.pp_file))).iloc[-1]["pensione"])
        except Exception:
            pens = 0.0
        if pens > 0:
            f = U.total / (U.total + pens)
            st.caption(f"Le percentuali sono sul patrimonio considerato ({eur(U.total)}: titoli e liquidità, senza il fondo pensione). Il Recap include anche il "
                       f"fondo pensione ({eur(pens)}), quindi lì le stesse posizioni pesano meno: azioni {m0['azioni'] * f:.0%}, obbligazioni {m0['obbligazioni'] * f:.0%}, "
                       f"liquidità e monetario {m0['monetario'] * f:.0%}, materie prime e oro {m0['altro'] * f:.0%}, fondo pensione {pens / (U.total + pens):.0%}. "
                       "La classificazione è la stessa (tassonomia «Kind» di Portfolio Performance, con la parte azionaria dei fondi misti).")
        if a["vol"] > b["vol"] + 0.002 and (a["azioni"] - b["azioni"]) > 0.01:
            C.insight(f"Con più azioni la volatilità sale da {pct(b['vol'])} a {pct(a['vol'])}: è il prezzo del profilo scelto.")
        if a["esg_unk"] > b["esg_unk"] + 0.005:
            C.insight("Aumentano i titoli non ancora valutati ESG: controlla la loro scheda prima di agire.", warn=True)
        nohist = [n for k, n in U.meta["name"].items() if "proxy" in U.meta and U.meta.loc[k, "proxy"]]
        if nohist:
            C.insight("Senza storia dei prezzi (nessuna quotazione utilizzabile, es. BTP): " + ", ".join(nohist) + ". Contano per valore e volatilità "
                      "(rendimenti medi dei simili), ma restano fermi e non entrano nella sovrapposizione.")
        if [f for f in U.filled if f not in nohist]:
            C.insight("Storia corta, rendimenti completati con la media di titoli simili: " + ", ".join(f for f in U.filled if f not in nohist) + ".")

    with C.box():
        C.section("4 · Operazioni suggerite", sub=f"Patrimonio considerato: {eur(U.total)} (titoli e liquidità; fondo pensione escluso).")
        tr = R.trades.copy()
        mv = tr[tr["var_euro"].abs() >= 0.005 * U.total].sort_values("var_euro")
        if mv.empty:
            st.caption("Nessuna operazione: i vincoli lasciano il portafoglio com'è.")
        else:
            WHY = O.explain_trades(U, R, P, cfg.redundancy_threshold)
            sig_ = (repr(P), tuple(round(float(x), 5) for x in R.w.to_numpy()))
            if st.session_state.get("iv_stab", (None,))[0] != sig_:
                with st.spinner("Verifico la solidità delle operazioni su 30 versioni della storia..."):
                    st.session_state["iv_stab"] = (sig_, O.stability(U, P, n=30))
            ST = st.session_state["iv_stab"][1]
            with st.spinner("Cerco alternative ai titoli con confidenza non alta..."):
                ALT = O.alternatives(U, P, R, ST)
            st.markdown(_CSS + "<style>[class*='st-key-insp_'] button{margin-top:-14px;padding:0 4px;min-height:1.4rem;font-size:.82rem;color:#3b4bc0}</style>", unsafe_allow_html=True)
            for kind, html_, k in _trades_html(U, mv, WHY, ST, ALT):
                st.markdown(html_, unsafe_allow_html=True)
                if kind == "c" and k != O.CASH_KEY and opener is not None:
                    cs = st.columns([1] + [1.2] * len(ALT.get(k, {}).get("items", [])))
                    if cs[0].button("🔍 Apri la scheda del titolo", key=f"insp_{k}", type="tertiary"):
                        opener(U.meta.loc[k, "isin"], U.meta.loc[k, "name"])
                    for n_, (j, _p) in enumerate(ALT.get(k, {}).get("items", [])):
                        if cs[n_ + 1].button(f"🔍 Alternativa: {U.meta['name'][j][:28]}", key=f"insp_alt_{k}_{n_}", type="tertiary"):
                            opener(U.meta.loc[j, "isin"], U.meta.loc[j, "name"])
            st.caption(f"Confidenza = in quante delle {ST.attrs.get('n', 0)} versioni ricampionate della storia (settimane a blocchi di 4) il calcolo propone la stessa direzione: "
                       "alta ≥ 80%, media 50-79%, bassa < 50%. Non è una probabilità di guadagno: dice quanto la proposta dipende dal periodo scelto. "
                       "Se la confidenza non è alta (media o bassa) si indicano le alternative: il calcolo viene rifatto escludendo quel titolo, con tutti i candidati ammessi, e si mostra dove va il denaro; con confidenza alta non si propone nulla.")
            with st.expander("Schema delle motivazioni"):
                st.markdown("\n".join(f"- **{k}**: {v}" for k, v in O.REASONS.items()) +
                            "\n\nSono spiegazioni dei numeri (correlazioni, rischio, scenari, costi), non previsioni di rendimento.")
            st.caption(f"Rotazione totale: {(R.w - U.w0).abs().sum() / 2:.1%} del patrimonio spostato, ≈ {eur((R.w - U.w0).abs().sum() / 2 * U.total)}.".replace(".", ",", 1))
            sav = (b["ter"] - a["ter"]) * U.total
            st.caption(f"Costo delle operazioni stimato: {eur(tr.attrs.get('costo_operazioni', 0.0))}; costo annuo dei fondi (TER) "
                       + (f"in calo di {eur(sav)} l'anno." if sav > 0.5 else f"in aumento di {eur(-sav)} l'anno." if sav < -0.5 else "invariato."))
        d0, d1 = O.duplicates(U, U.w0, cfg.redundancy_threshold), O.duplicates(U, R.w, cfg.redundancy_threshold)
        if len(d0) or len(d1):
            st.caption(f"Doppioni (correlazione ≥ {cfg.redundancy_threshold:.2f}, come in «Candidati da rivedere»): oggi {len(d0)} coppie "
                       f"({pct(d0['quota'].sum() if len(d0) else 0.0)} del patrimonio da rivedere), dopo {len(d1)} ({pct(d1['quota'].sum() if len(d1) else 0.0)})."
                       + (" Restano: " + "; ".join(f"{r.a} / {r.b} ({r.corr:.2f})" for r in d1.itertuples()) if len(d1) else ""))
        st.caption("Ogni operazione e ogni posizione detenuta ha un minimo di 2 000 €: sotto, l'operazione non si fa e la posizione si chiude "
                   "(oppure resta com'è). La liquidità non ha minimo.")
        st.caption("Barre «Dopo»: verde = il peso aumenta, viola = nuovo acquisto (strumento non ancora in portafoglio), rosso = diminuisce, azzurro = invariato; a destra la variazione in punti percentuali.")
        st.plotly_chart(_weights_chart(tr), width="stretch", config={"displayModeBar": False})

    with C.box():
        C.section("5 · Sovrapposizione: le coppie più simili", ["overlap_port"],
                  "Posizioni che si muovono quasi insieme fanno lo stesso mestiere: sono i candidati naturali da accorpare.")
        c1, c2 = st.columns(2)
        with c1:
            _pairs_table(U, U.w0, "Oggi")
        with c2:
            _pairs_table(U, R.w, "Dopo gli interventi")
        st.caption("Correlazioni settimanali degli ultimi tre anni, tra posizioni con almeno il 2% del patrimonio.")

    with C.box():
        C.section("6 · Scenari macro", ["scenari"], "Come reggerebbero il portafoglio di oggi e quello dopo gli interventi a cinque mondi possibili.")
        if imp is None:
            st.caption("Mancano alcuni strumenti di riferimento (azioni mondiali, Nasdaq-100, governativi euro, oro, materie prime): scenari non disponibili.")
        else:
            fig = go.Figure()
            fig.add_trace(go.Bar(y=imp.index, x=imp["Oggi"] * 100, name="Oggi", orientation="h", marker_color="#c7ccd6",
                                 hovertemplate="%{x:+.1f}%<extra>Oggi</extra>"))
            dsc = (imp["Dopo"] - imp["Oggi"]) * 100
            fig.add_trace(go.Bar(y=imp.index, x=imp["Dopo"] * 100, name="Dopo", orientation="h", marker_color=_delta_colors(dsc, 0.05),
                                 text=[f"{v:+.1f} pt".replace("-", "−") if abs(v) >= 0.05 else "" for v in dsc], textposition="outside",
                                 textfont=dict(color=[UP_TXT if v > 0.05 else DOWN_TXT if v < -0.05 else T.MUTED for v in dsc], size=12),
                                 hovertemplate="%{x:+.1f}%<extra>Dopo</extra>", cliponaxis=False))
            fig.update_layout(barmode="group", height=330, margin=dict(l=10, r=50, t=40, b=10), separators=". ",
                              legend=dict(orientation="h", yanchor="bottom", y=1.0, x=0), xaxis=dict(ticksuffix="%", **RC.GRID),
                              yaxis=dict(autorange="reversed", automargin=True), **RC.BASE)
            st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})
            C.simple_table(["Scenario", "Che cosa succede", "Oggi", "Dopo"],
                           [[n, O.SCENARIOS[n][0], pct(imp.loc[n, "Oggi"], 1, True),
                             (pct(imp.loc[n, "Dopo"], 1, True), UP_TXT if imp.loc[n, "Dopo"] > imp.loc[n, "Oggi"] + 0.0005 else
                              DOWN_TXT if imp.loc[n, "Dopo"] < imp.loc[n, "Oggi"] - 0.0005 else T.MUTED)] for n in imp.index])
            worst0, worst1 = imp["Oggi"].min(), imp["Dopo"].min()
            C.insight(f"Scenario peggiore: {pct(worst0, 1, True)} oggi, {pct(worst1, 1, True)} dopo gli interventi. "
                      f"Media pesata: {pct(sm.loc['media', 'Oggi'], 1, True)} oggi, {pct(sm.loc['media', 'Dopo'], 1, True)} dopo.", warn=worst1 < worst0 - 0.002)
            coh = O.scenario_coherence(U)
            if coh is not None:
                with st.expander("Gli shock sono coerenti con la storia?"):
                    lab_ = {"nq": "Nasdaq-100", "rates": "Governativi euro 3-5a", "gold": "Oro", "comm": "Materie prime", "usd": "Dollaro (in euro)"}
                    C.simple_table(["Scenario", "Riferimento", "Ipotesi", "Atteso dal mercato", "Giudizio"],
                                   [[r.scenario, lab_[r.fattore], pct(r.ipotesi, 0, True), pct(r.atteso, 1, True),
                                     "oltre la storia recente" if r.oltre else "in linea"] for r in coh.itertuples()])
                    st.caption("«Atteso» = beta storico del riferimento sul mercato (3 anni) × shock del mercato nello scenario; «oltre» = lo scarto supera "
                               "2 deviazioni standard su sei mesi. Per i tassi gli shock sono stress ben oltre il periodo recente (nel campione non c'è il 2022). "
                               "Per l'oro, nel campione ha seguito le azioni (beta positivo): l'idea di rifugio non è dimostrata, per questo gli shock sono prudenti.")
            with st.expander("Ipotesi degli shock (rendimento di ciascun riferimento)"):
                lab = {"mkt": "Azioni mondiali", "nq": "Nasdaq-100", "rates": "Governativi euro 3-5a", "gold": "Oro", "comm": "Materie prime"}
                if U.fx is not None:
                    lab["usd"] = "Dollaro (in euro)"
                C.simple_table(["Scenario"] + list(lab.values()),
                               [[n] + [pct(O.SCENARIOS[n][1].get(f, 0.0), 0, True) for f in lab] for n in O.SCENARIOS])
                st.caption("Ipotesi illustrative modificabili in `corrtool/optimize.py` (SCENARIOS). L'effetto su ogni posizione è lineare: "
                           "beta stimato su tre anni verso questi fattori (per i fondi obbligazionari senza il Nasdaq-100). È un ordine di grandezza, non una previsione.")
