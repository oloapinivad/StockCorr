"""«Trova candidati»: ETF quotati su Borsa Italiana (ETFplus) che rispettano i criteri del progetto, per categoria.

Fonti (nessuna API a pagamento; tutto con cache su disco in `cache/screener/`):
- Borsa Italiana: lista COMPLETA degli ETF (pagina di ricerca, paginata; si tengono solo le quotazioni ETFplus, MIC «ETFP») e, solo per i
  finalisti, la scheda (ticker, commissioni). Il filtro SFDR di Borsa Italiana NON si usa: è parziale (molti art. 8 non sono marcati). Il ticker Yahoo è «<codice>.MI».
- justETF (`etfinfo`): SFDR art. 8/9, patrimonio in mln €, TER, SRRI: è la fonte del criterio ESG.
- Yahoo: storia dei prezzi (almeno `external.MIN_WEEKS` settimane), controllata solo sui finalisti.
Criteri (tutti obbligatori): ETFplus, quotazione EUR o USD (USD convertito in EUR con EURUSD=X), SFDR art. 8/9, patrimonio >= soglia (default 100 mln €), storia sufficiente.
Le categorie sono regole sul nome/benchmark (`CATEGORIES`); se ne aggiungono altre in `categorie.yaml` ({nome, klass, regex}),
che hanno la precedenza. Niente rendimento atteso né classifica per performance: dentro la categoria si ordina per patrimonio.
"""
from __future__ import annotations

import json
import re
import time
from concurrent.futures import ThreadPoolExecutor
from html import unescape

import requests
import yaml

from . import etfinfo
from .config import DATA
from .prices import to_eur, yahoo_info, yahoo_prices

BASE = "https://www.borsaitaliana.it/borsa/etf"
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36"
SFDR_VALUES = ("ESG ETF ART. 8", "ESG ETF ART. 9")
DIR = DATA / "cache" / "screener"
USER_FILE = DATA / "categorie.yaml"
MIN_MLN = 100.0
LIST_TTL_DAYS, SCHEDA_TTL_DAYS = 3, 14

# (categoria, classe o None, regex su «nome benchmark area»): vince la prima regola che combacia (le più specifiche per prime)
CATEGORIES: list[tuple[str, str | None, str]] = [
    ("Salute", "azioni", r"health|salute|pharma|biotech|medical"),
    ("Bassa volatilità", "azioni", r"min(imum)?[ -]?vol|low[ -]?vol|volatility|volatilit"),
    ("Value", "azioni", r"\bvalue\b"),
    ("Dividendi", "azioni", r"dividend|high div|yield focus"),
    ("Qualità / momentum", "azioni", r"quality|momentum|multi[ -]?factor"),
    ("Small cap", "azioni", r"small[ -]?cap"),
    ("Tecnologia", "azioni", r"\btech|information technology|digital|semiconductor|cyber"),
    ("Ambiente ed energia pulita", "azioni", r"clean energy|renewable|new energy|water|environment|climate action|low carbon|blue economy|hydrogen|bioenergy"),
    ("Robotica e AI", "azioni", r"robot|\bai\b|artificial|intelligence"),
    ("Consumi", "azioni", r"consumer|staples|discretionary"),
    ("Finanza", "azioni", r"financial|\bbank|insurance"),
    ("Utilities e infrastrutture", "azioni", r"utilit|infra"),
    ("Immobiliare", "azioni", r"real estate|reit|epra|property"),
    ("Energia", "azioni", r"\benergy\b|\boil\b|\bgas\b"),
    ("Industria e materiali", "azioni", r"industrial|materials|mining"),
    ("Comunicazioni e media", "azioni", r"communication|media|metaverse|e-games"),
    ("Emergenti", "azioni", r"emerging|\bEM\b"),
    ("USA", "azioni", r"s&p 500|\busa?\b|united states|nasdaq|russell"),
    ("Europa", "azioni", r"europe|euro ?stoxx|\bemu\b|eurozone"),
    ("Pacifico e Giappone", "azioni", r"japan|pacific|asia|topix"),
    ("Azioni mondiali", "azioni", r"world|acwi|global|all country"),
    ("High yield", "obbligazioni", r"high[ -]?yield"),
    ("Inflazione", "obbligazioni", r"inflation"),
    ("Governativi USA", "obbligazioni", r"treasury|us gov|usd gov|united states"),
    ("Obbligazioni globali / aggregate", "obbligazioni", r"aggregate|global bond|universal|multiverse"),
    ("Governativi euro", "obbligazioni", r"gov|sovereign|treasur|btp|bund"),
    ("Corporate", "obbligazioni", r"corporate|corp\b|credit|investment grade"),
]


def _get(url: str, params: dict | None = None) -> str:
    r = requests.get(url, params=params, headers={"User-Agent": UA}, timeout=25)
    r.raise_for_status()
    return r.text


