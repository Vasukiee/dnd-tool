"""Fazioni di luoghi e soggetti, soggetti ed episodi degli incarichi; campi tolti e parole cambiate."""
import os
import re
import subprocess
import sys

import pytest

import app as registro
import db
from conftest import RADICE


def leggi(risposta):
    return risposta.get_data(as_text=True)


@pytest.fixture
def mondo(database):
    return {"rhodes": db.upsert_fazione("Rhodes Island"), "abissali": db.upsert_fazione("Cacciatori Abissali"),
            "amiya": db.crea_pg(nome="Amiya", stato="vivo"), "skadi": db.crea_pg(nome="Skadi", stato="vivo"),
            "uno": db.add_episodio(1, "La baia"), "due": db.add_episodio(2)}


def spuntati(pagina, campo):
    return {int(v) for v in re.findall(rf'name="{campo}" value="(\d+)" checked', pagina)}


def id_di(tabella, nome):
    return db._leggi(f"SELECT id FROM {tabella} WHERE nome = ?", (nome,))[0]["id"]


def test_fazioni_presenti_in_un_luogo(client, mondo):
    client.post("/locations/nuova", data={"nome": "Iberia", "fazioni": [mondo["rhodes"], mondo["abissali"]]})
    luogo = id_di("locations", "Iberia")
    for pagina in ("/locations", f"/locations/{luogo}"):
        testo = leggi(client.get(pagina))
        assert "Rhodes Island" in testo and "Cacciatori Abissali" in testo and "ontrolla" not in testo
    assert spuntati(leggi(client.get(f"/locations/{luogo}/edita")), "fazioni") == {mondo["rhodes"], mondo["abissali"]}
    assert "Iberia" in leggi(client.get(f"/fazioni/{mondo['rhodes']}"))
    client.post(f"/locations/{luogo}/edita", data={"nome": "Iberia", "fazioni": ["abc", "9" * 30, "999", mondo["abissali"]]})
    assert [f["nome"] for f in db.get_location_full(luogo)["fazioni"]] == ["Cacciatori Abissali"]
    client.post(f"/locations/{luogo}/edita", data={"nome": "Iberia"})
    assert db.get_location_full(luogo)["fazioni"] == []


def test_fazioni_di_un_soggetto(client, mondo):
    scheda = f"/soggetti/{mondo['skadi']}"
    client.post(scheda, data={"nome": "Skadi", "fazioni": [mondo["rhodes"], mondo["abissali"]]})
    pagina = leggi(client.get(scheda))
    assert spuntati(pagina, "fazioni") == {mondo["rhodes"], mondo["abissali"]} and "Location attuale" not in pagina
    assert "Cacciatori Abissali · Rhodes Island" in leggi(client.get("/soggetti"))
    assert "Skadi" in leggi(client.get(f"/fazioni/{mondo['abissali']}"))
    client.post("/soggetti/nuovo", data={"nome": "Gladiia", "fazioni": [mondo["abissali"]]})
    assert "Gladiia" in leggi(client.get(f"/fazioni/{mondo['abissali']}"))


def test_incarichi_con_soggetti_ed_episodi(client, mondo):
    client.post("/quest/nuova", data={"nome": "La marea", "soggetti": [mondo["skadi"]], "episodi": [mondo["uno"], mondo["due"]]})
    quest = id_di("quest", "La marea")
    pagina = leggi(client.get(f"/quest/{quest}"))
    assert "Skadi" in pagina and "Amiya" not in pagina and "Episodio 1: La baia" in pagina and "Collega personaggio" not in pagina
    assert "Episodio 1, Episodio 2" in leggi(client.get("/quest"))
    assert "La marea" in leggi(client.get(f"/soggetti/{mondo['skadi']}"))
    assert "La marea" not in leggi(client.get(f"/soggetti/{mondo['amiya']}"))
    assert "La marea" in leggi(client.get(f"/eventi?vista=episodi&aperto={mondo['uno']}"))
    modulo = leggi(client.get(f"/quest/{quest}/edita"))
    assert spuntati(modulo, "soggetti") == {mondo["skadi"]} and spuntati(modulo, "episodi") == {mondo["uno"], mondo["due"]}
    client.post(f"/quest/{quest}/edita", data={"nome": "La marea", "soggetti": [mondo["amiya"]], "episodi": [mondo["due"]]})
    q = db.get_quest_full(quest)
    assert [p["nome"] for p in q["soggetti"]] == ["Amiya"] and [e["numero"] for e in q["episodi"]] == [2]
    # episodi e soggetti si eliminano senza trascinare l'incarico, e l'incarico senza blocchi
    client.post(f"/episodi/{mondo['due']}/elimina")
    client.post(f"/soggetti/{mondo['amiya']}/elimina")
    q = db.get_quest_full(quest)
    assert q["soggetti"] == [] and q["episodi"] == []
    client.post(f"/quest/{quest}/elimina")
    assert db.get_quest_full(quest) is None


def test_cio_che_e_nascosto_non_si_vede_dai_collegamenti(client, mondo, monkeypatch):
    luogo = db.upsert_location("Covo segreto")
    db.imposta_collegati("locations_fazioni", luogo, [mondo["rhodes"]])
    db.upsert_npc("La spia", fazione_id=mondo["rhodes"], location_attuale_id=luogo)
    quest = db.upsert_quest("Incarico segreto", location_id=luogo)
    db.imposta_collegati("quest_pg", quest, [mondo["skadi"]])
    db.imposta_collegati("quest_episodi", quest, [mondo["uno"]])
    db.set_location_visibile(luogo, True)
    pagine = [f"/fazioni/{mondo['rhodes']}", f"/locations/{luogo}", f"/soggetti/{mondo['skadi']}", f"/eventi?vista=episodi&aperto={mondo['uno']}"]
    tutto = "".join(leggi(client.get(p)) for p in pagine)
    assert "La spia" in tutto and tutto.count("Incarico segreto") >= 3
    monkeypatch.setattr(registro, "modalita_giocatrice_attiva", True)
    tutto = "".join(leggi(client.get(p)) for p in pagine)
    assert "La spia" not in tutto and "Incarico segreto" not in tutto and "Covo segreto" in tutto
    db.set_location_visibile(luogo, False)
    assert "Covo segreto" not in leggi(client.get(pagine[0]))


