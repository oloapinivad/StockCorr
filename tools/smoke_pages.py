"""Prova a mano che ogni pagina dell'app si carichi senza eccezioni (usa i tuoi dati e la cache: serve rete solo la prima volta).

    python tools/smoke_pages.py                # tutte le pagine
    python tools/smoke_pages.py recap interventi
    python tools/smoke_pages.py recap:pos      # pagina di una posizione (la prima del portafoglio)
    python tools/smoke_pages.py "valuta:q=IE00BJ5JNZ06"

Non è un test automatico (dipende da config.yaml, Portfolio Performance e Yahoo): per quelli c'è `pytest`.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

from streamlit.testing.v1 import AppTest

ROOT = Path(__file__).resolve().parent.parent
PAGES = ["valuta", "recap", "interventi", "guida", "mio-portafoglio", "recap:pos", "valuta:anticorr"]

WRAPPER = f'''
import os, sys, streamlit as st
sys.path.insert(0, {str(ROOT)!r})
PAGE = os.environ["SC_PAGE"]
class _Nav:
    def __init__(self, pages, **k): self.pages = pages
    def run(self):
        for p in self.pages:
            if p.url_path == PAGE or (PAGE == "valuta" and getattr(p, "_default", False)):
                p._page()
st.navigation = lambda pages, **k: _Nav(pages)
exec(compile(open({str(ROOT / "app.py")!r}, encoding="utf-8").read(), {str(ROOT / "app.py")!r}, "exec"))
'''


def run(page: str) -> list[str]:
    name, _, extra = page.partition(":")
    os.environ["SC_PAGE"] = name
    at = AppTest.from_string(WRAPPER, default_timeout=240)
    at.run()
    if extra == "pos":
        names = [b.label.split(" · ")[0] for b in at.button if " · " in b.label and b.label.endswith("%")]
        if names:
            at.session_state["pos"] = names[0]
            at.run()
    elif extra == "anticorr":
        at.session_state["eval_mode"] = "Trova per anticorrelazione"
        at.run()
        go = [b for b in at.button if b.key == "ac_go"]
        if go:   # prova anche il calcolo (rete/cache: pochi fondi)
            at.slider(key="ac_n").set_value(20)
            at.run()
            next(b for b in at.button if b.key == "ac_go").click()
            at.run()
    elif extra.startswith("q="):
        next(t for t in at.text_input if t.key == "q_raw").set_value(extra[2:])
        at.run()
    return [e.value[:200] for e in at.exception] + ["st.error: " + e.value[:200] for e in at.error]


if __name__ == "__main__":
    bad = 0
    for pg in sys.argv[1:] or PAGES:
        errs = run(pg)
        bad += bool(errs)
        print(("OK   " if not errs else "ERRORE ") + pg, *errs)
    sys.exit(1 if bad else 0)