def _text(html: str) -> str:
    t = re.sub(r"<script.*?</script>|<style.*?</style>", "", html, flags=re.S)
    t = unescape(re.sub(r"<[^>]+>", " | ", t)).replace("\xa0", " ")
    return re.sub(r"(\s*\|\s*)+", " | ", t)


def parse_list(html: str) -> list[str]:
    """ISIN delle schede presenti in una pagina di risultati (ordine di apparizione, senza doppioni)."""
    out: list[str] = []
    for i in re.findall(r"scheda/([A-Z0-9]{12})", html):
        if i not in out:
            out.append(i)
    return out


def _field(t: str, label: str) -> str | None:
    m = re.search(rf"\| {re.escape(label)} \| ([^|]*)", t)
    return m.group(1).strip() if m else None


def parse_scheda(html: str) -> dict:
    """Dati della scheda Borsa Italiana di un ETF ({} se non è una scheda ETF)."""
    t = _text(html)
    code, isin = _field(t, "Codice Alfanumerico"), _field(t, "Codice Isin")
    if not code or not isin:
        return {}
    title = re.search(r"<title>\s*(.*?)\s+quotazioni", html, flags=re.S | re.I)
    ter = _field(t, "Commissioni totali annue")
    return {"isin": isin, "code": code, "ticker": f"{code}.MI", "name": unescape(title.group(1) if title else isin).strip(),
            "mic": _field(t, "MIC"), "currency": _field(t, "Valuta di Denominazione"),
            "ter": float(ter.replace("%", "").replace(",", ".")) if ter and re.match(r"[\d,]+%?$", ter) else None,
            "benchmark": _field(t, "Benchmark") or "", "style": _field(t, "Stile Benchmark") or "", "area": _field(t, "Area Benchmark") or "",
            "emittente": _field(t, "Emittente") or "", "sfdr": _field(t, "SFDR") or "", "dividendi": _field(t, "Dividendi") or ""}


def _cached(path, ttl_days: float):
    if path.exists():
        try:
            d = json.loads(path.read_text())
            if time.time() - d.get("_t", 0) < ttl_days * 86400:
                return d
        except Exception:
            pass
    return None


def parse_rows(html: str) -> list[tuple[str, str, str]]:
    """(ISIN, MIC, nome) di ogni strumento nella pagina dei risultati; MIC = «ETFP» per ETFplus, altrimenti altra borsa Euronext."""
    out = []
    for isin, mic, title in re.findall(r'href="/borsa/etf/scheda/([A-Z0-9]{12})-([A-Z]+)\.html[^"]*" title="([^"]*)"', html):
        name = unescape(title).replace("\xa0", " ")
        out.append((isin, mic, re.sub(r"^Accedi alla scheda strumento\s*", "", name).strip()))
    return out


def list_all(max_pages: int = 300, refresh: bool = False) -> list[dict]:
    """Tutti gli ETF quotati su ETFplus (ISIN, nome). ~2000 righe in ~180 pagine: cache di `LIST_TTL_DAYS` giorni."""
    p = DIR / "lista_etfplus.json"
    c = None if refresh else _cached(p, LIST_TTL_DAYS)
    if c:
        return c["rows"]
    rows: dict[str, dict] = {}
    seen_any: set[str] = set()
    for page in range(1, max_pages + 1):
        html = _get(f"{BASE}/search.html", {"comparto": "ETF", "idBenchmarkStyle": "", "idBenchmark": "", "indexBenchmark": "",
                                              "sectorization": "", "lang": "it", "page": page})
        found = parse_rows(html)
        if not found or all((i, m) in seen_any for i, m, _ in found):
            break
        for i, m, n in found:
            seen_any.add((i, m))
            if m == "ETFP":
                rows.setdefault(i, {"isin": i, "name": n})
    DIR.mkdir(parents=True, exist_ok=True)
    out = list(rows.values())
    p.write_text(json.dumps({"_t": time.time(), "rows": out}))
    return out


def list_isins(sfdr: str, max_pages: int = 40, refresh: bool = False) -> list[str]:
    """ISIN degli ETF ETFplus con quel livello SFDR (tutte le pagine)."""
    p = DIR / f"lista_{re.sub(r'[^0-9A-Za-z]', '', sfdr)}.json"
    c = None if refresh else _cached(p, LIST_TTL_DAYS)
    if c:
        return c["isins"]
    seen: list[str] = []
    for page in range(1, max_pages + 1):
        html = _get(f"{BASE}/search.html", {"comparto": "ETF", "idBenchmarkStyle": "", "idBenchmark": "", "indexBenchmark": "",
                                              "sectorization": sfdr, "lang": "it", "page": page})
        new = [i for i in parse_list(html) if i not in seen]
        if not new:
            break
        seen += new
    DIR.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"_t": time.time(), "isins": seen}))
    return seen


