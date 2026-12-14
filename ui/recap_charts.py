"""Grafici Plotly della pagina «Recap»: stessi stili di charts.py, colori coerenti per etichetta in tutti i grafici."""
from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go

from . import theme as T
from .charts import BASE, GRID

FIXED = {"Azioni": "#5b6ef5", "Obbligazioni": "#e9a45c", "Liquidità": "#b4bac5", "Monetario": "#4f9d99",
         "Materie prime": "#c9a227", "Governativi": "#e9a45c", "Societarie (corporate)": "#d9778f", "Obbligazioni miste": "#c97b4a",
         "Azioni diversificate (fondi/ETF)": "#5b6ef5", "Banche": "#4f9d99", "Utilities": "#9bb85a", "Energia": "#6b8fd6",
         "Consumi": "#b3779f", "Oro e materie prime": "#c9a227", "Altre azioni singole": "#8a5fb0", "Fondo pensione": "#8a5fb0", "Fondo pensione (Italia)": "#8a5fb0", "Fondo Perseo Sirio": "#8a5fb0", "Non classificato": "#e5e7eb",
         "Europa": "#5b6ef5", "Italia": "#4f9d99", "America": "#e9a45c", "Asia/Pacifico": "#d9778f", "Globale": "#8a5fb0",
         "Exchange Traded Fund": "#5b6ef5", "Obbligazione": "#e9a45c", "Azione": "#4f9d99", "Fondo Azionario": "#8a5fb0"}
RISK = {"1": "#a8d8cf", "2": "#7cc7b8", "3": "#d9e6a0", "4": "#fbeeb8", "5": "#f8c99a", "6": "#ee9fa3", "7": "#b3779f"}
CYCLE = ["#5b6ef5", "#e9a45c", "#4f9d99", "#d9778f", "#8a5fb0", "#c9a227", "#6b8fd6", "#9bb85a", "#c97b4a", "#7a8699",
         "#b3779f", "#3f8f6b"]


def colors(labels) -> dict[str, str]:
    out, i = {}, 0
    for lab in labels:
        if lab in FIXED:
            out[lab] = FIXED[lab]
        elif str(lab) in RISK:
            out[lab] = RISK[str(lab)]
        else:
            out[lab] = CYCLE[i % len(CYCLE)]
            i += 1
    return out


def _layout(fig: go.Figure, h: int = 340, **kw) -> go.Figure:
    fig.update_layout(height=h, margin=dict(l=10, r=10, t=44, b=10), hovermode="x unified", separators=". ",
                      legend=dict(orientation="h", yanchor="bottom", y=1.0, x=0), **{**BASE, **kw})
    return fig


def value_chart(ts: pd.DataFrame) -> go.Figure:
    """Valore totale (titoli + liquidità) contro versato netto: la distanza è l'utile in euro."""
    fig = go.Figure()
    fig.add_trace(go.Scatter(x=ts.index, y=ts["titoli"], name="Titoli", mode="lines", stackgroup="v", line=dict(width=0),
                             fillcolor="rgba(91,110,245,.55)", hovertemplate="%{y:,.0f} €<extra>Titoli</extra>"))
    fig.add_trace(go.Scatter(x=ts.index, y=ts["liquidita"].clip(lower=0), name="Liquidità", mode="lines", stackgroup="v",
                             line=dict(width=0), fillcolor="rgba(180,186,197,.55)", hovertemplate="%{y:,.0f} €<extra>Liquidità</extra>"))
    fig.add_trace(go.Scatter(x=ts.index, y=ts["pensione"].clip(lower=0), name="Fondo pensione", mode="lines", stackgroup="v",
                             line=dict(width=0), fillcolor="rgba(138,95,176,.5)", hovertemplate="%{y:,.0f} €<extra>Fondo pensione</extra>"))
    fig.add_trace(go.Scatter(x=ts.index, y=ts["versato"], name="Versato netto", mode="lines", line=dict(width=2, color="#111827", shape="hv"),
                             hovertemplate="%{y:,.0f} €<extra>Versato netto</extra>"))
    return _layout(fig, yaxis=dict(ticksuffix=" €", tickformat=",.0f", **GRID), xaxis=dict(**GRID))


def twr_chart(tw: pd.Series, dd: pd.Series) -> go.Figure:
    """Indice TWR (base 100) e, sotto, distanza dal massimo precedente."""
    from plotly.subplots import make_subplots
    fig = make_subplots(rows=2, cols=1, shared_xaxes=True, row_heights=[0.68, 0.32], vertical_spacing=0.06)
    fig.add_trace(go.Scatter(x=tw.index, y=tw.values, name="Indice (base 100)", mode="lines", line=dict(width=2.2, color=T.ACCENT),
                             hovertemplate="%{y:.1f}<extra>Indice</extra>"), 1, 1)
    fig.add_hline(y=100, line_width=1, line_color="#d1d5db", row=1, col=1)
    fig.add_trace(go.Scatter(x=dd.index, y=dd.values * 100, name="Dal massimo", mode="lines", fill="tozeroy",
                             line=dict(width=1.2, color="#e06666"), fillcolor="rgba(224,102,102,.18)",
                             hovertemplate="%{y:.1f}%<extra>Dal massimo</extra>"), 2, 1)
    fig.update_yaxes(title_text="base 100", **GRID, row=1, col=1)
    fig.update_yaxes(ticksuffix="%", **GRID, row=2, col=1)
    fig.update_xaxes(**GRID)
    return _layout(fig, 420, showlegend=False)


