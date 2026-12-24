"""Cambiare il numero di una sessione dalla pagina dei copioni."""
import os

import pytest

import copioni
import db


@pytest.fixture
def cartella(tmp_path, monkeypatch):
    percorso = tmp_path / "copioni"
    percorso.mkdir()
    monkeypatch.setattr(copioni, "COPIONI_DIR", str(percorso))

    def scrivi(nome, testo="# Titolo\n"):
        (percorso / nome).write_bytes(testo.encode("utf-8"))
    scrivi.percorso = percorso
    return scrivi


def rinumera(client, da, a):
    return client.post(f"/copioni/{da}/numero", data={"numero": a}, follow_redirects=True).get_data(as_text=True)


def test_rinomina_tutti_i_file_e_porta_la_spunta(client, cartella):
    cartella("sessione_03_scena_00.md", "## Under Tides - Sessione 3\r\n\r\nNella sessione 3 piove.\r\n")
    cartella("sessione_03_scena_01.md")
    cartella("sessione_30.md")
    db.set_sessione_completata(3, True)
    pagina = rinumera(client, 3, "4")
    assert sorted(os.listdir(cartella.percorso)) == ["sessione_04_scena_00.md", "sessione_04_scena_01.md", "sessione_30.md"]
    # nel titolo il numero segue, nel testo no; gli a capo restano com'erano
    assert (cartella.percorso / "sessione_04_scena_00.md").read_bytes() == \
        b"## Under Tides - Sessione 4\r\n\r\nNella sessione 3 piove.\r\n"
    assert "Sessione 4" in pagina
    assert db.get_sessione_completata(4) and not db.get_sessione_completata(3)


def test_una_bozza_non_eredita_vecchie_spunte(client, cartella):
    cartella("sessione_03.md")
    db.set_sessione_completata(5, True)     # rimasta da un copione che non c'è più
    rinumera(client, 3, "5")
    assert not db.get_sessione_completata(5)


def test_non_sovrascrive_un_altro_copione(client, cartella):
    cartella("sessione_03.md", "# Tre\n")
    cartella("sessione_4.md", "# Quattro\n")
    assert "già un copione per la sessione 4" in rinumera(client, 3, "4")
    assert (cartella.percorso / "sessione_03.md").read_text() == "# Tre\n"
    assert (cartella.percorso / "sessione_4.md").read_text() == "# Quattro\n"


@pytest.mark.parametrize("numero", ["", "0", "-1", "abc", "1000", "3.5"])
def test_numeri_non_validi(client, cartella, numero):
    cartella("sessione_03.md")
    assert "da 1 a 999" in rinumera(client, 3, numero)
    assert os.listdir(cartella.percorso) == ["sessione_03.md"]


def test_lo_showcase_e_le_sessioni_assenti_non_si_rinumerano(client, cartella):
    cartella("sessione_00_showcase.md")
    rinumera(client, 0, "2")
    assert "Nessun copione" in rinumera(client, 7, "2")
    assert os.listdir(cartella.percorso) == ["sessione_00_showcase.md"]
    assert "/copioni/0/numero" not in client.get("/copioni").get_data(as_text=True)


def test_se_un_file_non_si_rinomina_torna_tutto_come_prima(client, cartella, monkeypatch):
    cartella("sessione_03_a.md", "# Sessione 3\n")
    cartella("sessione_03_b.md", "# Sessione 3\n")
    vero = os.rename

    def rename(da, a):
        if da.endswith("sessione_03_b.md"):
            raise PermissionError("in uso")
        vero(da, a)
    monkeypatch.setattr(os, "rename", rename)
    db.set_sessione_completata(3, True)
    assert "aperto in un altro programma" in rinumera(client, 3, "4")
    assert sorted(os.listdir(cartella.percorso)) == ["sessione_03_a.md", "sessione_03_b.md"]
    assert (cartella.percorso / "sessione_03_a.md").read_text() == "# Sessione 3\n"
    assert db.get_sessione_completata(3)
