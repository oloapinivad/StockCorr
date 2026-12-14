"""Uso da terminale:  python -m corrtool IE00BJ5JNZ06 [altri ISIN o ticker] [--ticker CBUF.DE] [--refresh]"""
from __future__ import annotations

import argparse
import sys

from .config import load_config, save_isin_choice
from .evaluate import evaluate, load_portfolio, load_reference_prices
from .prices import yahoo_info, yahoo_prices
from .resolve import is_isin, pick_best, resolve


def _fetch(cfg):
    def f(sym):
        s = yahoo_prices(sym, cfg.cache_max_age_hours)
        return s, yahoo_info(sym).get("currency")
    return f


def resolve_ticker(q: str, cfg, forced: str | None = None) -> str:
    if forced:
        return forced
    ticker, cands = resolve(q, cfg.known_isins)
    if cands:
        best = pick_best(cands, _fetch(cfg)) or ticker
        print(f"  {q}: candidati {', '.join(c.symbol + ' (' + c.exchange + ')' for c in cands[:6])} -> scelgo {best}")
        if best and is_isin(q):
            save_isin_choice(q, best)
        ticker = best
    if not ticker:
        raise SystemExit(f"Nessuna quotazione trovata per {q}. Riprova con --ticker.")
    return ticker


def fmt_corr(c) -> str:
    if c is None:
        return "     –      "
    mark = " " if c.significant else "°"
    return f"{c.r:+.2f}{mark} n={c.n:<4d}"


def print_report(rep) -> None:
    print()
    print(f"== {rep.name}  [{rep.ticker}]")
    print(f"   dati dal {rep.start:%d/%m/%Y} al {rep.end:%d/%m/%Y} ({rep.weeks} settimane), volatilità annua {rep.vol:.1%}")
    for w in rep.warnings:
        print(f"   ATTENZIONE: {w}")
    print()
    print(f"   {'Riferimento':45s} {'Totale':14s} {'Ultimi 2 anni':14s} {'Ultimi 6 mesi':14s}")
    for k, lab in rep.labels.items():
        print(f"   {lab[:45]:45s} {fmt_corr(rep.windows.full.get(k)):14s} {fmt_corr(rep.windows.y2.get(k)):14s} "
              f"{fmt_corr(rep.windows.m6.get(k)):14s}")
    print("   ° = non significativa al livello scelto (da leggere come zero)")
    print()
    if rep.downside:
        print(f"   Correlazione nelle settimane di calo dell'azionario: {fmt_corr(rep.downside)}")
    for lab, b in (("Beta azionario", rep.beta_equity), ("Sensibilità ai tassi (governativi 7-10)", rep.beta_rates),
                   ("Beta verso il portafoglio", rep.beta_port),
                   ("Beta azionario nei ribassi", rep.beta_down), ("Beta azionario nei rialzi", rep.beta_up)):
        if b:
            print(f"   {lab}: {b.beta:+.2f} [{b.lo:+.2f}, {b.hi:+.2f}]  R² {b.r2:.0%}  rischio proprio {b.resid_vol:.1%}")
    for lab, effs in (("storico", rep.effects_full), ("ultimi 2 anni", rep.effects_2y)):
        for e in effs:
            print(f"   Aggiungendo il {e.weight:.0%} ({lab}): volatilità portafoglio {e.vol_before:.2%} -> "
                  f"{e.vol_after:.2%} ({e.delta * 100:+.2f} punti)")
    print()
    for line in rep.reading():
        print(f"   • {line}")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Correlazioni di un titolo con i riferimenti e con il portafoglio")
    ap.add_argument("query", nargs="+", help="ISIN o ticker Yahoo")
    ap.add_argument("--ticker", help="forza il ticker Yahoo (solo con un titolo)")
    ap.add_argument("--refresh", action="store_true", help="riscarica tutti i prezzi")
    a = ap.parse_args(argv)
    cfg = load_config()
    print("Carico riferimenti e portafoglio...")
    refs, labels = load_reference_prices(cfg, a.refresh)
    port, _, warns = load_portfolio(cfg, a.refresh)
    for w in warns:
        print(f"  avviso portafoglio: {w}")
    for q in a.query:
        t = resolve_ticker(q, cfg, a.ticker if len(a.query) == 1 else None)
        s = yahoo_prices(t, cfg.cache_max_age_hours, a.refresh)
        rep = evaluate(q, t, cfg, refs, labels, port, s, yahoo_info(t).get("name"))
        print_report(rep)
    return 0


if __name__ == "__main__":
    sys.exit(main())
