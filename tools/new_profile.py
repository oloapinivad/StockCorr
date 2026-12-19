"""Crea un profilo per un altro utente che ha solo l'elenco titoli del broker (.xls/.xlsx).

    python tools/new_profile.py anna "/percorso/Lista titoli.xls" [--cash 5000]

Crea profili/<nome>/ con config.yaml (riferimenti e parametri di config.example.yaml, portafoglio = il file) e copia lì l'elenco
titoli come `titoli.xls`: per aggiornarlo basta sostituire quel file con una nuova esportazione. Compare nel selettore Utente dell'app (o `./start.sh <nome>`).
I dati del profilo (profili/) non vanno su git. Il file è solo letto; ISIN e ticker vanno a Yahoo e justETF, nomi e quantità no.
"""
from __future__ import annotations

import argparse
import re
import shutil
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("nome")
    ap.add_argument("file")
    ap.add_argument("--cash", type=float, default=0.0, help="liquidità in euro (non è nell'elenco titoli)")
    a = ap.parse_args()
    if not re.fullmatch(r"[a-z0-9_-]+", a.nome):
        print("Il nome del profilo: minuscole, numeri, - e _")
        return 1
    src = Path(a.file).expanduser()
    if src.suffix.lower() not in (".xls", ".xlsx"):
        print("Serve un file .xls o .xlsx")
        return 1
    sys.path.insert(0, str(ROOT))
    from corrtool.broker_xls import read_holdings
    h = read_holdings(src)                                     # fallisce subito se il formato non è quello atteso
    d = ROOT / "profili" / a.nome
    d.mkdir(parents=True, exist_ok=True)
    dst = d / ("titoli" + src.suffix.lower())
    shutil.copy2(src, dst)
    cfg = yaml.safe_load((ROOT / "config.example.yaml").read_text(encoding="utf-8"))
    cfg.pop("monitor", None)
    cfg["portfolio_performance_file"] = str(dst)
    cfg["cash_eur"] = a.cash
    (d / "config.yaml").write_text("# Profilo «%s»: portafoglio da elenco titoli del broker (nessuna storia delle operazioni).\n"
                                   "# cash_eur = liquidità (non è nel file). Sostituisci titoli.xls con una nuova esportazione per aggiornare.\n"
                                   "# classificazione.yaml (facoltativo) corregge le classificazioni dedotte; isin_map.yaml associa un ticker a un ISIN.\n" % a.nome
                                   + yaml.safe_dump(cfg, allow_unicode=True, sort_keys=False), encoding="utf-8")
    print(f"Profilo creato in {d}: {len(h.rows)} titoli, controvalore {h.total:,.2f} €, al {h.asof:%d/%m/%Y}.")
    for w in h.warnings:
        print("  attenzione:", w)
    print(f"Avvio: ./start.sh {a.nome}  (oppure scegli «{a.nome}» nel selettore Utente dell'app)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
