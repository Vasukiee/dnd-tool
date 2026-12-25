"""Registro e fascicoli dei ritrovamenti: cosa si vede, chi può scrivere, cosa non esce mai."""
import io
import os
import re
import sqlite3

import pytest

import app as registro
import db
import fascicoli
import indagini_db as idb
import ritrovamenti_db as rdb

PNG = b"\x89PNG\r\n\x1a\n" + b"foto"
CANARINO = "CANARINO"


def leggi(risposta):
    return risposta.get_data(as_text=True)


@pytest.fixture
def evento(database):
    episodio = db.add_episodio(1, "La baia")
    db.upsert_location("Molo")
    db.add_evento(3, "Sbarco", location_id=db.get_location_by_nome("Molo")["id"], episodio_id=episodio)
    return db.get_all_eventi()[0]["id"]


@pytest.fixture
def giocatrice(monkeypatch):
    return lambda si=True: monkeypatch.setattr(registro, "modalita_giocatrice_attiva", si)


def modulo(evento, **campi):
    return {"nome": "Bussola", "evento_id": evento, "visibile_giocatrice": "1", **campi}


def crea(client, evento, **campi):
    risposta = client.post("/ritrovamenti/scheda", data=modulo(evento, **campi), content_type="multipart/form-data")
    assert risposta.status_code == 200, leggi(risposta)
    return int(risposta.json["vai"].rsplit("/", 1)[1])


def riscrivi(client, id_, evento, versione=None, **campi):
    versione = versione or rdb.versione(rdb.get_scheda(id_))
    return client.post(f"/ritrovamenti/{id_}/scheda", data=modulo(evento, versione=versione, **campi))


def test_dal_modulo_al_fascicolo(client, evento):
    id_ = crea(client, evento, classe="Contenuto", descrizione_breve="Non indica il nord.", didascalia="Reperto",
               fascicolo="## Descrizione\r\nOttone ||maledetto||.", foto=(io.BytesIO(PNG), "a.png"))
    elenco, pagina = leggi(client.get("/ritrovamenti/")), leggi(client.get(f"/ritrovamenti/{id_}"))
    for testo in ("Bussola", "Non indica il nord.", "Episodio 1, sessione 3", "Molo", f"RIT-{id_:03d}"):
        assert testo in elenco
    assert "Contenuto" not in elenco and "Ottone" not in elenco         # quelli si leggono solo aprendolo
    for testo in ("Bussola", "Contenuto", "Reperto", "<h2>Descrizione</h2>", "maledetto", "Riservato", "Molo"):
        assert testo in pagina
    assert client.get(f"/ritrovamenti/{id_}/foto").data == PNG
    assert "\r" not in rdb.get_scheda(id_)["fascicolo"]


def test_modifica_e_foto(client, evento):
    id_ = crea(client, evento, foto=(io.BytesIO(PNG), "a.png"))
    riscrivi(client, id_, evento, nome="Sestante")
    scheda = rdb.get_scheda(id_)
    assert scheda["nome"] == "Sestante" and scheda["immagine_id"]       # senza un file nuovo la foto resta
    idb.elimina_indagine(idb.crea_indagine("Altra"))                    # pulisce le immagini orfane
    assert client.get(f"/ritrovamenti/{id_}/foto").status_code == 200
    riscrivi(client, id_, evento, togli_foto="1")
    assert rdb.get_scheda(id_)["immagine_id"] is None
    assert db._leggi("SELECT * FROM immagini") == []


def test_eliminare_porta_via_la_foto(client, evento):
    id_ = crea(client, evento, foto=(io.BytesIO(PNG), "a.png"))
    assert client.post(f"/ritrovamenti/{id_}/elimina", data={"da": "registro"}).headers["Location"].endswith("/ritrovamenti/")
    assert db.get_all_ritrovamenti() == [] and db._leggi("SELECT * FROM immagini") == []


@pytest.mark.parametrize("campi, messaggio", [
    ({"nome": "  "}, "Serve il nome"), ({"nome": "||||"}, "Serve il nome"),
    ({"evento_id": "999"}, "Scegli l'evento"), ({"evento_id": "abc"}, "Scegli l'evento"),
    ({"evento_id": "9" * 30}, ""), ({"foto": (io.BytesIO(b"testo"), "a.png")}, "non è un'immagine"),
])
def test_errori_dell_editor(client, evento, campi, messaggio):
    risposta = client.post("/ritrovamenti/scheda", data=modulo(evento, **campi), content_type="multipart/form-data")
    assert risposta.status_code in (400, 404) and messaggio in risposta.json["errore"]
    assert db.get_all_ritrovamenti() == [] and db._leggi("SELECT * FROM immagini") == []


