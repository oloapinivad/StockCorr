"""Lettura della configurazione (config.yaml) e della mappa ISIN -> ticker (isin_map.yaml)."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import yaml

import os

ROOT = Path(__file__).resolve().parent.parent      # codice dell'app
# Dati dell'utente (configurazione, portafoglio, cache, cronologia): di default la cartella del progetto;
# con la variabile STOCKCORR_HOME si possono tenere altrove (utile in Docker o per aggiornare l'app senza toccarli).
DATA = Path(os.environ.get("STOCKCORR_HOME", ROOT)).expanduser()
CONFIG_PATH = DATA / "config.yaml"
EXAMPLE_PATH = ROOT / "config.example.yaml"         # usato se l'utente non ha ancora un proprio config.yaml
PORTFOLIO_PATH = DATA / "portfolio.yaml"            # portafoglio modificato dall'app: ha la precedenza su config.yaml
ISIN_MAP_PATH = DATA / "isin_map.yaml"
CACHE_DIR = DATA / "cache"


@dataclass
class Instrument:
    key: str
    name: str
    isin: str | None = None
    ticker: str | None = None
    source: str = "yahoo"          # "yahoo" oppure "pp"
    pp_isin: str | None = None
    weight: float = 0.0            # in percento, solo per il portafoglio
    asset_class: str = "altro"     # azioni | obbligazioni | altro (raggruppa la matrice)


@dataclass
class Config:
    pp_file: Path | None
    alpha: float
    min_history_weeks: int
    window_2y_weeks: int
    window_6m_days: int
    rolling_weeks: int
    add_weights: list[float]
    cache_max_age_hours: float
    references: list[Instrument]
    equity_reference: str
    rates_reference: str
    portfolio: list[Instrument]
    known_isins: dict[str, str] = field(default_factory=dict)
    redundancy_threshold: float = 0.75
    require_spearman: bool = False
    cash: Instrument | None = None   # liquidità di riferimento (indice di Sharpe): non è un riferimento di correlazione
    portfolio_source: str = "manuale"          # "pp" = posizioni e pesi letti da Portfolio Performance, "manuale" = config.yaml / portfolio.yaml
    portfolio_warnings: list[str] = field(default_factory=list)
    monitor: dict = field(default_factory=dict)  # sezione `monitor:` di config.yaml (monitor dai massimi): vedi corrtool/monitor.py


def config_source(path: Path | None = None) -> Path:
    """File di configurazione effettivo: quello dell'utente se esiste, altrimenti l'esempio."""
    p = Path(path) if path else CONFIG_PATH
    return p if p.exists() else EXAMPLE_PATH


def is_example(path: Path | None = None) -> bool:
    """True se non c'è un portafoglio dell'utente (né config.yaml né portfolio.yaml): si sta usando l'esempio."""
    return config_source(path) == EXAMPLE_PATH and not PORTFOLIO_PATH.exists()


def _pp_stamp() -> tuple:
    """Data di modifica del file di Portfolio Performance: se cambia, il portafoglio letto da lì va ricalcolato."""
    try:
        for f in (PORTFOLIO_PATH, CONFIG_PATH, EXAMPLE_PATH):
            if f.exists():
                raw = yaml.safe_load(f.read_text(encoding="utf-8")) or {}
                if raw.get("portfolio_performance_file"):
                    q = Path(raw["portfolio_performance_file"]).expanduser()
                    return ("pp", q.stat().st_mtime_ns if q.exists() else 0)
    except Exception:
        pass
    return ("pp", 0)


def config_signature() -> tuple:
    """Impronta dei file di configurazione: cambia quando l'utente li modifica (serve a invalidare le cache)."""
    return _pp_stamp() + tuple((f.name, f.stat().st_mtime_ns) if f.exists() else (f.name, 0)
                 for f in (CONFIG_PATH, PORTFOLIO_PATH, ISIN_MAP_PATH, EXAMPLE_PATH))


