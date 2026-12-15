"""Grafici Plotly in stile pulito: sfondo trasparente (la scheda è bianca), griglia leggera."""
from __future__ import annotations

import re

import numpy as np
import pandas as pd
import plotly.graph_objects as go

from corrtool import stats as S

from . import theme as T

BASE = dict(plot_bgcolor="rgba(0,0,0,0)", paper_bgcolor="rgba(0,0,0,0)", font=dict(family=T.FONT, color=T.INK, size=12))
GRID = dict(gridcolor="#eef0f3", zeroline=False, linecolor="#e5e7eb")


def group_sort(series: dict[str, pd.Series], groups: dict[str, str]) -> dict[str, pd.Series]:
    rank = {g: i for i, g in enumerate(T.GROUP_ORDER)}
    return dict(sorted(series.items(), key=lambda kv: rank.get(groups.get(kv[0], "Altro"), 99)))


def heatmap(prices: dict[str, pd.Series], alpha: float, since=None, groups: dict[str, str] | None = None) -> go.Figure:
    R, P, N = S.corr_matrix(prices, alpha, since)
    keys = list(R.index)
    z = R.to_numpy(copy=True)
    text = np.empty(z.shape, dtype=object)
    for i in range(len(keys)):
        for j in range(len(keys)):
            v, p = z[i, j], P.iloc[i, j]
            if j > i or np.isnan(v):
                z[i, j], text[i, j] = np.nan, ""
            elif p >= alpha:
                text[i, j], z[i, j] = (f"<i>{v:.2f}</i>" if len(keys) <= 12 else f"<i>{v:.2f}</i>".replace("0.", ".")), 0.0   # non significativa: neutra
            else:
                text[i, j] = f"{v:.2f}" if len(keys) <= 12 else f"{v:.2f}".replace("0.", ".").replace("1.00", "1")
    fig = go.Figure(go.Heatmap(z=z, x=keys, y=keys, zmin=-1, zmax=1, colorscale=T.SCALE, text=text,
                               texttemplate="%{text}", textfont=dict(size=11 if len(keys) <= 12 else 10), xgap=2, ygap=2,
                               colorbar=dict(thickness=10, len=0.6, outlinewidth=0, tickfont=dict(size=11)),
                               hovertemplate="%{y} / %{x}: %{text}<extra></extra>"))
    if groups:
        gl = [groups.get(k, "Altro") for k in keys]
        many = len(keys) > 12          # molte posizioni: sull'asse x solo il numero, a sinistra «n · nome» (le etichette lunghe schiacciavano la griglia)
        lab = lambda k: (re.sub(r"\s*\(\d+[.,]?\d*%\)$", "", k)[:22].rstrip() + ("…" if len(re.sub(r"\s*\(\d+[.,]?\d*%\)$", "", k)) > 22 else "")) if many else k
        ticks = [f"<span style='color:{T.GROUP_COL.get(g, T.INK)}'>{f'{n_ + 1} · ' if many else ''}{lab(k)}</span>"
                 for n_, (k, g) in enumerate(zip(keys, gl))]
        xt = [f"<span style='color:{T.GROUP_COL.get(g, T.INK)}'>{n_ + 1}</span>" for n_, g in enumerate(gl)] if many else ticks
        fig.update_xaxes(tickmode="array", tickvals=keys, ticktext=xt)
        fig.update_yaxes(tickmode="array", tickvals=keys, ticktext=ticks)
        for i in range(1, len(keys)):
            if gl[i] != gl[i - 1]:
                fig.add_shape(type="line", x0=i - 0.5, x1=i - 0.5, y0=-0.5, y1=len(keys) - 0.5,
                              line=dict(color="#9ca3af", width=1.2, dash="dot"))
                fig.add_shape(type="line", y0=i - 0.5, y1=i - 0.5, x0=-0.5, x1=len(keys) - 0.5,
                              line=dict(color="#9ca3af", width=1.2, dash="dot"))
        for n_, g in enumerate(dict.fromkeys(gl)):
            fig.add_annotation(xref="paper", yref="paper", x=0.86, y=0.97 - 0.045 * n_, xanchor="right",
                               showarrow=False, text=f"<b>● {g}</b>", font=dict(color=T.GROUP_COL.get(g, T.INK), size=12))
    fig.update_xaxes(tickangle=0 if (groups and len(keys) > 12) else -90, automargin=True, tickfont=dict(size=12), side="top" if (groups and len(keys) > 12) else "bottom")
    fig.update_yaxes(autorange="reversed", automargin=True, tickfont=dict(size=12))
    fig.update_layout(height=max(560, 30 * len(keys) + 220), margin=dict(l=10, r=10, t=10, b=10), **BASE)
    return fig