def test_editor_senza_eventi(client):
    assert "Prima serve un evento" in leggi(client.get("/ritrovamenti/scheda"))


def test_evento_senza_episodio_ne_luogo(client, database):
    db.add_evento(9, "Prologo")
    id_ = crea(client, db.get_all_eventi()[0]["id"])
    pagina = leggi(client.get(f"/ritrovamenti/{id_}"))
    assert "Sessione 9" in pagina and "Non registrato" in pagina and "In analisi" in pagina and "None" not in pagina


def test_il_modulo_breve_non_tocca_il_fascicolo(client, evento):
    id_ = crea(client, evento, fascicolo="Lungo", classe="Contenuto", foto=(io.BytesIO(PNG), "a.png"))
    client.post(f"/ritrovamenti/{id_}/modifica", data={"nome": "Sestante", "evento_id": evento})
    s = rdb.get_scheda(id_)
    assert (s["nome"], s["fascicolo"], s["classe"], s["visibile_giocatrice"]) == ("Sestante", "Lungo", "Contenuto", 1)
    assert s["immagine_id"]


def test_dalla_cronaca_nasce_nascosto(client, evento, giocatrice):
    client.post("/ritrovamenti/nuovo", data={"nome": "Chiave", "evento_id": evento})
    assert "Nascosto ai giocatori" in leggi(client.get("/eventi"))
    giocatrice()
    assert "Chiave" not in leggi(client.get("/eventi"))
    assert db.get_stats_riepilogo(solo_visibili=True)["ritrovamenti_totali"] == 0
    giocatrice(False)
    client.post(f"/ritrovamenti/{db.get_all_ritrovamenti()[0]['id']}/visibile", data={"visibile": "1"})
    giocatrice()
    assert "Chiave" in leggi(client.get("/eventi")) and "Chiave" in leggi(client.get("/ritrovamenti/"))


def test_svela(client, evento, giocatrice):
    id_ = crea(client, evento, fascicolo="||uno|| e ||due||")
    versione = fascicoli.versione("||uno|| e ||due||")
    assert f'data-versione="{versione}"' in leggi(client.get(f"/ritrovamenti/{id_}"))
    dati = {"campo": "fascicolo", "indice": 1, "versione": versione}
    assert client.post(f"/ritrovamenti/{id_}/svela", json=dati).status_code == 200
    assert rdb.get_scheda(id_)["fascicolo"] == "||uno|| e due"
    # da un'altra scheda, rimasta indietro
    assert client.post(f"/ritrovamenti/{id_}/svela", json={**dati, "indice": 0}).status_code == 409
    for storto in ({}, [], {**dati, "campo": "id"}, {**dati, "indice": "0"}, {**dati, "indice": True}):
        assert client.post(f"/ritrovamenti/{id_}/svela", json=storto).status_code == 400
    assert client.post("/ritrovamenti/999/svela", json=dati).status_code == 404
    giocatrice()
    pagina = leggi(client.get(f"/ritrovamenti/{id_}"))
    assert "due" in pagina and ">uno<" not in pagina


def test_anteprima(client, evento):
    corpo = {c: f"||{CANARINO}||" for c in fascicoli.CAMPI} | {"evento_id": str(evento), "con_foto": True}
    viste = client.post("/ritrovamenti/anteprima", json=corpo).json
    assert viste["master"].count(CANARINO) == 5 and CANARINO not in viste["giocatrice"]
    assert "data-foto" in viste["master"] and "data-campo" not in viste["master"]
    assert client.post("/ritrovamenti/anteprima", json={"nome": 3}).status_code == 400


def test_pulsante_censura(client):
    risposta = client.post("/ritrovamenti/censura", json={"prima": "🧭 a ", "scelta": "b", "dopo": " c"})
    assert "".join(risposta.json["pezzi"]) == "🧭 a ||b|| c"


# --- Nulla esce in vista giocatori ---

