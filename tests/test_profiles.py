"""Selettore utente: elenco delle cartelle, utente di partenza, cambio dei moduli. Senza rete."""
import sys

import profiles as P


def _mk(root, *names):
    for n in names:
        (root / "profili" / n).mkdir(parents=True)
        (root / "profili" / n / "config.yaml").write_text("x: 1")


def test_un_utente_una_cartella(tmp_path):
    assert P.list_profiles(tmp_path) == [P.MAIN]                          # installazione nuova: dati nella cartella del progetto
    _mk(tmp_path, "paolo", "anna")
    (tmp_path / "profili" / "vuota").mkdir()                              # senza config.yaml: non è un utente
    assert P.list_profiles(tmp_path) == ["anna", "paolo"]
    assert P.home_of("paolo", tmp_path) == tmp_path / "profili" / "paolo" and P.home_of(P.MAIN, tmp_path) == tmp_path


def test_utente_di_partenza(tmp_path, monkeypatch):
    _mk(tmp_path, "paolo", "anna")
    monkeypatch.setattr(P, "_START", None)
    assert P.default_profile(tmp_path) == "anna"                      # nessuna traccia: il primo
    P.remember("paolo", tmp_path)
    assert P.default_profile(tmp_path) == "paolo"                          # l'ultimo usato
    monkeypatch.setattr(P, "_START", str(tmp_path / "profili" / "anna"))
    assert P.default_profile(tmp_path) == "anna"                      # ./start.sh <nome> vince


def test_cartella_fuori_da_profili_resta_a_utente_unico(tmp_path, monkeypatch):
    _mk(tmp_path, "a", "b")
    monkeypatch.setattr(P, "_START", str(tmp_path / "demo"))
    assert P._custom(tmp_path) and not P.multi(tmp_path)


def test_cambio_utente_ricarica_i_moduli(tmp_path, monkeypatch):
    _mk(tmp_path, "a", "b")
    monkeypatch.setattr(P, "_START", None)
    monkeypatch.setattr(P, "_current", None)
    monkeypatch.setenv("STOCKCORR_HOME", "x")
    import corrtool.config  # noqa: F401
    assert not P.activate("a", tmp_path)                                   # prima attivazione: nessun «cambio»
    assert "corrtool.config" not in sys.modules and P.current() == "a"
    import os
    assert os.environ["STOCKCORR_HOME"] == str(tmp_path / "profili" / "a")
    import corrtool.config as C
    assert str(C.DATA) == str(tmp_path / "profili" / "a")
    assert P.activate("b", tmp_path) and "corrtool.config" not in sys.modules
    import corrtool.config as C2
    assert str(C2.DATA) == str(tmp_path / "profili" / "b")
    assert not P.activate("b", tmp_path)
