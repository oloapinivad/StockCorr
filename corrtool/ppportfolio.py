"""Portafoglio letto da Portfolio Performance: fonte unica per «Valuta un titolo», Recap e Interventi.

Le posizioni sono i titoli con quote > 0 all'ultima data (fondo pensione escluso: non ha prezzi), con peso = valore / valore dei titoli.
La liquidità del conto non è una posizione: non ha serie di prezzi (la considera solo «Interventi»). Prezzi da PP per ISIN.
Il file è solo letto. Se qualcosa non va (file assente, titoli senza ISIN) il chiamante ricade sul portafoglio manuale.
"""
from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path

NOMI_FILE = "nomi.yaml"                           # facoltativo, nella cartella dei dati: {ISIN: nome breve}
MAX_LEN = 30
_DROP = re.compile(r"\s*\b(UCITS|ETF|ETC|ICAV|UCI|UE|Dist|Acc|Inc|Class|RD|FILT|DIS)\b\.?|\((Dist|Acc|Inc)\)"
                   r"|\bEUR\b(?=\s*(\(|$))|\bUSD\b(?=\s*(\(|$))|\s\b[EU]$", re.I)
_ABBR = [("NW ENRG", "New Energy"), ("BNP Paribas", "BNP"), ("Xtrackers II", "Xtrackers"), ("OvernightRate Swap", "Overnight"),
         ("Floating Rate EURO", "Floating Rate"), ("Socially Responsible", "SRI"), ("Fossil Free", "FF"), ("Government", "Gov"), ("Inflation-Linked", "Infl-Linked"),
         ("Corporate", "Corp"), ("Emerging Markets", "EM"), ("Developed", "Dev"), ("Overnight Rate Swap", "Overnight"),
         ("Bloomberg", "Bbg"), ("Physical", "Phys"), ("Sanpaolo", "SP"), ("Premio", "Prem."), ("Impatto", "Imp.")]


def short_name(name: str) -> str:
    """Nome breve per grafici e tabelle: toglie ETF/UCITS/(Dist)/valuta e abbrevia le parole lunghe; sotto `MAX_LEN` caratteri se possibile."""
    n = _DROP.sub(" ", name)
    n = re.sub(r"\s+", " ", n).strip(" -·")
    n = re.sub(r"NW ENRG", "New Energy", n, flags=re.I)
    for a, b in _ABBR:
        if len(n) <= MAX_LEN:
            break
        n = re.sub(re.escape(a), b, n, flags=re.I)
    n = re.sub(r"\s+", " ", n).strip(" -·")
    return n if len(n) <= MAX_LEN + 6 else n[:MAX_LEN + 5].rstrip() + "…"


def _overrides() -> dict[str, str]:
    import yaml

    from .config import DATA
    f = DATA / NOMI_FILE
    try:
        d = yaml.safe_load(f.read_text(encoding="utf-8")) if f.exists() else {}
    except Exception:
        d = {}
    return {str(k).upper(): str(v) for k, v in (d or {}).items()}


MIN_VALUE = 1.0                                   # euro: sotto, la posizione è chiusa
KIND_CLASS = {"Azione": "azioni", "Obbligazione": "obbligazioni"}


def _asset_class(pp, uid: str) -> str:
    mix: dict[str, float] = {}
    for path, w in pp.taxonomies.get("Kind", {}).get(uid, []):
        top = [x for x in path if x != "Investito"]
        k = KIND_CLASS.get(top[0]) if top else None
        mix[k or "altro"] = mix.get(k or "altro", 0.0) + w
    return max(mix, key=mix.get) if mix else "altro"


@lru_cache(maxsize=4)
def _positions(path: str, mtime: float) -> tuple[tuple[dict, ...], tuple[str, ...]]:
    from .ppdata import holdings_shares, load_pp, values_by_security

    pp = load_pp(path)
    vals = values_by_security(pp)
    last = vals.iloc[-1]
    rows, warns = [], []
    ov = _overrides()
    pension = {u for u, ks in pp.taxonomies.get("Kind", {}).items() if any("Fondo Pensione" in p for p, _ in ks)}
    held = [u for u in last.index if last[u] > MIN_VALUE and u not in pension]
    total = float(sum(last[u] for u in held))
    for u in held:
        s = pp.securities.loc[u]
        isin = (s.get("isin") or "").strip() if hasattr(s, "get") else ""
        name = str(s["name"]).strip()
        if not isin:
            warns.append(f"{name}: manca l'ISIN in Portfolio Performance, esclusa dal portafoglio")
            continue
        rows.append({"name": ov.get(isin.upper()) or short_name(name), "isin": isin, "ticker": None, "source": "pp", "pp_isin": isin,
                     "weight": round(float(last[u]) / total * 100, 4), "asset_class": _asset_class(pp, u)})
    seen: dict[str, int] = {}
    for r in sorted(rows, key=lambda r: -r["weight"]):          # nomi unici: se due coincidono si distingue con l'ISIN
        seen[r["name"]] = seen.get(r["name"], 0) + 1
    dup = {n for n, c in seen.items() if c > 1}
    for r in rows:
        if r["name"] in dup:
            r["name"] = f"{r['name']} ({r['isin'][-4:]})"
    rows.sort(key=lambda r: -r["weight"])
    return tuple(rows), tuple(warns)


def positions_from_pp(pp_file: Path | str | None) -> tuple[list[dict], list[str]]:
    """(posizioni come dizionari di `config.portfolio`, avvisi). Lista vuota se il file non c'è o non si legge."""
    if not pp_file:
        return [], []
    p = Path(pp_file).expanduser()
    if not p.exists():
        return [], []
    try:
        rows, warns = _positions(str(p), p.stat().st_mtime)
    except Exception as e:                       # file cambiato formato, XML incompleto...
        return [], [f"Portfolio Performance non leggibile: {e}"]
    return [dict(r) for r in rows], list(warns)
