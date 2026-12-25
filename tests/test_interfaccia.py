"""Temi, sommario e pagine: tutto si apre, in entrambe le viste, senza chiamare altri siti."""
import os
import re

import pytest

import app as registro
import db
import indagini_db as idb
import indagini_partita
from conftest import RADICE

ELENCHI = ["/", "/npc", "/fazioni", "/locations", "/quest", "/eventi", "/ritrovamenti/", "/soggetti", "/copioni", "/audio"]


@pytest.mark.parametrize("giocatrice", [False, True])
def test_le_pagine_si_aprono(client, monkeypatch, giocatrice):
    monkeypatch.setattr(registro, "modalita_giocatrice_attiva", giocatrice)
    for pagina in ELENCHI:
        assert client.get(pagina).status_code == 200, pagina


def test_temi(client):
    db.set_palette_colore("--gold", "#ffffff")
    assert client.post("/palette/tema", json={"tema": "abisso"}).status_code == 200
    assert db.get_palette()["--ink"] == "#061a26"
    assert client.post("/palette/tema", json={"tema": "terminale"}).status_code == 200
    assert db.get_palette() == {}                       # torna ai colori di style.css
    for corpo in ({"tema": "boh"}, {"tema": []}, [], None):
        assert client.post("/palette/tema", json=corpo).status_code == 400


def test_i_temi_usano_solo_variabili_personalizzabili():
    for tema in registro.TEMI:
        assert set(tema["colori"]) <= registro._VARIABILI_PALETTE
        assert all(re.fullmatch(r"#[0-9a-f]{6}", c) for c in tema["colori"].values())


def test_il_sommario_non_svela_nulla_in_vista_giocatrice(client, monkeypatch):
    idb.crea_partita(idb.crea_indagine("Il maggiordomo assassino"), "Giovedì")
    db.upsert_quest("Incarico segreto", tipo="main", stato="attiva")
    pagina = client.get("/").get_data(as_text=True)
    assert "Il maggiordomo assassino" in pagina and "Incarico segreto" in pagina
    monkeypatch.setattr(registro, "modalita_giocatrice_attiva", True)
    pagina = client.get("/").get_data(as_text=True)
    assert "Il maggiordomo assassino" not in pagina and "Incarico segreto" not in pagina


def test_i_campi_vuoti_restano_vuoti(client):
    npc = db.upsert_npc("Irene")
    assert "None" not in client.get(f"/npc/{npc}/edita").get_data(as_text=True)


def test_nessuna_risorsa_da_altri_siti():
    """L'app deve funzionare senza rete (i video di YouTube a parte)."""
    for cartella in ("static", "templates"):
        for base, _, nomi in os.walk(os.path.join(RADICE, cartella)):
            for nome in nomi:
                if nome.endswith((".css", ".js", ".html")):
                    with open(os.path.join(base, nome), encoding="utf-8") as f:
                        siti = set(re.findall(r"(?:src|href)=\"https?://([^/\"]+)|url\([\"']?https?://([^/)\"']+)", f.read()))
                    assert {a or b for a, b in siti} <= {"www.youtube.com"}, nome


def test_il_testo_none_dei_vecchi_dati_non_si_vede(client):
    quest = db.upsert_quest("Vecchio incarico", note="None", riassunto="None")
    for pagina in (f"/quest/{quest}", f"/quest/{quest}/edita"):
        assert "None" not in client.get(pagina).get_data(as_text=True)


def test_il_sommario_non_conta_cio_che_e_nascosto(client, monkeypatch):
    prima = db.get_stats_riepilogo(solo_visibili=True)
    db.upsert_npc("Nascosto", stato="vivo")
    db.upsert_quest("Incarico nascosto", stato="attiva")
    db.upsert_location("Luogo nascosto")
    assert db.get_stats_riepilogo(solo_visibili=True) == prima
    tutto = db.get_stats_riepilogo()
    assert tutto["npc_totali"] > prima["npc_totali"] and tutto["quest_attive"] > prima["quest_attive"]
    assert tutto["locations_totali"] > prima["locations_totali"]


def test_sommario_con_partita_in_corso(client, ind):
    calice = idb.crea_nodo(ind, "prova", "Calice")
    idb.crea_nodo(ind, "prova", "Fiala")
    partita = idb.crea_partita(ind, "Giovedì")
    client.post(f"/indagini/partite/{partita}/attiva")
    assert (indagini_partita.riepilogo()["trovate"], indagini_partita.riepilogo()["prove"]) == (0, 2)
    indagini_partita.muovi(partita, "completa", calice)
    assert indagini_partita.riepilogo()["trovate"] == 1
    pagina = client.get("/").get_data(as_text=True)
    assert "Prove su 2" in pagina and "Giovedì" in pagina


def test_ogni_sezione_ha_la_sua_sagoma(client):
    stile = open(os.path.join(RADICE, "static", "style.css"), encoding="utf-8").read()
    for chiave in set(re.findall(r'data-e="(\w+)"', client.get("/").get_data(as_text=True))):
        assert f'[data-e="{chiave}"]' in stile
        assert os.path.exists(os.path.join(RADICE, "static", "emblemi", f"{chiave}.svg"))


def test_il_movimento_si_ferma_solo_dal_sommario(client):
    assert 'id="moto-btn"' in client.get("/").get_data(as_text=True)
    assert 'id="moto-btn"' not in client.get("/npc").get_data(as_text=True)


def test_ingresso_prts_solo_sul_sommario(client):
    pagina = client.get("/").get_data(as_text=True)
    assert "ENTRA" in pagina and "Prof. Vxnitas" in pagina and registro.AVVIO in pagina
    assert 'id="prts"' not in client.get("/npc").get_data(as_text=True)
    # è solo scena: nessun campo vero, nulla da inviare
    assert "<input" not in pagina.split('id="prts"')[1].split("</section>")[0]


def test_i_disegni_citati_dallo_stile_esistono():
    for foglio in ("style.css", "indagini/indagini.css", "indagini/live.css"):
        stile = open(os.path.join(RADICE, "static", foglio), encoding="utf-8").read()
        for percorso in re.findall(r"url\(([^)]+)\)", stile):
            radice = RADICE if percorso.startswith("/") else os.path.join(RADICE, "static", os.path.dirname(foglio))
            assert os.path.exists(os.path.join(radice, percorso.lstrip("/"))), (foglio, percorso)