def test_nessun_segreto_in_vista_giocatrice(client, evento, giocatrice):
    """Un segreto diverso in ogni campo, un oggetto visibile e uno nascosto, e si prova ogni rotta dell'app."""
    segreti = {c: f"visto ||{CANARINO}-{c}||" for c in fascicoli.CAMPI}
    visibile = crea(client, evento, **segreti, foto=(io.BytesIO(PNG + b"1"), "a.png"))
    nascosto = crea(client, evento, **{c: f"{CANARINO}-nascosto-{c}" for c in fascicoli.CAMPI}, visibile_giocatrice="",
                    foto=(io.BytesIO(PNG + CANARINO.encode()), "a.png"))
    prima = db.get_all_ritrovamenti()
    giocatrice()
    anonima = registro.app.test_client()
    provate = 0
    for regola in registro.app.url_map.iter_rules():
        if regola.endpoint == "static" or "sblocca" in regola.endpoint or "toggle" in regola.endpoint:
            continue
        # le scritture fuori dai ritrovamenti cambierebbero gli altri dati
        metodi = regola.methods & {"GET", "POST"} if regola.endpoint.startswith("ritrovamenti.") else regola.methods & {"GET"}
        for valore in {visibile, nascosto}:
            for argomenti in [{a: valore for a in regola.arguments}]:
                indirizzo = regola.rule
                for a, v in argomenti.items():
                    indirizzo = re.sub(rf"<(?:\w+:)?{a}>", str(v), indirizzo)
                for metodo in metodi:
                    for extra in ({}, {"json": {**segreti, "campo": "fascicolo", "indice": 0, "versione": "x"}}):
                        if metodo == "GET" and extra:
                            continue
                        risposta = anonima.open(indirizzo, method=metodo, **extra)
                        provate += 1
                        assert CANARINO.encode() not in risposta.data, (metodo, indirizzo)
                        assert CANARINO not in str(risposta.headers), (metodo, indirizzo)
                        with anonima.session_transaction() as sessione:
                            assert CANARINO not in repr(dict(sessione)), (metodo, indirizzo)
    assert provate > 40
    assert db.get_all_ritrovamenti() == prima
    pagina = leggi(anonima.get(f"/ritrovamenti/{visibile}"))
    assert "visto" in pagina and "█" in pagina and "data-versione" not in pagina and "Modifica" not in pagina
    assert anonima.get(f"/ritrovamenti/{visibile}/foto").status_code == 200


def test_nascosto_e_inesistente_sono_uguali(client, evento, giocatrice):
    nascosto = crea(client, evento, visibile_giocatrice="", foto=(io.BytesIO(PNG), "a.png"))
    giocatrice()
    for coda in ("", "/foto", "/scheda"):
        risposte = [registro.app.test_client().get(f"/ritrovamenti/{i}{coda}") for i in (nascosto, 999)]
        assert len({(r.status_code, r.data, r.headers.get("Location")) for r in risposte}) == 1, coda


def test_le_foto_non_si_aprono_dalle_indagini(client, evento, ind):
    id_ = crea(client, evento, visibile_giocatrice="", foto=(io.BytesIO(PNG), "a.png"))
    immagine = rdb.get_scheda(id_)["immagine_id"]
    assert client.get(f"/indagini/immagini/{immagine}").status_code == 404
    idb.imposta_immagine_nodo(idb.crea_nodo(ind, "prova", "Calice"), PNG)       # la stessa, usata anche lì
    assert client.get(f"/indagini/immagini/{immagine}").status_code == 200


def test_un_evento_non_svela_i_ritrovamenti_nascosti(client, evento, giocatrice):
    crea(client, evento, visibile_giocatrice="")
    db.add_evento(4, "Senza ritrovamenti")
    giocatrice()
    messaggi = {leggi(client.post(f"/eventi/{e['id']}/elimina", follow_redirects=True)).split('class="flash"')[1].split("</div>")[0]
                for e in db.get_all_eventi()}
    assert len(messaggi) == 1 and len(db.get_all_eventi()) == 2


def test_le_pagine_non_restano_in_memoria(client, evento):
    id_ = crea(client, evento)
    for pagina in ("/ritrovamenti/", f"/ritrovamenti/{id_}", f"/ritrovamenti/{id_}/scheda", "/eventi"):
        assert client.get(pagina).headers["Cache-Control"] == "no-store"


def test_lo_sblocco_non_si_falsifica(client, giocatrice):
    """La chiave di prima era scritta nel codice: chi la conosce non deve poter entrare."""
    from flask.sessions import SecureCookieSessionInterface
    giocatrice()
    chiave = registro.app.secret_key
    assert len(chiave) >= 32
    registro.app.secret_key = "campagna-locale-non-serve-sicurezza-vera"
    falso = SecureCookieSessionInterface().get_signing_serializer(registro.app).dumps({"sbloccato": True})
    registro.app.secret_key = chiave
    intruso = registro.app.test_client()
    intruso.set_cookie("session", falso)
    intruso.post("/toggle-modalita-giocatrice", data={"sbloccato_tab": "1"})
    assert registro.modalita_giocatrice_attiva is True