def rolling_chart(rep, cfg) -> go.Figure:
    fig = go.Figure()
    names = {cfg.equity_reference: rep.labels[cfg.equity_reference], cfg.rates_reference: rep.labels[cfg.rates_reference],
             "Portafoglio": "Portafoglio attuale"}
    colors = {cfg.equity_reference: T.EQ_COL, cfg.rates_reference: T.RATE_COL, "Portafoglio": T.PORT_COL}
    for k, s in rep.rolling.items():
        if len(s):
            fig.add_trace(go.Scatter(x=s.index, y=s.values, name=names[k], mode="lines", line=dict(width=2, color=colors[k]),
                                     hovertemplate="%{x|%d/%m/%Y}: %{y:+.2f}<extra>" + names[k] + "</extra>"))
    crit = S.critical_r(cfg.rolling_weeks, cfg.alpha)
    fig.add_hrect(y0=-crit, y1=crit, fillcolor="#f0f1f4", line_width=0, opacity=0.9,
                  annotation_text="zona non significativa", annotation_position="top left",
                  annotation_font=dict(size=11, color=T.MUTED))
    fig.update_layout(height=320, margin=dict(l=10, r=10, t=10, b=10), hovermode="x unified",
                      yaxis=dict(range=[-1, 1], title="r", **GRID), xaxis=dict(**GRID),
                      legend=dict(orientation="h", y=1.12, x=0), **BASE)
    return fig


def risk_bars(table: pd.DataFrame, groups: dict[str, str]) -> go.Figure:
    """Peso in capitale (grigio) contro quota di rischio (accento), per posizione; i nomi hanno il colore della classe."""
    t = table.sort_values("quota")
    ticks = [f"<span style='color:{T.GROUP_COL.get(groups.get(k, 'Altro'), T.MUTED)}'>{k}</span>" for k in t.index]
    fig = go.Figure()
    fig.add_trace(go.Bar(y=list(t.index), x=t["peso"], orientation="h", name="Peso in capitale", marker_color="#d9dce3",
                         hovertemplate="%{y}: %{x:.1f}% del capitale<extra></extra>"))
    fig.add_trace(go.Bar(y=list(t.index), x=t["quota"], orientation="h", name="Quota di rischio", marker_color=T.ACCENT,
                         hovertemplate="%{y}: %{x:.1f}% del rischio<extra></extra>"))
    fig.update_layout(barmode="group", bargap=0.35, height=max(320, 30 * len(t) + 90),
                      margin=dict(l=10, r=10, t=10, b=10), legend=dict(orientation="h", y=1.05, x=0),
                      xaxis=dict(title="% del totale", **GRID),
                      yaxis=dict(tickmode="array", tickvals=list(t.index), ticktext=ticks, **GRID), **BASE)
    return fig


PERF_COL = {"Titolo": T.ACCENT, "Portafoglio": "#111827", "ACWI": T.PAL["sky"], "Euro Aggregate": T.PAL["amber"], "Liquidità": T.PAL["grey"],
            "Dollaro in €": T.PAL["green"]}


