"""Palette e CSS dell'app. Riferimento: dashboard moderne (Linear, Stripe): tela grigio chiaro, schede bianche
con bordo sottile, un solo colore d'accento, numeri grandi con etichette piccole."""
from __future__ import annotations

import streamlit as st

CANVAS, CARD, BORDER = "#f5f5f7", "#ffffff", "#e6e6eb"
INK, MUTED, FAINT = "#111827", "#4b5563", "#6f7887"
ACCENT, ACCENT_SOFT = "#5b6ef5", "#eef0ff"
FONT = '-apple-system, BlinkMacSystemFont, "SF Pro Text", "Inter", "Segoe UI", system-ui, sans-serif'

# scala delle correlazioni: verde acqua = si compensano (r<0), crema = indipendenti, poi giallo, albicocca, rosa,
# malva man mano che i titoli si sovrappongono. Quasi tutte le correlazioni sono positive: servono tonalità
# diverse tra 0 e 1, non una sola sfumatura.
SCALE = [[0.0, "#4f9d99"], [0.25, "#a8d8cf"], [0.5, "#f4f2ec"], [0.625, "#fbeeb8"],
         [0.75, "#f8c99a"], [0.875, "#ee9fa3"], [1.0, "#b3779f"]]
ZEBRA = ("#f1f3fe", "#eef8f6")        # due tinte tenui alternate nelle tabelle
NS_BG, NS_FG = "#f3f4f6", "#9ca3af"
# Palette categoriale unica (toni «sistema» morbidi, stile Apple). Ogni colore ha UN ruolo: nello stesso grafico non se ne ripete nessuno.
PAL = {"indigo": "#5b6ef5", "amber": "#f5a54a", "teal": "#2fb5a6", "pink": "#f0678a", "violet": "#a56bd6", "gold": "#d8b32a",
       "sky": "#3aa0ef", "green": "#58be6f", "coral": "#f0795f", "magenta": "#c25bb8", "slate": "#8a94a6", "lime": "#9bc34a", "brown": "#c98a5a",
       "grey": "#c4c9d4"}
EQ_COL, RATE_COL, PORT_COL = PAL["indigo"], PAL["amber"], "#374151"
GROUP_ORDER = ["Titolo valutato", "Azioni", "Obbligazioni", "Altro", "Portafoglio"]
GROUP_COL = {"Titolo valutato": PAL["violet"], "Azioni": PAL["indigo"], "Obbligazioni": PAL["amber"],
             "Altro": "#6b7280", "Portafoglio": INK}
# cinque livelli del colpo d'occhio: (colore pieno, sfondo pillola, testo pillola)
LV = {2: ("#3fa96b", "#d7f0e1", "#14663a"), 1: ("#7cc796", "#e8f6ee", "#17683a"), 0: ("#c9ced6", "#f3f4f6", "#4b5563"),
      -1: ("#f0a35e", "#fdf1e3", "#8f4f0a"), -2: ("#e06666", "#fde4e4", "#b42323")}
CLASS_LABEL = {"azioni": "Azioni", "obbligazioni": "Obbligazioni", "altro": "Altro"}


def color_for(r: float) -> str:
    x = (r + 1) / 2
    stops = [(s, tuple(int(c[i:i + 2], 16) for i in (1, 3, 5))) for s, c in SCALE]
    for (s0, c0), (s1, c1) in zip(stops, stops[1:]):
        if x <= s1:
            t = 0 if s1 == s0 else (x - s0) / (s1 - s0)
            return "#%02x%02x%02x" % tuple(round(c0[i] + t * (c1[i] - c0[i])) for i in range(3))
    return SCALE[-1][1]


def gradient_css() -> str:
    return "linear-gradient(90deg, " + ", ".join(f"{c} {p * 100:.0f}%" for p, c in SCALE) + ")"


