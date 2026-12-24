"""Vista live: cambio di scena in avanti e all'indietro."""
import pytest

import db
from blueprints import indagini as bp_indagini


@pytest.fixture
def indagine():
    """Un indizio nel prologo (scena 0), uno in scena 1 e due in scena 2."""
    bp_indagini._cache_polling.clear()
    conn = db.get_connection()
    cur = conn.cursor()
    cur.execute("INSERT INTO indagini (titolo) VALUES (%s) RETURNING id", ("Prova",))
    iid = cur.fetchone()[0]
    conn.commit()
    conn.close()
    for numero, titolo in ((1, "Prologo"), (11, "Uno"), (21, "Due"), (22, "Tre")):
        db.add_nodo(iid, numero, titolo)
    yield iid
    bp_indagini._cache_polling.clear()


def _vai(master, iid, scena):
    risposta = master.post(f"/indagini/{iid}/avanza-scena", json={"scena_corrente": scena})
    assert risposta.status_code == 200
    return risposta.get_json()


def test_tornare_indietro_non_cancella_gli_indizi(master, indagine):
    nodi = {n["numero_nodo"]: str(n["id"]) for n in db.get_nodi_indagine(indagine)}
    _vai(master, indagine, 2)
    master.post(f"/indagini/{indagine}/nodi/{nodi[21]}/sblocca", json={"manuale": True})

    stati = _vai(master, indagine, 1)["stati"]
    assert stati[nodi[21]] == "SCOPERTO"
    assert stati[nodi[22]] == "ASSENTE"  # mai scoperto: sparisce con la sua scena
    assert master.get(f"/indagini/{indagine}/stato-live").get_json()["stati"] == stati

    assert _vai(master, indagine, 2)["stati"][nodi[21]] == "SCOPERTO"


def test_solo_la_scena_zero_riapre_il_sipario(master, indagine):
    """È ciò che la live dice prima di tornarci."""
    _vai(master, indagine, 2)
    assert _vai(master, indagine, 1)["sipario_aperto"] is False
    assert _vai(master, indagine, 0)["sipario_aperto"] is True
