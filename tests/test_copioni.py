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


# --- EPISODI ---

def leggi(risposta):
    return risposta.get_data(as_text=True)


def test_la_stessa_sessione_in_episodi_diversi(client, cartella):
    db.add_episodio(2, "La cattedrale")
    cartella("sessione_01.md", "# Prologo\n")
    cartella("episodio_01_sessione_01.md", "# Sbarco\n")
    cartella("episodio_02_sessione_01_a.md", "# Portone\n")
    cartella("episodio_02_sessione_01_b.md", "Seconda scena\n")
    pagina = leggi(client.get("/copioni"))
    # prima l'episodio più recente; chi non ha episodio in fondo
    assert [pagina.index(t) for t in ("La cattedrale", "Portone", "Episodio 1", "Sbarco", "Prologo")] == \
        sorted(pagina.index(t) for t in ("La cattedrale", "Portone", "Episodio 1", "Sbarco", "Prologo"))
    assert "Seconda scena" in leggi(client.get("/copioni/2001")) and "Sbarco" in leggi(client.get("/copioni/1001"))
    assert "Prologo" in leggi(client.get("/copioni/1"))


def test_assegnare_un_copione_a_un_episodio(client, cartella):
    db.add_episodio(2)
    cartella("sessione_03_scena_00.md", "# Sessione 3\n")
    db.set_sessione_completata(3, True)
    client.post("/copioni/3/numero", data={"numero": "3", "episodio": "2"})
    assert os.listdir(cartella.percorso) == ["episodio_02_sessione_03_scena_00.md"]
    assert db.get_sessione_completata(2003) and not db.get_sessione_completata(3)
    client.post("/copioni/2003/numero", data={"numero": "1", "episodio": ""})
    assert os.listdir(cartella.percorso) == ["sessione_01_scena_00.md"]
    assert (cartella.percorso / "sessione_01_scena_00.md").read_text() == "# Sessione 1\n"
    assert "non esiste più" in leggi(client.post("/copioni/1/numero", data={"numero": "1", "episodio": "9"},
                                                 follow_redirects=True))


def test_i_copioni_seguono_l_episodio_che_cambia_numero(client, cartella):
    due = db.add_episodio(2)
    cartella("episodio_02_sessione_01.md")
    cartella("episodio_02_sessione_02.md")
    db.set_sessione_completata(2002, True)
    client.post(f"/episodi/{due}/modifica", data={"numero": "5", "titolo": ""})
    assert sorted(os.listdir(cartella.percorso)) == ["episodio_05_sessione_01.md", "episodio_05_sessione_02.md"]
    assert db.get_sessione_completata(5002) and db.get_all_episodi()[0]["numero"] == 5


def test_un_episodio_non_prende_i_copioni_di_un_altro(client, cartella):
    due = db.add_episodio(2)
    cartella("episodio_02_sessione_01.md")
    cartella("episodio_05_sessione_01.md")            # di un episodio 5 eliminato
    pagina = leggi(client.post(f"/episodi/{due}/modifica", data={"numero": "5", "titolo": ""}, follow_redirects=True))
    assert "già" in pagina and db.get_all_episodi()[0]["numero"] == 2
    assert sorted(os.listdir(cartella.percorso)) == ["episodio_02_sessione_01.md", "episodio_05_sessione_01.md"]


def test_eliminare_un_episodio_non_tocca_i_copioni(client, cartella):
    due = db.add_episodio(2)
    cartella("episodio_02_sessione_01.md", "# Portone\n")
    client.post(f"/episodi/{due}/elimina")
    assert "Portone" in leggi(client.get("/copioni")) and os.listdir(cartella.percorso) == ["episodio_02_sessione_01.md"]


def test_nuovo_copione(client, cartella):
    db.add_episodio(1)
    db.add_episodio(2)
    risposta = client.post("/copioni/nuovo", data={"episodio": "2", "numero": "1", "titolo": " Il portone "})
    assert risposta.headers["Location"].endswith("/copioni/2001/modifica")
    assert (cartella.percorso / "episodio_02_sessione_01.md").read_text(encoding="utf-8") == "# Il portone\n"
    # non si sovrascrive, e il prossimo proposto è il 2
    assert "già un copione" in leggi(client.post("/copioni/nuovo", data={"episodio": "2", "numero": "1", "titolo": "x"},
                                                 follow_redirects=True))
    assert 'name="numero" class="form-input" min="1" max="999" step="1" required value="2"' in leggi(client.get("/copioni"))
    client.post("/copioni/nuovo", data={"episodio": "", "numero": "7", "titolo": ""})
    assert (cartella.percorso / "sessione_07.md").read_text() == "# Sessione 7\n"


def test_la_cronaca_porta_al_copione(client, cartella, monkeypatch):
    import app as registro
    due = db.add_episodio(2)
    db.add_evento(1, "Portone", episodio_id=due)
    assert "/copioni/2001" not in leggi(client.get("/eventi"))
    cartella("episodio_02_sessione_01.md")
    assert "/copioni/2001" in leggi(client.get("/eventi"))
    monkeypatch.setattr(registro, "modalita_giocatrice_attiva", True)
    assert "/copioni/2001" not in leggi(client.get("/eventi"))        # è ancora una bozza
    db.set_sessione_completata(2001, True)
    assert "/copioni/2001" in leggi(client.get("/eventi"))
