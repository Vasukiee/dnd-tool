import app as registro
import db
import rete


def test_legami_ricavati_da_cio_che_condividono():
    irene = {"id": 1, "fazione_id": 7, "location_attuale_id": 3}
    altri = [irene, {"id": 2, "nome": "Dario", "fazione_id": 7, "location_attuale_id": 3, "stato": "vivo"},
             {"id": 3, "nome": "Elina", "fazione_id": None, "location_attuale_id": None, "stato": "vivo"},
             {"id": 4, "nome": "Kal'tsit", "fazione_id": 9, "location_attuale_id": 4, "stato": "vivo"}]
    legami = rete.legami(irene, altri, {1: {"Le sparizioni"}, 3: {"Le sparizioni", "Altro"}, 4: {"Altro"}})
    assert [(n["id"], n["motivi"]) for n in legami] == [
        (2, ["stessa fazione", "stesso luogo"]), (3, ["Le sparizioni"])]      # prima chi ne ha di più


def test_chi_non_ha_nulla_in_comune_non_ha_legami():
    solo = {"id": 1, "fazione_id": None, "location_attuale_id": None}
    assert rete.legami(solo, [solo, {"id": 2, "nome": "X", "fazione_id": None, "location_attuale_id": None}], {}) == []


def test_disposizione_dentro_il_disegno():
    for quanti in range(1, rete.MASSIMO + 1):
        punti = [rete.posto(i, quanti) for i in range(quanti)]
        assert len({(p["x"], p["y"]) for p in punti}) == quanti
        assert all(abs(p["x"]) <= rete.RAGGIO and abs(p["y"]) <= rete.RAGGIO for p in punti)


def test_la_rete_non_svela_personaggi_nascosti(client, monkeypatch):
    fazione = db.upsert_fazione("Inquisizione")
    irene, spia = db.upsert_npc("Irene", fazione_id=fazione), db.upsert_npc("La spia", fazione_id=fazione)
    db.set_npc_visibile(irene, True)
    assert "La spia" in client.get(f"/npc/{irene}").get_data(as_text=True)
    monkeypatch.setattr(registro, "modalita_giocatrice_attiva", True)
    pagina = client.get(f"/npc/{irene}").get_data(as_text=True)
    assert "Irene" in pagina and "La spia" not in pagina and spia
