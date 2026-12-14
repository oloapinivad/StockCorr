"""Colpo d'occhio: sei verdetti su cinque livelli, più una sintesi, per capire in fretta se un titolo ha senso.

Ogni verdetto ha un livello da -2 a +2:
    +2 molto favorevole · +1 favorevole · 0 neutro · -1 da guardare · -2 sfavorevole
Le soglie sono nel campo `rule`, mostrato accanto al verdetto: sono convenzioni per orientarsi, non regole di decisione.
La sintesi è la media dei verdetti disponibili (pesi uguali).
"""
from __future__ import annotations

from dataclasses import dataclass

from . import stats as S

LEVELS = {2: "molto favorevole", 1: "favorevole", 0: "neutro", -1: "da guardare", -2: "sfavorevole"}


@dataclass
class Verdict:
    label: str
    text: str
    level: int | None     # -2..+2, None = dati insufficienti
    detail: str
    rule: str

    @property
    def kind(self) -> str:
        return "nd" if self.level is None else f"l{self.level}".replace("-", "m")   # l2 l1 l0 lm1 lm2


@dataclass
class Summary:
    score: float | None
    level: int | None
    text: str
    n: int
    note: str = ""       # spiegazione di un eventuale limite imposto alla sintesi


def _band(x: float, edges: list[float], levels: list[int]) -> int:
    """Livello del primo intervallo con x <= edge; `levels` ha un elemento in più di `edges`."""
    for e, lv in zip(edges, levels):
        if x <= e:
            return lv
    return levels[-1]


