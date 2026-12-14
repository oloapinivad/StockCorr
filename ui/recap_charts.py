"""Grafici Plotly della pagina «Recap»: stessi stili di charts.py, colori coerenti per etichetta in tutti i grafici."""
from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go

from . import theme as T
from .charts import BASE, GRID

P = T.PAL
COMMON = {"Liquidità": P["grey"], "Non classificato": "#e5e7eb", "Fondo pensione": P["violet"], "Fondo pensione (Italia)": P["violet"],
          "Fondo Perseo Sirio": P["violet"], "Monetario": P["teal"], "Materie prime": P["gold"], "Oro e materie prime": P["gold"]}
# colori fissi PER DIMENSIONE: la stessa etichetta ha sempre lo stesso colore in torta, aree e tabelle; dimensioni diverse non si imitano
# (Europa non è del colore delle Azioni). Il viola è riservato al fondo pensione.
FIXED = {
    "classe": {"Azioni": P["indigo"], "Obbligazioni": P["amber"], "Altro": P["slate"]},
    "geografia": {"Europa": P["sky"], "Italia": P["green"], "America": P["coral"], "Asia/Pacifico": P["gold"], "Globale": P["slate"]},
    "strumento": {"Exchange Traded Fund": P["indigo"], "Obbligazione": P["amber"], "Azione": P["teal"], "Fondo Azionario": P["sky"]},
    "emittente": {"Governativi": P["amber"], "Societarie (corporate)": P["pink"], "Obbligazioni miste": P["brown"],
                  "Azioni diversificate (fondi/ETF)": P["indigo"], "Banche": P["sky"], "Utilities": P["lime"], "Energia": P["coral"],
                  "Consumi": P["magenta"], "Altre azioni singole": P["slate"]},
    "gestore": {},
}
RISK = {"1": "#a8d8cf", "2": "#7cc7b8", "3": "#d9e6a0", "4": "#fbeeb8", "5": "#f8c99a", "6": "#ee9fa3", "7": "#b3779f"}
CYCLE = [P[k] for k in ("indigo", "amber", "teal", "pink", "sky", "green", "coral", "gold", "magenta", "lime", "brown", "slate")]


def _tint(hex_: str, f: float) -> str:
    """Schiarisce un colore (f in 0..1) per quando le etichette superano la palette: resta distinguibile, mai identico."""
    c = [int(hex_[i:i + 2], 16) for i in (1, 3, 5)]
    return "#%02x%02x%02x" % tuple(round(x + (255 - x) * f) for x in c)


def colors(labels, dim: str | None = None) -> dict[str, str]:
    """Colore di ogni etichetta: fisso per (dimensione, etichetta); le altre prendono il primo colore del ciclo non ancora usato nel grafico.
    Nello stesso grafico due etichette non hanno mai lo stesso colore (se la palette finisce, si usa una tinta più chiara)."""
    labels = list(labels)
    fixed = {**COMMON, **FIXED.get(dim or "", {})}
    out: dict[str, str] = {}
    used: set[str] = set()
    for lab in labels:
        c = RISK.get(str(lab)) if dim == "rischio" else fixed.get(lab)
        if c and c not in used:
            out[lab] = c
            used.add(c)
    free = [c for c in CYCLE if c not in used and c not in {v for v in fixed.values() if v not in used}]
    spare = [c for c in CYCLE if c not in used]
    lap = 0
    for lab in labels:
        if lab in out:
            continue
        if free:
            c = free.pop(0)
        else:
            lap += 1
            c = _tint(CYCLE[(lap - 1) % len(CYCLE)], min(0.25 + 0.2 * ((lap - 1) // len(CYCLE)), 0.7))
        out[lab] = c
        used.add(c)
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
    fig.add_trace(go.Scatter(x=ts.index, y=ts["liquidita"], name="Liquidità", mode="lines", stackgroup="v",
                             line=dict(width=0), fillcolor="rgba(180,186,197,.55)", hovertemplate="%{y:,.0f} €<extra>Liquidità</extra>"))
    fig.add_trace(go.Scatter(x=ts.index, y=ts["pensione"], name="Fondo pensione", mode="lines", stackgroup="v",
                             line=dict(width=0), fillcolor="rgba(138,95,176,.5)", hovertemplate="%{y:,.0f} €<extra>Fondo pensione</extra>"))
    fig.add_trace(go.Scatter(x=ts.index, y=ts["valore"], name="Valore totale", mode="lines", line=dict(width=1.2, color="#3b4bc0"),
                             hovertemplate="%{y:,.0f} €<extra>Valore totale</extra>"))
    fig.add_trace(go.Scatter(x=ts.index, y=ts["versato"], name="Soldi messi (versato netto)", mode="lines", line=dict(width=2, color="#111827", shape="hv"),
                             customdata=(ts["valore"] - ts["versato"]).to_numpy(),
                             hovertemplate="%{y:,.0f} € messi · utile finora %{customdata:+,.0f} €<extra>Versato netto</extra>"))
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


def stack_chart(e: pd.DataFrame, pct: bool, dim: str | None = None) -> go.Figure:
    """Composizione nel tempo: euro oppure % del totale."""
    col = colors(e.columns, dim)
    fig = go.Figure()
    base = e.sum(axis=1).where(lambda s: s > 0)
    for k in e.columns:
        y = e[k] / base * 100 if pct else e[k]
        fig.add_trace(go.Scatter(x=e.index, y=y, name=str(k), mode="lines", stackgroup="s", line=dict(width=0.5, color="#fff"),
                                 fillcolor=col[k], hovertemplate=("%{y:.1f}%" if pct else "%{y:,.0f} €") + f"<extra>{k}</extra>"))
    return _layout(fig, 360, yaxis=dict(ticksuffix="%" if pct else " €", tickformat=".0f" if pct else ",.0f",
                                         range=[0, 100] if pct else None, **GRID), xaxis=dict(**GRID))


def donut(now: pd.Series, title: str = "", dim: str | None = None) -> go.Figure:
    now = now[now > 0.5].sort_values(ascending=False)
    col = colors(now.index, dim)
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
    fig.add_trace(go.Bar(x=y.index, y=y["incassi"], name="Cedole e dividendi incassati", marker_color=T.PAL["amber"],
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
