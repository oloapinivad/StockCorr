"""Componenti HTML riutilizzabili: KPI, pillole, letture, tabelle, barra dell'intervallo, spiegazioni."""
from __future__ import annotations

import re

import html

import streamlit as st

from corrtool import glossary as G
from corrtool import stats as S

from . import theme as T

esc = html.escape


def profile_name() -> str:
    """Nome del profilo aperto: la cartella `profili/<nome>` indicata da STOCKCORR_HOME; vuoto per il profilo principale."""
    import os
    from pathlib import Path
    home = os.environ.get("STOCKCORR_HOME")
    return Path(home).expanduser().name if home and Path(home).expanduser().parent.name == "profili" else ""


def profile_selector() -> None:
    """Selettore dell'utente (una cartella per utente in profili/): compare solo con più di un profilo. Il cambio lo gestisce `profiles.sync` in cima ad app.py."""
    import profiles
    if profiles.multi():
        st.segmented_control("Utente", profiles.list_profiles(), key="profile", selection_mode="single", label_visibility="collapsed",
                             help="Ogni utente ha la sua cartella dati in profili/<nome>/")


def header() -> None:
    chip = ""
    st.markdown("<div class='app-head'><div class='app-logo'>ρ</div><div><div class='app-title'>StockCorr " + chip +
                "</div><div class='app-sub'>Quanto un titolo cambia il rischio del portafoglio</div>"
                "</div></div>", unsafe_allow_html=True)


def page_title(title: str, sub: str = "") -> None:
    st.markdown(f"<div class='page-title'>{esc(title)}</div>"
                + (f"<div class='page-sub'>{esc(sub)}</div>" if sub else ""), unsafe_allow_html=True)


def pill(text: str, kind: str = "") -> str:
    return f"<span class='pill {kind}'>{esc(text)}</span>"


GO_JS = """
(function () {
  const d = document;
  if (window.__scGo) d.removeEventListener('click', window.__scGo, true);
  window.__scGo = function (ev) {
    const k = ev.target.closest && ev.target.closest('.kpi-link');
    if (!k) return;
    const tab = k.dataset.tab, id = k.dataset.go;
    if (tab) {
      const t = [...d.querySelectorAll('[role=tab]')].find(x => x.innerText.trim() === tab);
      if (t && t.getAttribute('aria-selected') !== 'true') t.click();
    }
    let tries = 0;
    const iv = setInterval(function () {
      const el = d.getElementById(id);
      if (el) { el.scrollIntoView({behavior: 'smooth', block: 'start'}); clearInterval(iv); }
      else if (++tries > 20) clearInterval(iv);
    }, 150);
  };
  d.addEventListener('click', window.__scGo, true);
})();
"""


def enable_links() -> None:
    """Rende cliccabili le schede KPI con destinazione (una volta per esecuzione; il gestore vive nella pagina madre)."""
    import streamlit.components.v1 as components
    components.html("<script>window.parent.eval(" + repr(GO_JS) + ");</script>", height=0)


def kpis(items: list[tuple]) -> None:
    """items: (etichetta, valore, nota, suggerimento[, destinazione]); destinazione = "ancora" oppure ("scheda", "ancora")."""
    cells = []
    for lab, val, sub, tip, *go in items:
        attrs = ""
        if go and go[0]:
            tab, anchor = (None, go[0]) if isinstance(go[0], str) else go[0]
            attrs = f" kpi-link' data-go='{anchor}'" + (f" data-tab='{esc(tab)}'" if tab else "") + " role='link"
        cells.append(f"<div class='kpi{attrs}' title=\"{esc(tip, quote=True)}\"><div class='kpi-l'>{esc(lab)}</div>"
                     f"<div class='kpi-v'>{esc(val)}</div><div class='kpi-s'>{esc(sub) if sub else '&nbsp;'}</div></div>")
    st.markdown("<div class='kpis'>" + "".join(cells) + "</div>", unsafe_allow_html=True)


def insight(text: str, warn: bool = False) -> None:
    st.markdown(f"<div class='insight{' warn' if warn else ''}'>{esc(text)}</div>", unsafe_allow_html=True)