def scheda(isin: str, refresh: bool = False) -> dict:
    p = DIR / f"scheda_{isin}.json"
    c = None if refresh else _cached(p, SCHEDA_TTL_DAYS)
    if c is not None:
        return c.get("d", {})
    try:
        d = parse_scheda(_get(f"{BASE}/scheda/{isin}.html", {"lang": "it"}))
    except Exception:
        return {}
    DIR.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"_t": time.time(), "d": d}))
    return d


def user_rules(path=USER_FILE) -> list[tuple[str, str | None, str]]:
    if not path.exists():
        return []
    try:
        rows = yaml.safe_load(path.read_text()) or []
    except Exception:
        return []
    return [(r["nome"], r.get("klass"), r["regex"]) for r in rows if isinstance(r, dict) and r.get("nome") and r.get("regex")]


BOND_RE = re.compile(r"bond|obblig|treasur|govt|gov\b|government|corporate|corp\b|credit|aggregate|high yield|inflation|\bgilt|\bbtp\b|\bt-bill|money market|overnight", re.I)


def klass_of(d: dict) -> str:
    """Classe: dallo «Stile Benchmark» di Borsa Italiana quando c'è, altrimenti dal nome (molte schede non lo riportano)."""
    s = (d.get("style") or "").lower()
    if "obblig" in s:
        return "obbligazioni"
    if "azion" in s:
        return "azioni"
    return "obbligazioni" if BOND_RE.search(f"{d.get('name', '')} {d.get('benchmark', '')} {d.get('area', '')}") else "azioni"


def categorize(d: dict, rules=None) -> str | None:
    """Categoria di un ETF dalla scheda Borsa Italiana (None se nessuna regola combacia)."""
    k, hay = klass_of(d), f"{d.get('name', '')} {d.get('benchmark', '')} {d.get('area', '')}"
    for name, kl, rx in (rules if rules is not None else user_rules() + CATEGORIES):
        if (kl is None or kl == k) and re.search(rx, hay, flags=re.I):
            return name
    return None


def universe(refresh: bool = False) -> list[dict]:
    """Tutti gli ETF ETFplus con categoria e classe (dedotte dal nome)."""
    rules = user_rules() + CATEGORIES
    out = []
    for r in list_all(refresh=refresh):
        d = {"isin": r["isin"], "name": r["name"], "style": "", "area": "", "benchmark": ""}
        cat = categorize(d, rules)
        if cat:
            out.append({**d, "klass": klass_of(d), "categoria": cat})
    return out


def shortlist(per_cat: int = 3, min_mln: float = MIN_MLN, exclude=(), weeks: int = 104, refresh: bool = False, only=None) -> dict[str, list[dict]]:
    """{categoria: [ETF]} (al massimo `per_cat`, i più grandi) già verificati: SFDR art. 8/9 e patrimonio >= `min_mln` (justETF), scheda ETFplus
    con ticker, quotazione Yahoo in EUR o USD (USD convertito in EUR), storia >= `weeks` settimane. `exclude` = ISIN già in portafoglio;
    `only` = categorie da considerare."""
    uni = [d for d in universe(refresh) if d["isin"] not in set(exclude) and (not only or d["categoria"] in only)]
    with ThreadPoolExecutor(8) as ex:
        infos = list(ex.map(lambda d: etfinfo.get(d["isin"]), uni))
    rows = []
    for d, i in zip(uni, infos):
        size = i.get("patrimonio_mln")
        if i.get("sfdr") is True and size is not None and size >= min_mln:
            rows.append({**d, "size": size, "srri": i.get("srri"), "ter": i.get("ter")})
    out: dict[str, list[dict]] = {}
    for r in sorted(rows, key=lambda r: -r["size"]):
        key = re.sub(r"\b(acc|dist|dis|eur|usd|hedged|h|heur|c|d|ir)\b|[\[\]()\-,]|ucits etf", " ", r["name"].lower())
        key = " ".join(key.split())
        if len(out.get(r["categoria"], [])) >= per_cat or any(x.get("_k") == key for x in out.get(r["categoria"], [])):
            continue                                    # al massimo per_cat per categoria; le classi Acc/Dist dello stesso ETF contano una volta
        sch = scheda(r["isin"], refresh)
        if not sch or sch.get("mic") != "ETFP" or not sch.get("ticker"):
            continue
        try:
            cur = (yahoo_info(sch["ticker"]).get("currency") or "").upper()
            if cur not in ("EUR", "USD"):
                continue
            px = to_eur(yahoo_prices(sch["ticker"]), cur)       # USD: convertito in EUR con EURUSD=X
        except Exception:
            continue
        if len(px.resample("W-FRI").last().dropna()) < weeks + 1:
            continue
        out.setdefault(r["categoria"], []).append({**r, "ticker": sch["ticker"], "emittente": sch.get("emittente", ""), "currency": cur,
                                                    "ter": r["ter"] if r["ter"] is not None else sch.get("ter"), "_k": key})
    order = [n for n, _, _ in user_rules() + CATEGORIES]
    return dict(sorted(out.items(), key=lambda kv: order.index(kv[0]) if kv[0] in order else 99))
