"""Editor del copione: un salvataggio non cancella ciò che è stato cambiato
altrove dopo l'apertura della pagina."""
import re

import pytest

import copioni
import db

URL = "/copioni/4/modifica"


@pytest.fixture(params=["db", "disk"])
def copione(request, monkeypatch, tmp_path):
    monkeypatch.setattr(db, "get_storage_mode", lambda: request.param)
    monkeypatch.setattr(copioni, "COPIONI_DIR", str(tmp_path))
    copioni.salva_testo_sessione(4, "# Prova\r\n\r\nPrima riga")


def _apri(master):
    pagina = master.get(URL)
    assert "no-store" in pagina.headers["Cache-Control"]  # col tasto Indietro non torna il testo vecchio
    return re.search(r'const _improntaIniziale = "(\w+)"', pagina.get_data(as_text=True))[1]


def _salva(master, testo, **altro):
    return master.post(URL, json={"contenuto": testo, **altro})


def test_salvataggi_di_fila_dalla_stessa_pagina(master, copione):
    impronta = _apri(master)
    for testo in ("# Prova\n\nUna", "# Prova\n\nUna\n\nDue\r\n", "# Prova\n\nUna"):
        r = _salva(master, testo, impronta=impronta)
        assert r.status_code == 200 and r.json["ok"]
        impronta = r.json["impronta"]
    assert copioni.get_testo_sessione(4) == "# Prova\n\nUna"
    assert _apri(master) == impronta


def test_copione_cambiato_altrove_non_viene_coperto(master, copione):
    impronta = _apri(master)
    copioni.salva_testo_sessione(4, "# Prova\n\n@scena: 1-1 | Aggiunta altrove")
    r = _salva(master, "# Prova\n\nIl mio testo", impronta=impronta)
    assert r.status_code == 409
    assert r.json["conflitto"] is True and r.json["ok"] is False
    assert r.json["contenuto"] == "# Prova\n\n@scena: 1-1 | Aggiunta altrove"
    assert "Aggiunta altrove" in copioni.get_testo_sessione(4)

    # Sovrascrivere si può, ma solo la versione che si è vista
    vista = r.json["impronta"]
    copioni.salva_testo_sessione(4, "# Prova\n\nCambiato di nuovo")
    assert _salva(master, "# Prova\n\nIl mio testo", impronta=vista).status_code == 409
    vista = _salva(master, "# Prova\n\nIl mio testo", impronta=vista).json["impronta"]
    assert _salva(master, "# Prova\n\nIl mio testo", impronta=vista).status_code == 200
    assert copioni.get_testo_sessione(4) == "# Prova\n\nIl mio testo"


def test_stesso_testo_gia_salvato_non_e_un_conflitto(master, copione):
    """La risposta del primo salvataggio si è persa e il master riprova."""
    impronta = _apri(master)
    assert _salva(master, "# Prova\n\nMio", impronta=impronta).status_code == 200
    r = _salva(master, "# Prova\n\nMio", impronta=impronta)
    assert r.status_code == 200 and r.json["impronta"] == _apri(master)


def test_senza_impronta_si_salva_come_prima(master, copione):
    assert _salva(master, "# Prova\n\nMio").status_code == 200
    assert copioni.get_testo_sessione(4) == "# Prova\n\nMio"


def test_solo_il_master_salva_o_vede_la_versione_nuova(master, anonimo, copione):
    r = _salva(anonimo, "# Prova\n\nIntrusa", impronta="0")
    assert r.status_code == 403 and "contenuto" not in r.json and "conflitto" not in r.json


def test_sola_lettura_dal_pc_non_e_un_conflitto(tmp_path):
    """Anche sessione_locale.py risponde 409: l'editor non deve proporre di
    sovrascrivere."""
    from flask import Flask

    import sessione_locale
    import sincronia
    app = Flask("prova")
    app.add_url_rule("/copioni/<int:n>/modifica", "copioni_modifica", lambda n: "", methods=["GET", "POST"])
    sessione_locale.installa(app, sincronia.Sincronia(str(tmp_path / "pc.db"), None))
    r = app.test_client().post(URL, json={"contenuto": "x"})
    assert r.status_code == 409 and "conflitto" not in r.json and r.json["errore"]