CSS = f"""<style>
.stApp, .stMarkdown, p, label, button, input, textarea, td, th, li, h1, h2, h3, h4 {{font-family: {FONT};}}
.stApp {{background: {CANVAS};}}
.block-container, [data-testid="stMainBlockContainer"] {{padding-top: 5.5rem; padding-bottom: 4rem; max-width: 1240px;}}   /* l'header fisso (navigazione in alto) è alto ~3,75rem: sotto di lui, non dietro */
header[data-testid="stHeader"] {{background: rgba(245,245,247,.72); -webkit-backdrop-filter: saturate(180%) blur(20px); backdrop-filter: saturate(180%) blur(20px);
    border-bottom: 1px solid rgba(0,0,0,.06);}}
h1, h2, h3 {{letter-spacing: -.02em;}}
button[data-testid^="stBaseButton-"] {{transition: background .15s, border-color .15s, box-shadow .15s;}}
button[data-testid="stBaseButton-secondary"], button[data-testid="stBaseButton-primary"] {{border-radius: 980px; padding-left: 16px; padding-right: 16px;}}
.stAppDeployButton, [data-testid="stAppDeployButton"] {{display: none;}}
[data-testid="stSidebar"] {{background: {CARD}; border-right: 1px solid {BORDER};}}
[data-testid="stSidebar"] h2 {{font-size: 1.05rem; font-weight: 650;}}

/* schede: ogni st.container(border=True) */
[data-testid="stVerticalBlockBorderWrapper"]:has(> div > [data-testid="stVerticalBlock"]) {{border-radius: 18px;}}
div[data-testid="stVerticalBlockBorderWrapper"] {{background: {CARD}; border: 1px solid {BORDER} !important;
    border-radius: 18px; box-shadow: 0 1px 2px rgba(0,0,0,.04), 0 8px 24px rgba(0,0,0,.04);}}
[class*="st-key-boxa_"] {{background: linear-gradient(180deg, #eef0ff 0%, #e6e9fb 100%) !important; border: 1px solid #d3d8f6 !important;
    border-left: 5px solid #5b6ef5 !important; border-radius: 14px; box-shadow: 0 1px 3px rgba(91,110,245,.10);}}
[class*="st-key-boxb_"] {{background: linear-gradient(180deg, #ecf7f4 0%, #e1f1ed 100%) !important; border: 1px solid #c8e4dd !important;
    border-left: 5px solid #4f9d99 !important; border-radius: 14px; box-shadow: 0 1px 3px rgba(79,157,153,.10);}}
[data-testid="stExpander"] {{background: {CARD}; border: 1px solid {BORDER}; border-radius: 12px;}}
[data-testid="stDataFrame"] {{border: 1px solid {BORDER}; border-radius: 12px; overflow: hidden;}}

/* cronologia: ogni titolo è una «chip» con la x per toglierlo */
[class*="st-key-hist_chip_"] {{background: #fff; border: 1px solid #d3d8f6; border-radius: 999px; padding: 0 2px 0 4px; align-items: center;
    flex-wrap: nowrap !important; flex: 0 0 auto !important; width: max-content !important; max-width: 100%;}}
[class*="st-key-hist_chip_"] > div {{width: max-content !important; flex: 0 0 auto !important; min-width: 0;}}
[class*="st-key-hist_chip_"] button p {{white-space: nowrap; overflow: hidden; text-overflow: ellipsis; max-width: 300px;}}
[class*="st-key-hist_chip_"] button {{border: none !important; background: transparent !important; min-height: 30px; padding: 0 8px; font-size: .85rem;}}
[class*="st-key-hist_chip_"] button:hover {{color: {ACCENT} !important;}}
[class*="st-key-hist_chip_"] [class*="st-key-hist_x_"] button {{color: #9aa3b5; padding: 0 6px; font-weight: 700;}}
[class*="st-key-hist_chip_"] [class*="st-key-hist_x_"] button:hover {{color: #d14343 !important;}}

/* intestazione */
.app-head {{display: flex; align-items: center; gap: 12px; margin: 4px 0 14px 0;}}
.app-logo {{width: 34px; height: 34px; border-radius: 10px; background: {ACCENT}; color: #fff; font-weight: 700;
            display: grid; place-items: center; font-size: 16px;}}
.app-title {{font-size: 1.35rem; font-weight: 650; letter-spacing: -.02em; color: {INK}; line-height: 1.1;}}
.app-sub {{font-size: .82rem; color: {MUTED};}}
.page-title {{font-size: 2.1rem; font-weight: 700; letter-spacing: -.03em; margin: 6px 0 2px 0; display: inline-block; color: {INK};}}
.page-sub {{font-size: .9rem; color: {MUTED}; margin-bottom: 14px; max-width: 880px;}}

/* sezioni */
.sec-t {{font-size: 1.15rem; font-weight: 700; color: {INK}; letter-spacing: -.02em;}}
.sec-s {{font-size: .82rem; color: {MUTED}; margin-top: 1px;}}

/* KPI */
.kpis {{display: grid; grid-template-columns: repeat(auto-fit, minmax(165px, 1fr)); gap: 12px; margin: 6px 0 14px 0;}}
.kpis.six {{grid-template-columns: repeat(3, minmax(0, 1fr));}}
@media (max-width: 760px) {{.kpis.six {{grid-template-columns: repeat(2, minmax(0, 1fr));}}}}
.kpi-link {{cursor: pointer; transition: transform .15s, box-shadow .15s;}}
.kpi-link:hover {{transform: translateY(-2px); box-shadow: 0 10px 28px rgba(91,110,245,.16);}}
.kpi {{background: {CARD}; border: 1px solid {BORDER}; border-radius: 18px; padding: 16px 18px;
       box-shadow: 0 1px 2px rgba(0,0,0,.04), 0 8px 24px rgba(0,0,0,.04);}}
.kpi-l {{font-size: .78rem; font-weight: 600; letter-spacing: .01em; color: {MUTED};}}
.kpi-v {{font-size: 2rem; font-weight: 650; letter-spacing: -.03em; color: {INK}; margin-top: 4px;
         font-variant-numeric: tabular-nums;}}
.kpi-s {{font-size: .82rem; color: {MUTED}; margin-top: 2px;}}

/* pillole */
.pill {{display: inline-block; font-size: .76rem; font-weight: 600; padding: 2px 9px; border-radius: 999px;
        background: #f3f4f6; color: {MUTED}; margin-right: 6px;}}
.pill-accent {{background: {ACCENT_SOFT}; color: #3f51d6;}}
.pill-ok {{background: #e8f6ee; color: #17683a;}}
.pill-warn {{background: #fdf1e3; color: #8f4f0a;}}

.pill-l2 {{background: #d7f0e1; color: #14663a;}} .pill-l1 {{background: #e8f6ee; color: #17683a;}}
.pill-l0 {{background: #f3f4f6; color: #4b5563;}} .pill-lm1 {{background: #fdf1e3; color: #8f4f0a;}}
.pill-lm2 {{background: #fde4e4; color: #b42323;}} .pill-nd {{background: transparent; color: {FAINT}; border: 1px dashed #9ca3af;}}
.meter {{display: flex; gap: 3px; margin: 8px 0 2px 0;}}
.meter i {{flex: 1; height: 6px; border-radius: 3px; background: #e9ebef;}}
.sumbar {{display: flex; align-items: center; gap: 18px; flex-wrap: wrap; background: #fafbff; border: 1px solid {BORDER};
          border-radius: 18px; padding: 16px 20px; margin: 4px 0 12px 0; box-shadow: 0 1px 2px rgba(0,0,0,.04), 0 8px 24px rgba(0,0,0,.05);}}
.sumbar .big {{font-size: 1.4rem; font-weight: 700; padding: 7px 20px; box-shadow: 0 1px 4px rgba(16,24,40,.10);}}
.sumscale {{flex: 1; min-width: 260px;}}
.sumscale .labs {{display: flex; justify-content: space-between; font-size: .76rem; color: {MUTED}; margin-top: 2px;}}
.stabrow {{display: flex; align-items: center; gap: 14px; flex-wrap: wrap; margin: 2px 0 2px 0;}}
.stab {{display: inline-flex; align-items: center; gap: 6px; font-size: .82rem; color: {MUTED};}}
.stab.cur b {{color: {INK};}}
.stab .pill {{margin-right: 0;}}
.scalebox {{font-size: .88rem;}}
.scalebox table {{width: 100%; border-collapse: collapse;}}
.scalebox td {{padding: 5px 8px; border-bottom: 1px solid #eef0f3; vertical-align: top;}}
.scalebox td:first-child {{white-space: nowrap; font-weight: 650; font-variant-numeric: tabular-nums; width: 90px;}}

/* letture */
.insight {{border-left: 3px solid {ACCENT}; background: #f8f9ff; border-radius: 0 10px 10px 0; padding: 9px 13px;
           margin: 7px 0; font-size: .92rem; color: #1f2937;}}
.insight.warn {{border-left-color: #e0953b; background: #fffaf3;}}

/* tabelle */
table.tbl {{width: 100%; border-collapse: separate; border-spacing: 0 4px; font-size: .92rem;}}
table.tbl th {{font-size: .76rem; text-transform: uppercase; letter-spacing: .05em; color: #3f4a8a; font-weight: 700;
               text-align: center; padding: 2px 6px 6px; border-bottom: 2px solid #d6dbfb;}}
table.tbl td:first-child {{font-weight: 650; color: {INK};}}
table.tbl th:first-child, table.tbl td:first-child {{text-align: left;}}
table.tbl td {{padding: 7px 6px; text-align: center; font-variant-numeric: tabular-nums;}}
table.tbl td.cell {{border-radius: 9px;}}
/* righe alternate in due tinte tenui (azzurro-lilla e verde acqua); la matrice delle correlazioni ha celle già colorate: esclusa */
table.tbl tr:not(:has(td.cell)):nth-child(even) td {{background: {ZEBRA[0]};}}
table.tbl tr:not(:has(td.cell)):nth-child(odd):not(:first-child) td {{background: {ZEBRA[1]};}}
table.tbl tr:not(:has(td.cell)) td:first-child {{border-radius: 10px 0 0 10px; padding-left: 10px;}}
table.tbl tr:not(:has(td.cell)) td:last-child {{border-radius: 0 10px 10px 0; padding-right: 10px;}}
.legend {{margin-top: 10px; font-size: .8rem; color: {MUTED};}}
.legend .bar {{height: 8px; border-radius: 6px; background: {gradient_css()}; margin-bottom: 3px;}}
.legend .row {{display: flex; justify-content: space-between;}}

/* barra dell'intervallo di confidenza del beta */
.ci {{position: relative; height: 22px; min-width: 170px;}}
.ci-track {{position: absolute; left: 0; right: 0; top: 10px; height: 2px; background: #e5e7eb;}}
.ci-tick {{position: absolute; top: 5px; width: 1px; height: 12px; background: #c4c8d0;}}
.ci-tick span {{position: absolute; top: 14px; left: -6px; font-size: 11px; color: {MUTED};}}
.ci-range {{position: absolute; top: 7px; height: 8px; border-radius: 6px; background: #c7cdfb;}}
.ci-range.ns {{background: #e5e7eb;}}
.ci-dot {{position: absolute; top: 5px; width: 12px; height: 12px; margin-left: -6px; border-radius: 50%;
          background: {ACCENT}; border: 2px solid #fff; box-shadow: 0 0 0 1px {ACCENT};}}
.ci-dot.ns {{background: {FAINT}; box-shadow: 0 0 0 1px {FAINT};}}

/* navigazione a segmenti */
[data-testid="stSegmentedControl"] button {{font-weight: 600;}}
.stTabs [data-baseweb="tab-list"] {{gap: 4px;}}
.stTabs [data-baseweb="tab"] {{font-weight: 600; border-radius: 980px; padding: 6px 14px;}}
[data-testid="stSegmentedControl"] {{border-radius: 980px;}}
[data-testid="stSegmentedControl"] button {{border-radius: 980px;}}
.term-what {{color: {INK};}}
.term-k {{font-size: .76rem; text-transform: uppercase; letter-spacing: .05em; font-weight: 600; color: {MUTED};
          margin-top: 10px;}}
</style>"""


def inject() -> None:
    st.markdown(CSS, unsafe_allow_html=True)
