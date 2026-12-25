"""Cambiare nome a una scheda modifica quella scheda, non ne crea un'altra."""
import pytest

import db

SEZIONI = [("npc", db.upsert_npc), ("fazioni", db.upsert_fazione), ("locations", db.upsert_location)]


def righe(tabella):
    return db._leggi(f"SELECT * FROM {tabella} ORDER BY id")


@pytest.mark.parametrize("tabella, crea", SEZIONI)
def test_rinominare_non_crea_doppioni(client, tabella, crea):
    id_ = crea("Vecchio", note="appunti")
    risposta = client.post(f"/{tabella}/{id_}/edita", data={"nome": " Nuovo ", "note": "cambiati"})
    assert risposta.headers["Location"].endswith(f"/{tabella}/{id_}")
    assert [(r["id"], r["nome"], r["note"]) for r in righe(tabella)] == [(id_, "Nuovo", "cambiati")]


@pytest.mark.parametrize("tabella, crea", SEZIONI)
def test_un_nome_gia_preso_si_rifiuta_senza_perdere_il_testo(client, tabella, crea):
    id_, altro = crea("Uno", note="primi"), crea("Due", note="secondi")
    prima = righe(tabella)
    pagina = client.post(f"/{tabella}/{id_}/edita", data={"nome": "Due", "note": "scritto adesso"}).get_data(as_text=True)
    assert "già" in pagina and "scritto adesso" in pagina and righe(tabella) == prima and altro
    for vuoto in ("", "   "):
        client.post(f"/{tabella}/{id_}/edita", data={"nome": vuoto})
        assert righe(tabella) == prima


def test_i_collegamenti_seguono_il_nome_nuovo(client):
    fazione, luogo = db.upsert_fazione("Inquisizione"), db.upsert_location("Iberia")
    npc = db.upsert_npc("Irene", fazione_id=fazione, location_attuale_id=luogo)
    client.post(f"/fazioni/{fazione}/edita", data={"nome": "Sacra Inquisizione"})
    client.post(f"/locations/{luogo}/edita", data={"nome": "Costa di Iberia", "fazioni": [fazione]})
    scheda = db.get_npc_full(npc)
    assert (scheda["fazione_nome"], scheda["location_nome"]) == ("Sacra Inquisizione", "Costa di Iberia")
    assert [f["nome"] for f in db.get_location_full(luogo)["fazioni"]] == ["Sacra Inquisizione"]


def test_un_errore_nel_modulo_del_luogo_tiene_le_fazioni_spuntate(client):
    fazione = db.upsert_fazione("Rhodes Island")
    luogo = db.upsert_location("Uno")
    db.upsert_location("Due")
    pagina = client.post(f"/locations/{luogo}/edita", data={"nome": "Due", "fazioni": [fazione]}).get_data(as_text=True)
    assert f'value="{fazione}" checked' in pagina


def test_due_omonimi_gia_esistenti_si_modificano_uno_alla_volta(client):
    uno = db.upsert_npc("Irene")
    due = db._scrivi("INSERT INTO npc (nome) VALUES ('Irene')").lastrowid
    client.post(f"/npc/{due}/edita", data={"nome": "Irene", "note": "solo la seconda"})
    assert [(r["id"], r["note"]) for r in righe("npc")] == [(uno, None), (due, "solo la seconda")]