def stack_chart(e: pd.DataFrame, pct: bool) -> go.Figure:
    """Composizione nel tempo: euro oppure % del totale."""
    col = colors(e.columns)
    fig = go.Figure()
    base = e.sum(axis=1).where(lambda s: s > 0)
    for k in e.columns:
        y = e[k] / base * 100 if pct else e[k]
        fig.add_trace(go.Scatter(x=e.index, y=y, name=str(k), mode="lines", stackgroup="s", line=dict(width=0.5, color="#fff"),
                                 fillcolor=col[k], hovertemplate=("%{y:.1f}%" if pct else "%{y:,.0f} €") + f"<extra>{k}</extra>"))
    return _layout(fig, 360, yaxis=dict(ticksuffix="%" if pct else " €", tickformat=".0f" if pct else ",.0f",
                                         range=[0, 100] if pct else None, **GRID), xaxis=dict(**GRID))


def donut(now: pd.Series, title: str = "") -> go.Figure:
    now = now[now > 0.5].sort_values(ascending=False)
    col = colors(now.index)
    fig = go.Figure(go.Pie(labels=[str(k) for k in now.index], values=now.values, hole=0.58, sort=False, direction="clockwise",
                           marker=dict(colors=[col[k] for k in now.index], line=dict(color="#fff", width=2)),
                           texttemplate="%{percent:.1%}", textfont=dict(size=12), insidetextorientation="horizontal",
                           hovertemplate="%{label}: %{value:,.0f} € (%{percent})<extra></extra>"))
    fig.add_annotation(text="<b>" + f"{now.sum():,.0f}".replace(",", " ") + " €</b>", x=0.5, y=0.5, showarrow=False, font=dict(size=15, color=T.INK))
    fig.update_layout(height=340, margin=dict(l=10, r=10, t=10, b=10), legend=dict(font=dict(size=12)), separators=". ", **BASE)
    return fig


def line_chart(s: pd.Series, name: str, color: str, fmt: str, yrange=None, suffix: str = "") -> go.Figure:
    fig = go.Figure(go.Scatter(x=s.index, y=s.values, name=name, mode="lines", line=dict(width=2.2, color=color),
                               hovertemplate=f"%{{y:{fmt}}}{suffix}<extra>{name}</extra>"))
    return _layout(fig, 260, showlegend=False, yaxis=dict(range=yrange, ticksuffix=suffix, **GRID), xaxis=dict(**GRID))


def yearly_chart(y: pd.DataFrame) -> go.Figure:
    """Per anno: versato netto e plusvalenza (barre) e incassi da cedole/dividendi (barre separate)."""
    fig = go.Figure()
    fig.add_trace(go.Bar(x=y.index, y=y["versato"], name="Versato netto", marker_color="#b4bac5",
                         hovertemplate="%{y:,.0f} €<extra>Versato netto</extra>"))
    fig.add_trace(go.Bar(x=y.index, y=y["plusvalenza"], name="Plusvalenza (valore − versato)",
                         marker_color=[T.LV[2][0] if v >= 0 else T.LV[-2][0] for v in y["plusvalenza"]],
                         hovertemplate="%{y:,.0f} €<extra>Plusvalenza</extra>"))
    fig.add_trace(go.Bar(x=y.index, y=y["incassi"], name="Cedole e dividendi incassati", marker_color="#e9a45c",
                         hovertemplate="%{y:,.0f} €<extra>Incassi</extra>"))
    fig.update_layout(barmode="group", bargap=0.25)
    return _layout(fig, 320, yaxis=dict(ticksuffix=" €", tickformat=",.0f", **GRID), xaxis=dict(type="category", **GRID))


def projection_chart(hist: pd.Series, base: pd.Series, lo: pd.Series, hi: pd.Series) -> go.Figure:
    fig = go.Figure()
    fig.add_trace(go.Scatter(x=hist.index, y=hist.values, name="Valore storico", mode="lines", line=dict(width=2.2, color="#111827"),
                             hovertemplate="%{y:,.0f} €<extra>Storico</extra>"))
    fig.add_trace(go.Scatter(x=hi.index, y=hi.values, name="Rendimento + 2 punti", mode="lines", line=dict(width=0),
                             showlegend=False, hoverinfo="skip"))
    fig.add_trace(go.Scatter(x=lo.index, y=lo.values, name="Fascia ±2 punti", mode="lines", line=dict(width=0), fill="tonexty",
                             fillcolor="rgba(91,110,245,.16)", hoverinfo="skip"))
    fig.add_trace(go.Scatter(x=base.index, y=base.values, name="Scenario", mode="lines", line=dict(width=2.4, color=T.ACCENT, dash="dash"),
                             hovertemplate="%{y:,.0f} €<extra>Scenario</extra>"))
    return _layout(fig, 340, yaxis=dict(ticksuffix=" €", tickformat=",.0f", **GRID), xaxis=dict(**GRID))