def test_una_fazione_collegata_non_si_elimina(client, mondo):
    db.imposta_collegati("pg_fazioni", mondo["skadi"], [mondo["rhodes"]])
    db.imposta_collegati("locations_fazioni", db.upsert_location("Iberia"), [mondo["rhodes"]])
    messaggio = leggi(client.post(f"/fazioni/{mondo['rhodes']}/elimina", follow_redirects=True))
    assert "1 luogo e 1 soggetto" in messaggio and db.get_fazione_full(mondo["rhodes"])


def test_i_legami_di_prima_non_bloccano(client, mondo):
    """Nessuna pagina li mostra più: se impedissero di eliminare non ci sarebbe rimedio."""
    luogo, npc, quest = db.upsert_location("Porto"), db.upsert_npc("Irene"), db.upsert_quest("Vecchio incarico")
    db._scrivi("INSERT INTO quest_npc (quest_id, npc_id) VALUES (?, ?)", (quest, npc))
    db._scrivi("INSERT INTO quest_npc (quest_id, npc_id) VALUES (?, ?)", (db.upsert_quest("Altro"), npc))
    db.aggiorna_pg(mondo["skadi"], location_attuale_id=luogo)
    client.post(f"/quest/{quest}/elimina")
    client.post(f"/npc/{npc}/elimina")
    client.post(f"/locations/{luogo}/elimina")
    assert db.get_quest_full(quest) is None and db.get_npc_full(npc) is None and db.get_location_full(luogo) is None


def test_la_fazione_controllante_diventa_presente(database):
    fazione = db.upsert_fazione("Inquisizione")
    luogo = db.upsert_location("Iberia", fazione_controllante_id=fazione)
    db.applica_schema()
    assert [f["nome"] for f in db.get_location_full(luogo)["fazioni"]] == ["Inquisizione"]
    db.imposta_collegati("locations_fazioni", luogo, [])
    db.applica_schema()                                 # tolta a mano, al riavvio non torna
    assert db.get_location_full(luogo)["fazioni"] == []


def test_campi_tolti_ma_non_cancellati(client, mondo):
    npc = db.upsert_npc("Irene", ruolo="Inquisitrice")
    db.upsert_fazione("Rhodes Island", nome_popolare="I medici")
    pagine = ["/npc", "/npc/nuovo", f"/npc/{npc}", f"/npc/{npc}/edita", "/fazioni", "/fazioni/nuova",
              f"/fazioni/{mondo['rhodes']}", f"/fazioni/{mondo['rhodes']}/edita"]
    for pagina in pagine:
        testo = leggi(client.get(pagina)).lower()
        assert not any(p in testo for p in ("ruolo", "inquisitrice", "popolare", "i medici")), pagina
    client.post(f"/npc/{npc}/edita", data={"nome": "Irene", "stato": "vivo"})
    assert db.get_npc_full(npc)["ruolo"] == "Inquisitrice"


def test_parole(client):
    pagina = leggi(client.get("/"))
    assert "Benvenuto, " in pagina and "Benvenuta" not in pagina
    for pagina in ("/", "/npc", "/quest", "/locations", "/ritrovamenti/", "/eventi"):
        visibile = re.sub(r"<script.*?</script>|<[^>]+>", " ", leggi(client.get(pagina)), flags=re.S)
        assert "giocatrice" not in visibile.lower(), pagina


@pytest.mark.parametrize("script", ["popola_iniziale.py", "crea_demo.py"])
def test_gli_script_di_esempio_funzionano(tmp_path, script):
    ambiente = {**os.environ, "CAMPAGNA_DB": str(tmp_path / "esempio.db")}
    subprocess.run([sys.executable, "db.py"], cwd=RADICE, env=ambiente, check=True, capture_output=True)
    esito = subprocess.run([sys.executable, script], cwd=RADICE, env=ambiente, capture_output=True, text=True)
    assert esito.returncode == 0, esito.stderr


def test_terminale(database, mondo, monkeypatch):
    import aggiorna_sessione as terminale
    def rispondi(*risposte):
        coda = iter(risposte)
        monkeypatch.setattr("builtins.input", lambda *_: next(coda))
    rispondi("Iberia", "", "", "", "Rhodes")
    terminale.azione_location()
    assert [f["nome"] for f in db.get_location_full(id_di("locations", "Iberia"))["fazioni"]] == ["Rhodes Island"]
    rispondi("La marea", "", "", "", "", "", "1")
    terminale.azione_quest()
    rispondi("marea", "Skadi")
    terminale.azione_link_soggetto_quest()
    quest = db.get_quest_full(id_di("quest", "La marea"))
    assert [p["nome"] for p in quest["soggetti"]] == ["Skadi"] and [e["numero"] for e in quest["episodi"]] == [1]
    rispondi("2", *[""] * 7, "Abissali")
    terminale.azione_pg_stato()
    assert [f["nome"] for f in db.get_collegati("pg_fazioni")[mondo["skadi"]]] == ["Cacciatori Abissali"]
    rispondi("Irene", *[""] * 5)
    terminale.azione_npc()
    rispondi("Egir", *[""] * 4)
    terminale.azione_fazione()