def term_md(key: str) -> str:
    t = G.TERMS[key]
    return (f"**{t.name}**  \n_{t.short}_\n\n"
            f"<div class='term-k'>Cosa misura</div><div class='term-what'>{esc(t.what)}</div>"
            f"<div class='term-k'>Come si legge</div><div class='term-what'>{esc(t.read)}</div>"
            f"<div class='term-k'>Attenzione</div><div class='term-what'>{esc(t.caution)}</div>")


def section(title: str, keys: list[str] | None = None, sub: str = "", anchor: str | None = None,
            compact: bool = False) -> None:
    """Titolo di sezione con il pulsante «Come si legge» che spiega gli indicatori mostrati.
    `compact` per le colonne strette: etichetta corta, così non viene tagliata."""
    c1, c2 = st.columns([3, 1.4] if compact else [5, 1.6], vertical_alignment="center")
    c1.markdown((f"<div id='{anchor}' style='scroll-margin-top:110px'></div>" if anchor else "")
                + f"<div class='sec-t'>{esc(title)}</div>" + (f"<div class='sec-s'>{esc(sub)}</div>" if sub else ""),
                unsafe_allow_html=True)
    if keys:
        with c2.popover("ⓘ Guida" if compact else "ⓘ Come si legge", width="stretch"):
            for i, k in enumerate(keys):
                if i:
                    st.divider()
                st.markdown(term_md(k), unsafe_allow_html=True)


def ci_bar(b: S.Beta | None, lo: float = -0.5, hi: float = 1.5) -> str:
    """Intervallo di confidenza del beta su un asse da -0.5 a 1.5, con i riferimenti 0 e 1."""
    if b is None:
        return "–"

    def pos(v: float) -> float:
        return 100 * (min(max(v, lo), hi) - lo) / (hi - lo)
    ns = " ns" if not b.significant else ""
    a, z = pos(b.lo), pos(b.hi)
    ticks = "".join(f"<div class='ci-tick' style='left:{pos(v):.1f}%'><span>{lab}</span></div>"
                    for v, lab in ((0, "0"), (1, "1")))
    return (f"<div class='ci' title='beta {b.beta:+.2f}, intervallo [{b.lo:+.2f}, {b.hi:+.2f}]'>"
            f"<div class='ci-track'></div>{ticks}<div class='ci-range{ns}' style='left:{a:.1f}%;width:{max(z - a, 1):.1f}%'>"
            f"</div><div class='ci-dot{ns}' style='left:{pos(b.beta):.1f}%'></div></div>")


def beta_table(rows: list[tuple[str, S.Beta | None]], alpha: float) -> None:
    head = ("<tr><th>Riferimento</th><th>Beta</th><th>Intervallo al "
            f"{1 - alpha:.0%}</th><th>R²</th><th>Rischio proprio</th><th>Settimane</th></tr>")
    body = []
    for lab, b in rows:
        if b is None:
            body.append(f"<tr><td>{esc(lab)}</td><td colspan=5 style='color:{T.FAINT}'>dati insufficienti</td></tr>")
            continue
        col = T.INK if b.significant else T.FAINT
        body.append(f"<tr><td>{esc(lab)}</td><td style='font-weight:650;color:{col}'>{b.beta:+.2f}</td>"
                    f"<td>{ci_bar(b)}</td><td>{b.r2:.0%}</td><td>{b.resid_vol:.1%}</td><td>{b.n}</td></tr>")
    st.markdown(f"<table class='tbl'>{head}{''.join(body)}</table>", unsafe_allow_html=True)