def test_la_chiave_resta_la_stessa(database):
    assert db.chiave_segreta() == db.chiave_segreta()
    percorso = os.path.join(os.path.dirname(db.DB_PATH), "chiave_segreta")
    open(percorso, "w").close()                 # un avvio interrotto a metà
    assert len(db.chiave_segreta()) >= 32


def test_un_editor_rimasto_indietro_non_sovrascrive(client, evento):
    id_ = crea(client, evento, fascicolo="||oro||")
    aperta = re.search(r'name="versione" value="(\w+)"', leggi(client.get(f"/ritrovamenti/{id_}/scheda")))[1]
    client.post(f"/ritrovamenti/{id_}/visibile", data={"visibile": "0"})
    risposta = riscrivi(client, id_, evento, aperta, fascicolo="||oro||", classe="Nuova")
    assert risposta.status_code == 409 and "è cambiato" in risposta.json["errore"]
    assert rdb.get_scheda(id_)["visibile_giocatrice"] == 0
    assert client.post(f"/ritrovamenti/{id_}/scheda", data=modulo(evento)).status_code == 409
    assert riscrivi(client, id_, evento, classe="Nuova").status_code == 200


# --- Database di prima ---

def test_conversione(tmp_path, monkeypatch):
    percorso = tmp_path / "vecchio.db"
    conn = sqlite3.connect(percorso)
    conn.executescript("""
        CREATE TABLE eventi (id INTEGER PRIMARY KEY AUTOINCREMENT, sessione INTEGER NOT NULL, riassunto TEXT NOT NULL,
                             conseguenze_attive TEXT, location_id INTEGER, data_inserimento TEXT);
        CREATE TABLE ritrovamenti (id INTEGER PRIMARY KEY AUTOINCREMENT, nome TEXT NOT NULL,
                                   evento_id INTEGER NOT NULL REFERENCES eventi(id));
        CREATE TABLE fatti_accertati (id INTEGER PRIMARY KEY AUTOINCREMENT, descrizione TEXT NOT NULL, sessione INTEGER,
                                      rilevanza TEXT DEFAULT 'media', note TEXT);
        INSERT INTO eventi (sessione, riassunto) VALUES (1, 'Sbarco');
        INSERT INTO ritrovamenti (nome, evento_id) VALUES ('Bussola', 1);
        INSERT INTO fatti_accertati (descrizione) VALUES ('Il faro è spento');""")
    conn.close()
    monkeypatch.setattr(db, "DB_PATH", str(percorso))
    db.applica_schema()
    assert fascicoli.per_vista(rdb.get_scheda(1), True)["titolo"] == "Bussola"      # era già in cronaca
    db.add_ritrovamento("Chiave", 1)
    rdb.mostra(1, False)
    db.applica_schema()                                                             # al riavvio non cambia nulla
    assert [r["visibile_giocatrice"] for r in db.get_all_ritrovamenti()] == [0, 0]
    assert len(db._leggi("SELECT * FROM fatti_accertati")) == 1


def test_conversione_interrotta(tmp_path, monkeypatch):
    """O tutto o niente: altrimenti i ritrovamenti di prima resterebbero nascosti."""
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "vecchio.db"))
    conn = db.get_connection()
    conn.executescript("""CREATE TABLE ritrovamenti (id INTEGER PRIMARY KEY AUTOINCREMENT, nome TEXT NOT NULL, evento_id INTEGER NOT NULL);
                          CREATE TABLE eventi (id INTEGER PRIMARY KEY AUTOINCREMENT, sessione INTEGER NOT NULL, riassunto TEXT NOT NULL,
                                               location_id INTEGER);
                          INSERT INTO eventi (sessione, riassunto) VALUES (1, 'Sbarco');
                          INSERT INTO ritrovamenti (nome, evento_id) VALUES ('Bussola', 1);""")
    conn.close()
    colonne = db._COLONNE_AGGIUNTE
    monkeypatch.setattr(db, "_COLONNE_AGGIUNTE", [*colonne, ("nodi", "rotta", "NON SQL (")])
    with pytest.raises(sqlite3.Error):
        db.applica_schema()
    monkeypatch.setattr(db, "_COLONNE_AGGIUNTE", colonne)
    db.applica_schema()
    assert db.get_all_ritrovamenti()[0]["visibile_giocatrice"] == 1
