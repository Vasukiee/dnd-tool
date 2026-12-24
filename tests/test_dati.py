"""Il database vive in dati/, dove git non può toccarlo."""
import os
import sqlite3
import subprocess

import pytest

import db
from conftest import RADICE


def scrivi(percorso, nome):
    conn = sqlite3.connect(percorso)
    conn.execute("CREATE TABLE prova (nome TEXT)")
    conn.execute("INSERT INTO prova VALUES (?)", (nome,))
    conn.commit()
    conn.close()


def leggi(percorso):
    conn = sqlite3.connect(percorso)
    try:
        return conn.execute("SELECT nome FROM prova").fetchone()[0]
    finally:
        conn.close()


@pytest.fixture
def luoghi(tmp_path):
    return str(tmp_path / "campagna.db"), str(tmp_path / "dati" / "campagna.db")


def test_il_database_di_prima_trasloca(luoghi):
    vecchio, nuovo = luoghi
    scrivi(vecchio, "suo")
    db.trasloca(vecchio, nuovo)
    assert not os.path.exists(vecchio) and leggi(nuovo) == "suo"
    db.trasloca(vecchio, nuovo)                       # rilanciare non cambia nulla
    assert leggi(nuovo) == "suo"


def test_non_sovrascrive_mai_quello_in_uso(luoghi, capsys):
    vecchio, nuovo = luoghi
    scrivi(vecchio, "altro")
    os.makedirs(os.path.dirname(nuovo))
    scrivi(nuovo, "in uso")
    db.trasloca(vecchio, nuovo)
    assert leggi(nuovo) == "in uso" and leggi(vecchio) == "altro"
    assert "non viene usato" in capsys.readouterr().out


def test_prima_installazione(luoghi):
    vecchio, nuovo = luoghi
    db.trasloca(vecchio, nuovo)
    assert os.path.isdir(os.path.dirname(nuovo)) and not os.path.exists(nuovo)


def test_se_il_file_e_occupato_non_parte_con_un_database_vuoto(luoghi, monkeypatch):
    vecchio, nuovo = luoghi
    scrivi(vecchio, "suo")

    def occupato(*_):
        raise PermissionError
    monkeypatch.setattr(os, "replace", occupato)
    with pytest.raises(SystemExit):
        db.trasloca(vecchio, nuovo)
    assert leggi(vecchio) == "suo"


def test_una_copia_al_giorno_e_solo_le_ultime(database):
    cartella = database.parent / "copie"
    for giorno in range(1, 13):
        db.copia_di_sicurezza(f"2026-12-{giorno:02d}")
    assert len(os.listdir(cartella)) == db.COPIE_DA_TENERE
    ultima = cartella / "campagna-2026-12-12.db"
    prima = ultima.read_bytes()
    db.upsert_npc("Arrivato dopo")
    db.copia_di_sicurezza("2026-12-12")               # quella del giorno è già fatta
    assert ultima.read_bytes() == prima
    assert sqlite3.connect(ultima).execute("PRAGMA integrity_check").fetchone()[0] == "ok"


def test_senza_database_non_c_e_nulla_da_copiare(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "manca.db"))
    db.copia_di_sicurezza()
    assert os.listdir(tmp_path) == []


def test_git_non_vede_i_dati_di_chi_gioca():
    percorsi = ["dati/campagna.db", "dati/copie/campagna-2026-12-24.db", "campagna.db", "copioni/sessione_01.md"]
    esito = subprocess.run(["git", "check-ignore", "--no-index", *percorsi], cwd=RADICE, capture_output=True, text=True)
    if esito.returncode == 128:
        pytest.skip("non è una cartella scaricata con git")
    assert esito.stdout.split() == percorsi