def perf_chart(rb: pd.DataFrame) -> go.Figure:
    """Serie ribasate a 100: titolo, portafoglio e i tre riferimenti (azioni, obbligazioni, liquidità)."""
    fig = go.Figure()
    for k in rb.columns:
        main = k in ("Titolo", "Portafoglio")
        fig.add_trace(go.Scatter(x=rb.index, y=rb[k], name=k, mode="lines",
                                 line=dict(width=3 if k == "Titolo" else 2, color=PERF_COL.get(k, T.MUTED),
                                           dash="dot" if k == "Liquidità" else "dash" if k == "Dollaro in €" else "solid"),
                                 hovertemplate="%{y:.1f}<extra>" + k + "</extra>"))
    fig.add_hline(y=100, line_width=1, line_color="#d1d5db")
    fig.update_layout(height=360, margin=dict(l=10, r=10, t=10, b=10), hovermode="x unified",
                      yaxis=dict(title="100 € investiti", **GRID), xaxis=dict(**GRID),
                      legend=dict(orientation="h", y=1.1, x=0), **BASE)
    return fig


def drawdown_chart(df: pd.DataFrame) -> go.Figure:
    """Distanza dal massimo precedente: quanto si è sofferto e per quanto tempo."""
    fig = go.Figure()
    for k in ("Portafoglio", "Titolo"):
        if k in df:
            d = S.drawdown(df[k]) * 100
            fig.add_trace(go.Scatter(x=d.index, y=d.values, name=k, mode="lines", fill="tozeroy",
                                     line=dict(width=1.5, color=PERF_COL[k]),
                                     fillcolor="rgba(91,110,245,.18)" if k == "Titolo" else "rgba(17,24,39,.08)",
                                     hovertemplate="%{y:.1f}%<extra>" + k + "</extra>"))
    fig.update_layout(height=260, margin=dict(l=10, r=10, t=10, b=10), hovermode="x unified",
                      yaxis=dict(title="% dal massimo", ticksuffix="%", **GRID), xaxis=dict(**GRID),
                      legend=dict(orientation="h", y=1.15, x=0), **BASE)
    return fig


def beta_scatter(y: pd.Series, x: pd.Series, b: S.Beta | None, xname: str, yname: str) -> go.Figure:
    """Rendimenti settimanali del titolo (y) contro quelli del riferimento (x): il beta è la pendenza della retta."""
    df = pd.concat([y, x], axis=1, join="inner").dropna() * 100
    xv, yv = df.iloc[:, 1], df.iloc[:, 0]
    fig = go.Figure()
    fig.add_trace(go.Scatter(x=xv, y=yv, mode="markers", name="Settimane",
                             marker=dict(size=6, color=T.ACCENT, opacity=0.35),
                             hovertemplate=f"{xname}: %{{x:+.1f}}%<br>{yname}: %{{y:+.1f}}%<extra></extra>"))
    lim = float(max(xv.abs().max(), 1))
    grid = [-lim, lim]
    fig.add_trace(go.Scatter(x=grid, y=grid, mode="lines", name="beta = 1 (si muove come il riferimento)",
                             line=dict(color="#9ca3af", width=1.5, dash="dash"), hoverinfo="skip"))
    if b is not None:
        a0 = float(yv.mean() - b.beta * xv.mean())
        fig.add_trace(go.Scatter(x=grid, y=[a0 + b.beta * g for g in grid], mode="lines",
                                 name=f"retta stimata: beta = {b.beta:+.2f}", line=dict(color=T.INK, width=2.5),
                                 hoverinfo="skip"))
    fig.add_hline(y=0, line_width=1, line_color="#e5e7eb")
    fig.add_vline(x=0, line_width=1, line_color="#e5e7eb")
    fig.update_layout(height=380, margin=dict(l=10, r=10, t=10, b=10),
                      xaxis=dict(title=f"{xname}, rendimento settimanale %", ticksuffix="%", **GRID),
                      yaxis=dict(title=f"{yname} %", ticksuffix="%", **GRID),
                      legend=dict(orientation="h", y=1.12, x=0), **BASE)
    return fig


def _label(k: str) -> str:
    return k


