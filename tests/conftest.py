"""I test non toccano mai campagna.db: CAMPAGNA_DB va impostata prima di
importare db, perché app.py applica lo schema all'avvio."""
import os
import sys
import tempfile

RADICE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, RADICE)
os.environ["CAMPAGNA_DB"] = os.path.join(tempfile.mkdtemp(prefix="registro_test_"), "campagna.db")

import pytest  # noqa: E402

import db  # noqa: E402


@pytest.fixture
def database(tmp_path, monkeypatch):
    """Un database vuoto e nuovo per ogni test."""
    percorso = tmp_path / "prova.db"
    monkeypatch.setattr(db, "DB_PATH", str(percorso))
    db.applica_schema()
    return percorso


@pytest.fixture
def client(database, monkeypatch):
    """L'app in vista Master."""
    import app as registro
    monkeypatch.setattr(registro, "modalita_giocatrice_attiva", False)
    registro.app.config["TESTING"] = True
    return registro.app.test_client()


@pytest.fixture
def ind(client):
    import indagini_db as idb
    return idb.crea_indagine("Il furto")