def quick_view(rep, perf: dict[str, S.Perf | None] | None = None, capture_dn: float | None = None,
               over: dict | None = None, overlap_threshold: float = 0.8, role: dict | None = None) -> list[Verdict]:
    """`over` (facoltativo) sostituisce le misure dello storico totale con quelle di un periodo più breve:
    chiavi "corr" (correlazione con il portafoglio), "effect" (S.AddEffect) e "downside" (correlazione nei cali).
    "overlap" = lista (nome, Corr) dalla più alta, da S.overlaps: senza di essa il verdetto di sovrapposizione è n.d.

    `role` (facoltativo) rende il giudizio «per ruolo»: {"kind": "azioni"|"obbligazioni"|"altro", "ref": nome del
    riferimento di classe, "ref_perf": S.Perf, "ref_effect": S.AddEffect}. Per azioni e obbligazioni rischio, rendimento per
    rischio e calo massimo si confrontano con il riferimento della classe (ACWI, Euro Aggregate) invece che con
    l'intero portafoglio: un titolo azionario non è «peggiore» solo perché è più rischioso di un portafoglio prudente."""
    out: list[Verdict] = []
    over = over or {}
    kind = (role or {}).get("kind")
    by_role = kind in ("azioni", "obbligazioni")
    ref_name = (role or {}).get("ref", "")

    # 1. diversificazione: correlazione con il portafoglio (non significativa = zero). Una correlazione alta con
    # l'insieme non è per forza un male (un ETF azionario globale è correlato al portafoglio): pesa meno, al massimo -1.
    rule = ("Correlazione con il portafoglio (non significativa = 0): fino a 0.2 molto diversificante, fino a 0.4 "
            "diversificante, fino a 0.6 parziale, fino a 0.8 correlato (neutro), oltre 0.8 molto correlato. "
            "Una correlazione alta con l'insieme non è per forza un male: conta di più la sovrapposizione con i singoli titoli.")
    c = over["corr"] if "corr" in over else rep.windows.full.get("Portafoglio")
    if c is None:
        out.append(Verdict("Diversificazione", "n.d.", None, "dati insufficienti", rule))
    else:
        r = c.r if c.significant else 0.0
        i = next((k for k, e in enumerate([0.2, 0.4, 0.6, 0.8]) if r <= e), 4)
        lv = [2, 1, 0, 0, -1][i]
        txt = ["Molto diversificante", "Diversificante", "Parziale", "Correlato", "Molto correlato"][i]
        out.append(Verdict("Diversificazione", txt, lv, f"r = {c.r:+.2f} con il portafoglio"
                           + ("" if c.significant else " (non significativa)"), rule))

    # 1b. sovrapposizione con un singolo titolo già in portafoglio (la correlazione più alta con una posizione)
    thr = overlap_threshold
    e1, e2, e3 = 0.5 * thr, 0.75 * thr, 0.875 * thr   # con soglia 0.8: 0.4, 0.6, 0.7 (proporzionali se la soglia cambia)
    rule = (f"Correlazione più alta con un singolo titolo del portafoglio (non significativa = 0): sotto {e1:.2f} nessuna "
            f"sovrapposizione, sotto {e2:.2f} bassa, sotto {e3:.2f} media, sotto {thr:.2f} alta, da {thr:.2f} in su duplica "
            "un titolo che hai già (la sintesi non può superare «Poco sensato»).")
    ov = over.get("overlap")
    if not ov:
        out.append(Verdict("Sovrapposizione", "n.d.", None, "nessun titolo confrontabile", rule))
    else:
        sig = [(n, c) for n, c in ov if c.significant]
        name, c = (sig[0] if sig else (ov[0][0], None))
        r = c.r if c is not None else 0.0
        lv = -2 if r >= thr else _band(r, [e1 - 1e-9, e2 - 1e-9, e3 - 1e-9], [2, 1, 0, -1])
        txt = {2: "Nessuna", 1: "Bassa", 0: "Media", -1: "Alta", -2: "Duplica un titolo"}[lv]
        det = f"r = {r:+.2f} con {name}" if c is not None else f"nessuna correlazione significativa (max con {name})"
        out.append(Verdict("Sovrapposizione", txt, lv, det, rule))

    # 2. effetto sulla volatilità del portafoglio (per ruolo: rispetto allo stesso peso del riferimento di classe)
    e = over["effect"] if "effect" in over else (rep.effects_2y or rep.effects_full or [None])[-1]
    re_ = (role or {}).get("ref_effect") if by_role else None
    if re_ is not None:
        rule = (f"Variazione della volatilità del portafoglio con il 5% del titolo, meno quella con il 5% di {ref_name} "
                "(il riferimento della sua classe): sotto −0.15 punti molto meno rischioso, sotto −0.05 meno rischioso, "
                "entro ±0.05 come il riferimento, fino a +0.15 più rischioso, oltre molto più rischioso.")
    else:
        rule = ("Variazione della volatilità annua con il 5% in portafoglio: sotto −0.15 punti riduce molto, sotto −0.05 "
                "riduce, entro ±0.05 neutro, fino a +0.15 aumenta, oltre aumenta molto.")
    if e is None:
        out.append(Verdict("Rischio del portafoglio", "n.d.", None, "dati insufficienti", rule))
    elif re_ is not None:
        d = (e.delta - re_.delta) * 100
        lv = _band(-d, [-0.15, -0.05, 0.05, 0.15], [-2, -1, 0, 1, 2])
        txt = {2: "Molto meno rischioso", 1: "Meno rischioso", 0: "Come il riferimento", -1: "Più rischioso",
               -2: "Molto più rischioso"}[lv]
        out.append(Verdict("Rischio del portafoglio", txt, lv,
                           f"{e.delta * 100:+.2f} punti contro {re_.delta * 100:+.2f} con {ref_name}", rule))
    else:
        d = e.delta * 100
        lv = _band(-d, [-0.15, -0.05, 0.05, 0.15], [-2, -1, 0, 1, 2])
        txt = {2: "Riduce molto", 1: "Riduce", 0: "Neutro", -1: "Aumenta", -2: "Aumenta molto"}[lv]
        out.append(Verdict("Rischio del portafoglio", txt, lv, f"{d:+.2f} punti di volatilità al {e.weight:.0%}", rule))

    # 3. comportamento nei ribassi dell'azionario: cattura dei ribassi, penalizzata se la correlazione nei cali è alta.
    # Per un titolo azionario la cattura è ~1 per definizione: 1 = come l'azionario (neutro), meno = difende.
    if kind == "azioni":
        rule = ("Cattura dei ribassi dell'azionario (un titolo azionario sta vicino a 1): fino a 0.5 protegge molto, fino a "
                "0.8 difende, fino a 1.05 come l'azionario, fino a 1.2 più fragile, oltre amplifica.")
        edges, lvls = [0.5, 0.8, 1.05, 1.2], [2, 1, 0, -1, -2]
        names = {2: "Protegge molto", 1: "Difende", 0: "Come l'azionario", -1: "Più fragile", -2: "Amplifica"}
    else:
        rule = ("Cattura dei ribassi dell'azionario: fino a 0 protegge, fino a 0.4 tiene bene, fino a 0.7 segue in parte, "
                "fino a 1 si allinea, oltre 1 amplifica. Un livello in meno se la correlazione nei cali supera 0.6.")
        edges, lvls = [0.0, 0.4, 0.7, 1.0], [2, 1, 0, -1, -2]
        names = {2: "Protegge", 1: "Tiene bene", 0: "Segue in parte", -1: "Si allinea", -2: "Amplifica"}
    dc = over["downside"] if "downside" in over else rep.downside
    if capture_dn is None and dc is None:
        out.append(Verdict("Nei ribassi azionari", "n.d.", None, "dati insufficienti", rule))
    else:
        if capture_dn is not None:
            lv = _band(capture_dn, edges, lvls)
        else:
            lv = _band(dc.r if dc.significant else 0.0, [0.2, 0.4, 0.6, 0.8], [2, 1, 0, -1, -2])
        if kind != "azioni" and capture_dn is not None and dc is not None and dc.significant and dc.r > 0.6:
            lv = max(lv - 1, -2)
        det = []
        if capture_dn is not None:
            det.append(f"cattura ribassi {capture_dn:.2f}")
        if dc is not None:
            det.append(f"r nei cali {dc.r:+.2f}")
        out.append(Verdict("Nei ribassi azionari", names[lv], lv, ", ".join(det), rule))

    # 4. rendimento per unità di rischio: rispetto al riferimento della classe (per ruolo) o al portafoglio
    p = (perf or {}).get("titolo")
    q_ = (role or {}).get("ref_perf") if by_role and (role or {}).get("ref_perf") is not None else (perf or {}).get("portafoglio")
    base = ref_name if by_role and (role or {}).get("ref_perf") is not None else "portafoglio"
    rule = (f"Differenza tra il rendimento per unità di rischio del titolo e quello di {base}: oltre +0.3 molto "
            "migliore, oltre +0.1 migliore, entro ±0.1 simile, fino a −0.3 peggiore, oltre peggio molto.")
    if p is None or q_ is None or p.sharpe is None or q_.sharpe is None:
        out.append(Verdict("Rendimento per rischio", "n.d.", None, "servono circa un anno di dati comuni", rule))
    else:
        diff = p.sharpe - q_.sharpe
        lv = _band(-diff, [-0.3, -0.1, 0.1, 0.3], [2, 1, 0, -1, -2])
        txt = {2: "Molto migliore", 1: "Migliore", 0: "Simile", -1: "Peggiore", -2: "Molto peggiore"}[lv]
        out.append(Verdict("Rendimento per rischio", txt, lv, f"{p.sharpe:.2f} contro {q_.sharpe:.2f} di {base}", rule))

    # 5. calo massimo rispetto al riferimento della classe (per ruolo) o al portafoglio
    rule = (f"Calo massimo del titolo diviso quello di {base}: fino a 0.7 molto più contenuto, fino a 0.95 più "
            "contenuto, fino a 1.3 simile, fino a 2 più profondo, oltre molto più profondo.")
    if p is None or q_ is None or q_.max_dd >= 0:
        out.append(Verdict("Calo massimo", "n.d.", None, "dati insufficienti", rule))
    else:
        ratio = p.max_dd / q_.max_dd
        lv = _band(-ratio, [-2.0, -1.3, -0.95, -0.7], [-2, -1, 0, 1, 2])
        txt = {2: "Molto più contenuto", 1: "Più contenuto", 0: "Simile", -1: "Più profondo", -2: "Molto più profondo"}[lv]
        out.append(Verdict("Calo massimo", txt, lv, f"{p.max_dd:.1%} contro {q_.max_dd:.1%} di {base}", rule))
    return out


# Verdetti che guardano al passato recente (rendimento e calo massimo di un periodo): si mostrano come contesto ma non
# entrano nella sintesi, perché cambiano molto col periodo scelto. La sintesi si basa su quelli strutturali.
CONTEXT_LABELS = {"Rendimento per rischio", "Calo massimo"}


def summarize(verdicts: list[Verdict]) -> Summary:
    """Media dei verdetti strutturali disponibili (esclusi quelli di contesto), riportata su cinque livelli."""
    lv = [v.level for v in verdicts if v.level is not None and v.label not in CONTEXT_LABELS]
    if len(lv) < 3:
        return Summary(None, None, "Dati insufficienti", len(lv))
    score = sum(lv) / len(lv)
    level = _band(score, [-1.2, -0.4, 0.4, 1.2], [-2, -1, 0, 1, 2])
    note = ""
    if level > -1 and any(v.label == "Sovrapposizione" and v.level == -2 for v in verdicts):
        level, note = -1, "Limitato: il titolo duplica un titolo già in portafoglio."
    text = {2: "Ha molto senso", 1: "Ha senso", 0: "Dipende", -1: "Poco sensato", -2: "Non ha senso"}[level]
    return Summary(score, level, text, len(lv), note)