def corr_table(rep, alpha: float, port_key: str) -> None:
    cols = [("Totale", rep.windows.full), ("Ultimi 2 anni", rep.windows.y2), ("Ultimi 6 mesi", rep.windows.m6)]
    h = ["<table class='tbl'><tr><th>Riferimento</th>" + "".join(f"<th>{c}</th>" for c, _ in cols) + "</tr>"]
    for k, lab in rep.labels.items():
        w = "font-weight:650;" if k == port_key else ""
        h.append(f"<tr><td style='{w}'>{esc(lab)}</td>")
        for _, d in cols:
            c = d.get(k)
            if c is None:
                h.append(f"<td style='color:{T.FAINT}'>–</td>")
                continue
            tip = esc(f"n = {c.n}, p = {c.p:.4f}, IC {1 - alpha:.0%}: [{c.lo:+.2f}, {c.hi:+.2f}]", quote=True)
            if c.significant:
                h.append(f"<td class='cell' title=\"{tip}\" style='background:{T.color_for(c.r)};color:{T.INK}'>"
                         f"<b>{c.r:+.2f}</b><br><span style='font-size:10px;opacity:.7'>n={c.n}</span></td>")
            else:
                h.append(f"<td class='cell' title=\"{tip}\" style='background:{T.NS_BG};color:{T.NS_FG};"
                         f"font-style:italic'>{c.r:+.2f}<br><span style='font-size:10px'>n={c.n}</span></td>")
        h.append("</tr>")
    h.append("</table><div class='legend'><div class='bar'></div><div class='row'><span>−1 si compensano</span>"
             "<span>0 indipendenti</span><span>+1 si sovrappongono</span></div></div>")
    st.markdown("".join(h), unsafe_allow_html=True)


def zebra(df):
    """DataFrame con righe alternate nelle due tinte tenui del tema (per st.dataframe). Lavora sulla POSIZIONE della riga, non sull'indice
    (che può essere testuale o con duplicati). Se lo Styler non è disponibile, restituisce df."""
    try:
        d = df.reset_index(drop=True)
        sty = d.style.apply(lambda col: [f"background-color: {T.ZEBRA[i % 2]}" for i in range(len(col))], axis=0)
        return sty.set_properties(subset=[d.columns[0]], **{"font-weight": "700"}) if len(d.columns) else sty
    except Exception:
        return df


_SIGN_COLS = ("utile", "plusvalenza", "rendimento")        # colonne in cui + = bene (verde) e − = male (rosso)
_SIGNED = re.compile(r"^[+−-]\s?\d")


def simple_table(columns: list[str], rows: list[list[str]]) -> None:
    """Tabella HTML: prima colonna in grassetto, intestazione colorata, valori con segno verdi/rossi nelle colonne di utile e rendimento."""
    head = "<tr>" + "".join(f"<th>{esc(c)}</th>" for c in columns) + "</tr>"
    signed = [any(k in c.lower() for k in _SIGN_COLS) for c in columns]

    def cell(v, j):                                 # (testo, colore) = cella colorata e in grassetto
        if isinstance(v, dict) and "html" in v:                 # cella già in HTML (chip colorati): chi la costruisce deve aver fatto l'escape
            return f"<td>{v['html']}</td>"
        if isinstance(v, tuple):
            return f"<td style='color:{v[1]};font-weight:600'>{esc(str(v[0]))}</td>"
        txt = str(v)
        if j < len(signed) and signed[j] and _SIGNED.match(txt):
            col = T.LV[-2][2] if txt[0] in "−-" else T.LV[2][2]
            return f"<td style='color:{col};font-weight:650'>{esc(txt)}</td>"
        return f"<td>{esc(txt)}</td>"

    body = "".join("<tr>" + "".join(cell(v, j) for j, v in enumerate(r)) + "</tr>" for r in rows)
    st.markdown(f"<table class='tbl'>{head}{body}</table>", unsafe_allow_html=True)


def meter(level: int | None) -> str:
    """Misuratore a cinque segmenti: il segmento attivo ha il colore del livello."""
    segs = []
    for lv in (-2, -1, 0, 1, 2):
        on = level is not None and lv == level
        segs.append(f"<i style='background:{T.LV[lv][0]}'></i>" if on else "<i></i>")
    return "<div class='meter'>" + "".join(segs) + "</div>"


