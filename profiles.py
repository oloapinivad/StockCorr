"""Profili utente: cambio di utente dentro l'app (selettore in cima alla pagina).

I dati di un utente stanno in una cartella (`DATA` in corrtool/config.py, da `STOCKCORR_HOME`): ogni utente è una cartella `profili/<nome>/` con un config.yaml. `DATA` e i percorsi derivati sono fissati quando i moduli `corrtool` e `ui` vengono importati,
quindi per cambiare utente si imposta `STOCKCORR_HOME`, si tolgono quei moduli da `sys.modules` (alla prossima import si ricaricano con i percorsi
nuovi), si svuotano le cache di Streamlit e lo stato della sessione. Questo file sta fuori da `corrtool`/`ui` apposta: non viene mai ricaricato.

Limite: i moduli sono condivisi dal processo. Due schede del browser aperte su utenti diversi ricaricano ognuna il proprio utente a ogni azione,
ma non vanno usate nello stesso istante. Per due utenti davvero in parallelo si avviano due processi (`./start.sh <nome>`).
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
MAIN = "principale"                               # solo senza cartelle in profili/ (installazione nuova o dati altrove): i dati stanno nella cartella del progetto
_START = os.environ.get("STOCKCORR_HOME")         # cartella con cui è partito il processo (`./start.sh <nome>`, Docker, demo)
_current: str | None = None


def _custom(root: Path = ROOT) -> bool:
    """True se STOCKCORR_HOME punta fuori da profili/ (Docker, demo): una cartella sola, niente selettore."""
    return bool(_START) and Path(_START).expanduser().parent != root / "profili"


def list_profiles(root: Path = ROOT) -> list[str]:
    """Ogni cartella `profili/<nome>` con un config.yaml: un utente = una cartella con i suoi dati. Se non ce ne sono, solo «principale»."""
    d = root / "profili"
    names = sorted(p.name for p in d.iterdir() if (p / "config.yaml").exists()) if d.is_dir() else []
    return names or [MAIN]


def home_of(name: str, root: Path = ROOT) -> Path:
    return root if name == MAIN else root / "profili" / name


def multi(root: Path = ROOT) -> bool:
    return not _custom(root) and list_profiles(root) != [MAIN]


def _last_file(root: Path = ROOT) -> Path:
    return root / "profili" / ".ultimo"


def remember(name: str, root: Path = ROOT) -> None:
    try:
        _last_file(root).write_text(name, encoding="utf-8")
    except OSError:
        pass


def default_profile(root: Path = ROOT) -> str:
    """Utente di partenza: quello di `./start.sh <nome>`, altrimenti l'ultimo usato, altrimenti il primo."""
    names = list_profiles(root)
    if _START and not _custom(root) and Path(_START).expanduser().name in names:
        return Path(_START).expanduser().name
    try:
        last = _last_file(root).read_text(encoding="utf-8").strip()
        if last in names:
            return last
    except OSError:
        pass
    return names[0]


def current() -> str | None:
    return _current


def activate(name: str, root: Path = ROOT) -> bool:
    """Rende attivo il profilo `name`: True se ha dovuto cambiare utente (moduli da ricaricare)."""
    global _current
    if name == _current:
        return False
    if not _custom(root):
        os.environ["STOCKCORR_HOME"] = str(home_of(name, root))
    for m in [m for m in sys.modules if m == "corrtool" or m.startswith("corrtool.") or m == "ui" or m.startswith("ui.")]:
        del sys.modules[m]
    first = _current is None
    _current = name
    return not first


def sync(state) -> str:
    """Da chiamare in cima ad app.py, prima di importare corrtool/ui. `state` = st.session_state. Restituisce il profilo attivo."""
    names = list_profiles()
    want = state.get("profile")
    if _custom() or want not in names:
        want = default_profile() if not _custom() else (Path(_START).expanduser().name if _START else MAIN)
        state["profile"] = want
    if activate(want):
        remember(want)
        import streamlit as st
        st.cache_data.clear()
        for k in [k for k in state.keys() if k != "profile"]:       # scelte, schede e posizioni dell'utente precedente non valgono per questo
            del state[k]
    return want
