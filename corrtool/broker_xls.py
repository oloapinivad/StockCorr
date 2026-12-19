"""Lettura dell'esportazione «Lista titoli» di un broker (file .xls/.xlsx con una riga per titolo).

Formato atteso (come lo esporta il broker): in testa «SOTTODEPOSITO: <intestatario>» e «CONTROVALORE SOTTODEPOSITO: 12.345,67», poi una
tabella con colonne Titolo, Isin, Mercato, Quantità, PrezzoCaricoMedio, UltimoPrezzo, PerditaProfitto..., Data, Controvalore, Valuta...
I numeri sono in formato italiano (punto per le migliaia, virgola per i decimali) e spesso sono testo. Il file è solo LETTO.

È una fotografia di oggi: niente operazioni, niente liquidità, niente storia. `corrtool/snapshot.py` ne ricava un portafoglio per Recap e Interventi.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

ISIN_RE = re.compile(r"^[A-Z]{2}[A-Z0-9]{9}[0-9]$")
REQUIRED = ("titolo", "isin", "quantita", "ultimoprezzo", "controvalore")


@dataclass
class Holdings:
    owner: str                       # intestatario dichiarato nel file (dato personale: non finisce mai in file o log del progetto)
    declared_total: float | None     # «CONTROVALORE SOTTODEPOSITO» dichiarato in testa
    asof: pd.Timestamp               # data dell'ultimo prezzo
    rows: pd.DataFrame               # titolo, isin, mercato, quantita, costo_medio, ultimo_prezzo, pl_abs, pl_pct, data, controvalore, valuta
    warnings: list[str] = field(default_factory=list)

    @property
    def total(self) -> float:
        return float(self.rows["controvalore"].sum())


def parse_number(x) -> float | None:
    """«5.000,00» → 5000.0; «-132,79» → −132.79; numeri veri passano; vuoto/illeggibile → None."""
    if x is None or x == "":
        return None
    if isinstance(x, (int, float)):
        return float(x)
    s = str(x).strip().replace("\u2212", "-").replace(" ", "").replace("\xa0", "")
    if not s:
        return None
    if "," in s:
        s = s.replace(".", "").replace(",", ".")
    elif s.count(".") > 1:
        s = s.replace(".", "")
    try:
        return float(s)
    except ValueError:
        return None


def parse_date(x) -> pd.Timestamp | None:
    """«18/12/2026 - 17:45» → 2026-12-18 (solo il giorno)."""
    m = re.search(r"(\d{1,2})/(\d{1,2})/(\d{4})", str(x))
    return pd.Timestamp(int(m.group(3)), int(m.group(2)), int(m.group(1))) if m else None


def _it(x: float) -> str:
    return f"{x:,.2f}".replace(",", " ").replace(".", ",")


def _key(h) -> str:
    return re.sub(r"[^a-z]", "", str(h).lower().replace("à", "a"))


def holdings_from_rows(table: list[list]) -> Holdings:
    """Interpreta le righe del foglio (liste di celle). Solleva ValueError con un messaggio chiaro se il formato non è quello atteso."""
    owner, declared = "", None
    head = None
    for i, r in enumerate(table):
        first = str(r[0]).strip() if r else ""
        up = first.upper()
        if up.startswith("SOTTODEPOSITO"):
            owner = first.split(":", 1)[-1].strip().title()
        elif up.startswith("CONTROVALORE SOTTODEPOSITO"):
            declared = parse_number(first.split(":", 1)[-1])
        keys = [_key(c) for c in r]
        if "isin" in keys and "titolo" in keys:
            head = (i, keys)
            break
    if head is None:
        raise ValueError("Non trovo la tabella dei titoli: mi aspetto le colonne «Titolo» e «Isin» (esportazione «Lista titoli» del broker).")
    i0, keys = head
    missing = [k for k in REQUIRED if k not in keys]
    if missing:
        raise ValueError("Mancano colonne nel file: " + ", ".join(missing))
    col = {k: keys.index(k) for k in keys if k}
    rows, warns = [], []
    for r in table[i0 + 1:]:
        if not any(str(c).strip() for c in r):
            continue
        g = lambda k, r=r: r[col[k]] if k in col and col[k] < len(r) else None
        isin = str(g("isin") or "").strip().upper()
        if not ISIN_RE.match(isin):
            if str(g("titolo") or "").strip():
                warns.append(f"Riga senza ISIN valido, ignorata: {str(g('titolo')).strip()}")
            continue
        qty, val = parse_number(g("quantita")), parse_number(g("controvalore"))
        if qty is None or val is None:
            warns.append(f"{isin}: quantità o controvalore illeggibili, ignorato")
            continue
        cur = str(g("valutacontrovalore") or g("valutaultimoprezzo") or "EUR").strip().upper() or "EUR"
        if cur != "EUR":
            warns.append(f"{isin}: valuta {cur}, non convertita (il programma lavora in euro)")
        rows.append({"titolo": str(g("titolo")).strip(), "isin": isin, "mercato": str(g("mercato") or "").strip(),
                     "quantita": qty, "costo_medio": parse_number(g("prezzocaricomedio")), "ultimo_prezzo": parse_number(g("ultimoprezzo")),
                     "pl_abs": parse_number(g("perditaprofittoassoluto")), "pl_pct": parse_number(g("perditaprofittopercentuale")),
                     "data": parse_date(g("data")), "controvalore": val, "valuta": cur})
    if not rows:
        raise ValueError("La tabella non contiene titoli.")
    df = pd.DataFrame(rows)
    if df["isin"].duplicated().any():       # lo stesso titolo su più mercati/righe: si somma
        agg = {"titolo": "first", "mercato": "first", "quantita": "sum", "costo_medio": "first", "ultimo_prezzo": "last", "pl_abs": "sum",
               "pl_pct": "first", "data": "max", "controvalore": "sum", "valuta": "first"}
        df = df.groupby("isin", as_index=False, sort=False).agg(agg)
        warns.append("Alcuni ISIN comparivano su più righe: sommati.")
    asof = df["data"].dropna().max()
    if pd.isna(asof):
        asof = pd.Timestamp.today().normalize()
    if declared is not None and abs(declared - df["controvalore"].sum()) > 1.0:
        warns.append(f"Il controvalore dichiarato in testa ({_it(declared)} €) differisce dalla somma dei titoli ({_it(df['controvalore'].sum())} €): "
                     "la differenza può essere liquidità, che il file non elenca.")
    return Holdings(owner, declared, asof, df, warns)


def read_holdings(path) -> Holdings:
    """Legge il file .xls/.xlsx del broker (serve `xlrd` per .xls, `openpyxl` per .xlsx)."""
    p = Path(path).expanduser()
    if not p.exists():
        raise FileNotFoundError(f"File non trovato: {p}")
    ext = p.suffix.lower()
    if ext == ".xls":
        try:
            import xlrd
        except ImportError as e:                      # pragma: no cover
            raise RuntimeError("Per leggere i file .xls serve la libreria xlrd: pip install xlrd") from e
        sh = xlrd.open_workbook(str(p)).sheet_by_index(0)
        table = [sh.row_values(r) for r in range(sh.nrows)]
    elif ext in (".xlsx", ".xlsm"):
        try:
            import openpyxl
        except ImportError as e:                      # pragma: no cover
            raise RuntimeError("Per leggere i file .xlsx serve la libreria openpyxl: pip install openpyxl") from e
        ws = openpyxl.load_workbook(str(p), read_only=True, data_only=True).worksheets[0]
        table = [["" if c is None else c for c in row] for row in ws.iter_rows(values_only=True)]
    else:
        raise ValueError(f"Formato non supportato: {ext} (uso .xls o .xlsx)")
    return holdings_from_rows(table)
