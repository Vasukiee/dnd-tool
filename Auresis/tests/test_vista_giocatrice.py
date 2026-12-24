"""Pagina della vista giocatrice: ciò che deve essere già giusto nell'HTML."""
import re

import pytest

import db
from blueprints import indagini as bp_indagini


@pytest.fixture(autouse=True)
def senza_cache():
    bp_indagini._cache_polling.clear()
    yield
    bp_indagini._cache_polling.clear()


@pytest.fixture
def indagine():
    conn = db.get_connection()
    cur = conn.cursor()
    cur.execute("INSERT INTO indagini (titolo, visibile_giocatrice) VALUES (%s, TRUE) RETURNING id", ("Prova",))
    iid = cur.fetchone()[0]
    conn.commit()
    conn.close()
    db.add_nodo(iid, 11, "Uno")
    return iid


def _pagina(cliente, iid):
    return cliente.get(f"/indagini/{iid}/player").get_data(as_text=True)


def _classi_sipario(html):
    return re.search(r'<div class="([^"]*)" id="siparioOverlay"', html).group(1).split()


def test_sipario_chiuso_gia_nell_html(master, anonimo, indagine):
    # Senza partita e a sipario chiuso la scena preparata non si deve intravedere
    assert "attivo" in _classi_sipario(_pagina(anonimo, indagine))
    assert master.post(f"/indagini/{indagine}/sipario").get_json()["sipario_aperto"] is True
    assert "attivo" not in _classi_sipario(_pagina(anonimo, indagine))
    master.post(f"/indagini/{indagine}/sipario")
    assert "attivo" in _classi_sipario(_pagina(anonimo, indagine))


def test_il_titolo_riporta_alle_indagini(anonimo, indagine):
    testata = re.search(r'<h1 class="player-header__title">(.*?)</h1>', _pagina(anonimo, indagine), re.S).group(1)
    assert 'href="/indagini/"' in testata and "Prova" in testata