def measures_chart(perfs: dict, caps: dict) -> go.Figure:
    """Sei piccoli grafici a barre affiancati (uno per misura), con una barra per serie e il valore scritto."""
    from plotly.subplots import make_subplots
    names = [k for k in perfs if perfs[k] is not None]
    spec = [  # titolo, funzione, formato, quale direzione è meglio (solo per la nota)
        ("Rendimento annualizzato", lambda k, p: p.cagr, "{:+.1%}"),
        ("Volatilità annua", lambda k, p: p.vol, "{:.1%}"),
        ("Calo massimo", lambda k, p: p.max_dd, "{:.1%}"),
        ("Rendimento per rischio", lambda k, p: p.sharpe, "{:.2f}"),
        ("Cattura dei ribassi", lambda k, p: (caps.get(k) or (None, None))[1], "{:.2f}"),
        ("Settimane positive", lambda k, p: p.pos_weeks, "{:.0%}"),
    ]
    fig = make_subplots(rows=2, cols=3, subplot_titles=[s[0] for s in spec], horizontal_spacing=0.08,
                        vertical_spacing=0.22)
    for i, (title, fn, fmt) in enumerate(spec):
        r, c = divmod(i, 3)
        vals = [fn(k, perfs[k]) for k in names]
        fig.add_trace(go.Bar(
            y=names, x=[0 if v is None else v for v in vals], orientation="h",
            marker_color=[PERF_COL.get(k, T.MUTED) for k in names],
            text=["n.d." if v is None else fmt.format(v) for v in vals], textposition="outside", cliponaxis=False,
            hovertemplate="%{y}: %{text}<extra></extra>", showlegend=False), row=r + 1, col=c + 1)
        fig.update_yaxes(autorange="reversed", showticklabels=(c == 0), row=r + 1, col=c + 1, **GRID)
        vs = [v for v in vals if v is not None] or [0]
        lo, hi = min(0, min(vs)), max(0, max(vs))
        pad = (hi - lo) * 0.38 or 1
        fig.update_xaxes(showticklabels=False, range=[lo - (pad if lo < 0 else 0), hi + pad], row=r + 1, col=c + 1,
                         gridcolor="#eef0f3", zeroline=True, zerolinecolor="#cbd0d8")
    fig.update_annotations(font=dict(size=12, color=T.MUTED))
    fig.update_layout(height=170 * 2 + 120, margin=dict(l=10, r=10, t=30, b=10), bargap=0.3, **BASE)
    return fig


def _wrap(name: str, width: int = 24) -> str:
    """Va a capo sugli spazi (al massimo tre righe) invece di accorciare con i puntini."""
    lines, cur = [], ""
    for w in name.split():
        if cur and len(cur) + 1 + len(w) > width:
            lines.append(cur)
            cur = w
        else:
            cur = f"{cur} {w}".strip()
    lines.append(cur)
    return "<br>".join(lines[:3])


def share_bars(rows: list[dict], color: str = T.ACCENT, height_per: int = 30) -> go.Figure:
    """Barre orizzontali di pesi percentuali (composizione); nomi a capo, mai tagliati; «Altri» è grigia."""
    import html as _h
    rows = [dict(r, nome=_h.unescape(r["nome"])) for r in rows]
    names = [_wrap(r["nome"]) for r in rows]
    cols = ["#d9dce3" if r["nome"].lower() in ("altri", "altro") else color for r in rows]
    fig = go.Figure(go.Bar(y=names, x=[r["peso"] for r in rows], orientation="h", marker_color=cols,
                           text=[f"{r['peso']:.1f}%".replace(".", ",") for r in rows], textposition="outside",
                           cliponaxis=False, customdata=[r["nome"] for r in rows],
                           hovertemplate="%{customdata}: %{x:.2f}%<extra></extra>"))
    top = max([r["peso"] for r in rows] or [1])
    lines = sum(n.count("<br>") + 1 for n in names)
    fig.update_layout(height=max(150, 22 * lines + 14 * len(rows) + 30), margin=dict(l=10, r=10, t=4, b=4), bargap=0.3,
                      xaxis=dict(visible=False, range=[0, top * 1.28]),
                      yaxis=dict(autorange="reversed", automargin=True, tickfont=dict(size=12), **GRID), **BASE)
    return fig