def load_config(path: Path | None = None) -> Config:
    src = config_source(path)
    raw = yaml.safe_load(src.read_text(encoding="utf-8")) or {}
    if path is None and PORTFOLIO_PATH.exists():     # il portafoglio salvato dall'app sostituisce quello del config
        pf = yaml.safe_load(PORTFOLIO_PATH.read_text(encoding="utf-8")) or {}
        raw["portfolio"] = pf.get("portfolio", [])
        if "portfolio_performance_file" in pf:
            raw["portfolio_performance_file"] = pf["portfolio_performance_file"]
        if "portfolio_source" in pf:
            raw["portfolio_source"] = pf["portfolio_source"]
    a = raw.get("analysis", {})
    pp = raw.get("portfolio_performance_file")
    # fonte del portafoglio: di default Portfolio Performance (se il file c'è e si legge), altrimenti quello scritto a mano
    wanted = str(raw.get("portfolio_source") or "pp").lower()
    source, pp_warns = "manuale", []
    if path is None and wanted == "pp" and pp:
        from .ppportfolio import positions_from_pp
        rows, pp_warns = positions_from_pp(pp)
        if rows:
            raw["portfolio"], source = rows, "pp"
        elif pp_warns:
            pp_warns = ["Uso il portafoglio manuale. " + w for w in pp_warns]
    refs = [Instrument(key=r["key"], name=r["name"], isin=r.get("isin"), ticker=r.get("ticker"),
                       asset_class=r.get("asset_class", "altro"))
            for r in raw["references"]]
    port = []
    for i, p in enumerate(raw.get("portfolio", [])):
        port.append(Instrument(
            key=f"P{i:02d}", name=p["name"], isin=p.get("isin"), ticker=p.get("ticker"),
            source=p.get("source", "yahoo"), pp_isin=p.get("pp_isin"), weight=float(p["weight"]),
            asset_class=p.get("asset_class", "altro"),
        ))
    c = raw.get("cash", {"name": "XEON", "ticker": "XEON.MI"})
    cash = Instrument(key="CASH", name=c.get("name", "Liquidità"), isin=c.get("isin"), ticker=c.get("ticker"),
                      asset_class="altro") if c and c.get("ticker") else None
    known = {k.upper(): v for k, v in (raw.get("known_isins") or {}).items()}
    known.update(load_isin_map())
    return Config(
        pp_file=Path(pp).expanduser() if pp else None,
        alpha=float(a.get("alpha", 0.01)),
        min_history_weeks=int(a.get("min_history_weeks", 52)),
        window_2y_weeks=int(a.get("window_2y_weeks", 104)),
        window_6m_days=int(a.get("window_6m_days", 126)),
        rolling_weeks=int(a.get("rolling_weeks", 26)),
        add_weights=[float(x) for x in a.get("add_weights", [0.05])],
        cache_max_age_hours=float(a.get("cache_max_age_hours", 20)),
        references=refs,
        equity_reference=raw.get("equity_reference", refs[0].key),
        rates_reference=raw.get("rates_reference", refs[1].key if len(refs) > 1 else refs[0].key),
        portfolio=port,
        known_isins=known,
        redundancy_threshold=float(a.get("redundancy_threshold", 0.75)),
        require_spearman=bool(a.get("require_spearman", False)),
        cash=cash,
        portfolio_source=source,
        portfolio_warnings=pp_warns,
        monitor=raw.get("monitor") or {},
    )


def load_isin_map() -> dict[str, str]:
    if ISIN_MAP_PATH.exists():
        data = yaml.safe_load(ISIN_MAP_PATH.read_text(encoding="utf-8")) or {}
        return {k.upper(): v for k, v in data.items()}
    return {}


def save_isin_choice(isin: str, ticker: str) -> None:
    data = load_isin_map()
    data[isin.upper()] = ticker
    ISIN_MAP_PATH.write_text(yaml.safe_dump(dict(sorted(data.items())), allow_unicode=True), encoding="utf-8")


def save_portfolio(positions: list[dict], pp_file: str | None = None, path: Path | None = None, source: str | None = None) -> None:
    """Salva il portafoglio in portfolio.yaml (config.yaml non viene toccato: restano i suoi commenti)."""
    out: dict = {"portfolio": positions}
    if pp_file:
        out["portfolio_performance_file"] = pp_file
    if source:
        out["portfolio_source"] = source
    target = Path(path) if path else PORTFOLIO_PATH
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("# Portafoglio salvato dall'app StockCorr (ha la precedenza su config.yaml)\n"
                      + yaml.safe_dump(out, allow_unicode=True, sort_keys=False), encoding="utf-8")


