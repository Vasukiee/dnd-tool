"""Il terminale che chiede la password master."""
import pytest
from werkzeug.security import generate_password_hash

import app as registro
import db


@pytest.fixture
def porta(client, monkeypatch):
    monkeypatch.setattr(registro, "modalita_giocatrice_attiva", True)
    db.set_password_master(generate_password_hash("abisso"))

    def bussa(password):
        return client.post("/sblocca-modalita", data={"password": password, "next": "/indagini/"}).get_data(as_text=True)
    return bussa


def test_chiede_la_password(client, porta):
    pagina = client.get("/sblocca-modalita?next=/indagini/").get_data(as_text=True)
    assert 'type="password"' in pagina and "/indagini/" in pagina
    assert "ACCESSO NEGATO" not in pagina and "ACCESSO CONSENTITO" not in pagina


def test_password_sbagliata(porta):
    prima, seconda = porta("x"), porta("y")
    assert "ACCESSO NEGATO" in prima and "Tentativo 1" in prima and "Tentativo 2" in seconda
    assert 'type="password"' in seconda                 # si può riprovare subito
    assert registro.modalita_giocatrice_attiva and "ACCESSO CONSENTITO" not in seconda


def test_password_giusta(porta):
    porta("x")
    pagina = porta("abisso")
    assert "ACCESSO CONSENTITO" in pagina and 'role="progressbar"' in pagina and 'href="/indagini/"' in pagina
    assert 'type="password"' not in pagina and not registro.modalita_giocatrice_attiva
    assert "Tentativo 1" in porta("z")                  # il conto riparte


def test_senza_password_impostata_spiega_cosa_fare(client, monkeypatch):
    monkeypatch.setattr(registro, "modalita_giocatrice_attiva", True)
    pagina = client.post("/sblocca-modalita", data={"password": "x"}).get_data(as_text=True)
    assert "imposta_password.py" in pagina and "ACCESSO NEGATO" not in pagina


@pytest.mark.parametrize("destinazione", ["https://altrove.example", "//altrove.example", "/\\altrove.example"])
def test_non_porta_fuori_dal_sito(client, porta, destinazione):
    pagina = client.post("/sblocca-modalita", data={"password": "abisso", "next": destinazione}).get_data(as_text=True)
    assert "altrove" not in pagina