def verdicts(items, summary=None) -> None:
    """Sintesi e verdetti su cinque livelli; ogni scheda spiega la propria soglia al passaggio del mouse."""
    if summary is not None:
        kind = "nd" if summary.level is None else f"l{summary.level}".replace("-", "m")
        sub = (f"Media di {summary.n} verdetti strutturali (rendimento e calo massimo sono solo contesto), livello {summary.score:+.1f} su una scala da −2 a +2"
               if summary.score is not None else "Servono almeno tre verdetti per una sintesi")
        col = T.LV.get(summary.level) if summary.level is not None else None
        sstyle = (f" style=\"border-left:6px solid {col[0]};background:linear-gradient(90deg,{col[1]} 0%,#ffffff 65%)\"" if col else "")
        st.markdown(
            f"<div class='sumbar'{sstyle}><div><div class='kpi-l'>Ha senso nel tuo portafoglio?</div>"
            f"<div style='margin-top:6px'><span class='pill pill-{kind} big'>{esc(summary.text)}</span></div>"
            f"<div class='kpi-s' style='margin-top:6px'>{esc(sub + (' · ' + summary.note if summary.note else ''))}</div></div>"
            f"<div class='sumscale'>{meter(summary.level)}<div class='labs'><span>Non ha senso</span>"
            f"<span>Poco sensato</span><span>Dipende</span><span>Ha senso</span><span>Ha molto senso</span></div></div></div>",
            unsafe_allow_html=True)
    cells = []
    for v in items:
        vc = T.LV.get(v.level) if v.level is not None else None
        vstyle = f";border-top:4px solid {vc[0]};background:linear-gradient(180deg,{vc[1]} 0%,#ffffff 62%)" if vc else ""
        cells.append(f"<div class='kpi' style=\"{vstyle[1:]}\" title=\"{esc(v.rule, quote=True)}\"><div class='kpi-l'>{esc(v.label)}</div>"
                     f"<div style='margin:7px 0 0 0'><span class='pill pill-{esc(v.kind)}' "
                     f"style='font-size:.85rem;padding:3px 11px'>{esc(v.text)}</span></div>{meter(v.level)}"
                     f"<div class='kpi-s'>{esc(v.detail)}</div></div>")
    st.markdown(f"<div class='kpis{' six' if len(cells) == 6 else ''}'>" + "".join(cells) + "</div>", unsafe_allow_html=True)


def beta_scale() -> None:
    """Tabella «che valore di beta, che cosa significa»."""
    rows = "".join(f"<tr><td>{esc(a)}</td><td>{esc(b)}</td></tr>" for a, b in G.BETA_SCALE)
    st.markdown(f"<div class='scalebox'><table>{rows}</table></div>", unsafe_allow_html=True)


def perf_table(perfs: dict, captures: dict) -> None:
    """Misure di performance e rischio affiancate: una colonna per serie."""
    cols = list(perfs)

    def row(label: str, fn) -> str:
        cells = []
        for k in cols:
            p = perfs[k]
            cells.append(f"<td>{fn(p, k) if p is not None else '–'}</td>")
        return f"<tr><td>{esc(label)}</td>{''.join(cells)}</tr>"

    pct = lambda v: "–" if v is None else f"{v:+.1%}"
    rows = [
        row("Rendimento nel periodo", lambda p, k: pct(p.total)),
        row("Annualizzato", lambda p, k: pct(p.cagr)),
        row("Volatilità annua", lambda p, k: f"{p.vol:.1%}"),
        row("Calo massimo", lambda p, k: f"{p.max_dd:.1%}"),
        row("Oggi dal massimo", lambda p, k: f"{p.dd_now:.1%}"),
        row("Rendimento per unità di rischio", lambda p, k: "–" if p.sharpe is None else f"{p.sharpe:.2f}"),
        row("Settimane positive", lambda p, k: f"{p.pos_weeks:.0%}"),
        row("Cattura rialzi / ribassi azionario", lambda p, k: (
            "–" if captures.get(k) is None or captures[k][0] is None or captures[k][1] is None
            else f"{captures[k][0]:.2f} / {captures[k][1]:.2f}")),
    ]
    head = "<tr><th>Misura</th>" + "".join(f"<th>{esc(c)}</th>" for c in cols) + "</tr>"
    st.markdown(f"<table class='tbl'>{head}{''.join(rows)}</table>", unsafe_allow_html=True)


_BOX_N = 0


def reset_boxes() -> None:
    """Da chiamare a inizio di ogni esecuzione: i box ricominciano da quello viola."""
    global _BOX_N
    _BOX_N = 0


def box():
    """Blocco con bordo e sfondo a colori alternati (due grigi) per separare le sezioni."""
    global _BOX_N
    _BOX_N += 1
    return st.container(border=True, key=f"box{'a' if _BOX_N % 2 else 'b'}_{_BOX_N}")