def set_portfolio_source(source: str, path: Path | None = None) -> None:
    """Sceglie la fonte del portafoglio ("pp" o "manuale") in portfolio.yaml, senza toccare le posizioni già salvate."""
    target = Path(path) if path else PORTFOLIO_PATH
    cur = (yaml.safe_load(target.read_text(encoding="utf-8")) or {}) if target.exists() else {}
    cur["portfolio_source"] = source
    cur.setdefault("portfolio", [])
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("# Portafoglio salvato dall'app StockCorr (ha la precedenza su config.yaml)\n"
                      + yaml.safe_dump(cur, allow_unicode=True, sort_keys=False), encoding="utf-8")


def portfolio_rows(cfg: Config) -> list[dict]:
    """Le posizioni come righe semplici (per l'editor dell'app)."""
    return [{"name": p.name, "isin": p.isin or "", "ticker": p.ticker or "", "weight": p.weight,
             "asset_class": p.asset_class, "source": p.source, "pp_isin": p.pp_isin or ""} for p in cfg.portfolio]


CLASSES = ("azioni", "obbligazioni", "altro")
_ISIN = __import__("re").compile(r"^[A-Z]{2}[A-Z0-9]{9}[0-9]$")


def _clean(v):
    if v is None or (isinstance(v, float) and v != v):
        return None
    v = str(v).strip() if not isinstance(v, (int, float)) else v
    return v if v != "" else None


def validate_portfolio(rows: list[dict]) -> tuple[list[dict], list[str], list[str]]:
    """Controlla le righe dell'editor. Restituisce (righe pulite, errori che impediscono il salvataggio, avvisi)."""
    out, errors, warns, seen = [], [], [], set()
    for i, r in enumerate(rows, 1):
        r = {k: _clean(v) for k, v in r.items()}
        if not any(r.get(k) for k in ("name", "isin", "ticker")):
            continue                                            # riga vuota
        name = r.get("name")
        if not name:
            errors.append(f"Riga {i}: manca il nome.")
            continue
        if name in seen:
            errors.append(f"«{name}»: nome ripetuto, deve essere unico.")
        seen.add(name)
        w = r.get("weight")
        if not isinstance(w, (int, float)) or not w > 0:
            errors.append(f"«{name}»: il peso deve essere maggiore di zero.")
            continue
        ac = r.get("asset_class") or "altro"
        if ac not in CLASSES:
            errors.append(f"«{name}»: classe «{ac}» non valida (azioni, obbligazioni o altro).")
        isin = (r.get("isin") or "").upper() or None
        if isin and not _ISIN.match(isin):
            errors.append(f"«{name}»: ISIN «{isin}» non valido (12 caratteri, es. IE00BDR55927).")
        src = r.get("source") or "yahoo"
        if src not in ("yahoo", "pp"):
            errors.append(f"«{name}»: fonte prezzi «{src}» non valida (yahoo o pp).")
        if src == "yahoo" and not r.get("ticker"):
            errors.append(f"«{name}»: manca il ticker Yahoo (usa «Trova i ticker dagli ISIN» o scrivilo a mano).")
        if src == "pp" and not (isin or r.get("pp_isin")):
            errors.append(f"«{name}»: con fonte pp serve l'ISIN.")
        row = {"name": name, "weight": float(w), "asset_class": ac, "source": src}
        for k in ("isin", "ticker", "pp_isin"):
            v = isin if k == "isin" else r.get(k)
            if v:
                row[k] = v
        out.append(row)
    if len(out) < 2 and not errors:
        errors.append("Servono almeno due posizioni.")
    total = sum(r["weight"] for r in out)
    if out and abs(total - 100) > 0.5:
        warns.append(f"I pesi sommano a {total:.2f}%, non a 100%: l'app li normalizza, ma controlla di non aver dimenticato nulla.")
    return out, errors, warns
