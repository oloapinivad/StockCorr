"""«Trova candidati»: shortlist per categoria di ETF quotati su Borsa Italiana (ETFplus), SFDR art. 8/9, patrimonio medio-grande."""
from __future__ import annotations

import re

import streamlit as st
import yaml

from corrtool import external as X
from corrtool import screener as SC
from ui import components as C


@st.cache_data(ttl=12 * 3600, show_spinner=False)
def _shortlist(per_cat: int, min_mln: float, exclude: tuple, only: tuple, rules_stamp: float) -> dict:
    return SC.shortlist(per_cat, min_mln, exclude, only=only or None)


def _use(d: dict) -> None:
    X.add_candidate({"isin": d["isin"], "ticker": d["ticker"], "name": d["name"], "klass": d["klass"], "tema": d["categoria"], "currency": d.get("currency", "EUR")})
    st.session_state[f"fnd_ok_{d['isin']}"] = True


def _evaluate(isin: str) -> None:
    st.session_state.q_raw = isin


def _add_rule() -> None:
    name, rx, kl = st.session_state.get("fnd_rn", "").strip(), st.session_state.get("fnd_rx", "").strip(), st.session_state.get("fnd_rk", "azioni")
    try:
        re.compile(rx)
    except re.error:
        st.session_state.fnd_msg = "Espressione non valida."
        return
    if not name or not rx:
        st.session_state.fnd_msg = "Servono un nome e una parola (o più, separate da |)."
        return
    cur = [r for r in (yaml.safe_load(SC.USER_FILE.read_text()) if SC.USER_FILE.exists() else None) or [] if isinstance(r, dict)]
    cur = [r for r in cur if r.get("nome") != name] + [{"nome": name, "klass": kl, "regex": rx}]
    SC.USER_FILE.parent.mkdir(parents=True, exist_ok=True)
    SC.USER_FILE.write_text("# Categorie aggiunte da te per «Trova candidati»: nome, klass (azioni|obbligazioni), regex su nome/benchmark\n"
                            + yaml.safe_dump(cur, allow_unicode=True, sort_keys=False), encoding="utf-8")
    st.session_state.fnd_msg = f"Categoria «{name}» salvata."


def finder_box(held_isins: list[str]) -> None:
    with C.box():
        C.section("Trova candidati per categoria",
                  sub="Per ogni categoria, i 2-3 ETF più grandi che rispettano i criteri: ETFplus (Borsa Italiana), EUR, SFDR art. 8/9, patrimonio "
                      "sopra soglia, almeno due anni di storia. Poi li valuti contro il tuo portafoglio e, se promettono, li mandi in Interventi.")
        order = [n for n, _, _ in SC.user_rules() + SC.CATEGORIES]
        c1, c2, c3 = st.columns([3, 1, 1])
        only = c1.multiselect("Categorie (vuoto = tutte)", order, key="fnd_cats")
        per = c2.number_input("Per categoria", 1, 5, 3, key="fnd_per")
        mln = c3.number_input("Patrimonio minimo (mln €)", 0, 5000, int(SC.MIN_MLN), 50, key="fnd_mln")
        go = st.button("Cerca candidati", type="primary", key="fnd_go")
        if go:
            st.session_state.fnd_params = (int(per), float(mln), tuple(sorted(held_isins)), tuple(only))
        prm = st.session_state.get("fnd_params")
        if prm:
            stamp = SC.USER_FILE.stat().st_mtime if SC.USER_FILE.exists() else 0.0
            with st.spinner("Leggo Borsa Italiana e justETF (la prima volta ci vuole qualche minuto, poi è in cache)..."):
                try:
                    res = _shortlist(*prm, stamp)
                except Exception as e:
                    st.error(f"Ricerca non riuscita ({type(e).__name__}): controlla la connessione e riprova.")
                    res = {}
            if not res:
                st.info("Nessun candidato con questi criteri.")
            have = {c["isin"].upper() for c in X.user_candidates()}
            for cat, items in res.items():
                st.markdown(f"**{cat}**")
                for d in items:
                    a, b, c_, e = st.columns([4.2, 2.2, 1.1, 1.6], vertical_alignment="center")
                    a.markdown(f"{d['name']}<br><span style='font-size:12px;color:#5b6472'>{d['isin']} · {d['ticker']} · {d['emittente'].title()}{' · quota in USD, convertito in EUR' if d.get('currency') == 'USD' else ''}</span>",
                               unsafe_allow_html=True)
                    ter = f"{d['ter']:.2f}".replace(".", ",") + "%" if d.get("ter") is not None else "n.d."
                    size = f"{d['size']:,.0f}".replace(",", " ")
                    b.markdown(f"<span style='font-size:13px'>{size} mln € · TER {ter} · rischio {d.get('srri') or 'n.d.'}/7</span>",
                               unsafe_allow_html=True)
                    c_.button("Valuta", key=f"fnd_ev_{d['isin']}", on_click=_evaluate, args=(d["isin"],))
                    if d["isin"].upper() in have or st.session_state.get(f"fnd_ok_{d['isin']}"):
                        e.caption("✓ in Interventi")
                    else:
                        e.button("In Interventi", key=f"fnd_use_{d['isin']}", on_click=_use, args=(d,))
            wanted = list(only) if prm[3] else order
            none = [c for c in wanted if c not in res]
            if res and none:
                st.caption("Nessun candidato con questi criteri (ETFplus, art. 8/9, patrimonio e storia sufficienti): " + ", ".join(none) + ".")
            st.caption("Ordinati per patrimonio, non per rendimento: nessun consiglio. «Valuta» compila il campo ISIN qui sotto.")
        with st.expander("Aggiungi una categoria (es. «Dividendi», «ESG leader»)"):
            r1, r2, r3 = st.columns([2, 3, 1.4], vertical_alignment="bottom")
            r1.text_input("Nome", key="fnd_rn")
            r2.text_input("Parole nel nome o nel benchmark (separate da |)", key="fnd_rx", placeholder="dividend|high yield focus")
            r3.selectbox("Classe", ["azioni", "obbligazioni"], key="fnd_rk")
            st.button("Salva categoria", on_click=_add_rule, key="fnd_save")
            if st.session_state.get("fnd_msg"):
                st.caption(st.session_state.fnd_msg)
