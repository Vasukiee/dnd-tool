import json

import pytest

import app as registro
import indagini_db as idb
import indagini_scene_db as sdb

PNG = b"\x89PNG\r\n\x1a\n" + b"contenuto"
SEGRETO = "SEGRETISSIMO"


class Serata:
    """Studio: cassetto → prova a; vetrina → prova b (si apre con a); leva →
    azione segreta che chiude il quesito q2; tappeto senza esami; botola che
    compare solo quando b è disponibile; nebbia non esaminabile davanti a tutto.
    a + b risolvono q → esito."""

    def __init__(self, client, ind):
        self.client, self.ind = client, ind
        nodo = lambda tipo, nome: idb.crea_nodo(ind, tipo, nome)
        self.a, self.b = nodo("prova", "Lama"), nodo("prova", f"Lettera {SEGRETO}")
        self.leva = nodo("azione", f"Leva {SEGRETO}")
        self.q, self.q2 = nodo("quesito", "Come?"), nodo("quesito", "Quando?")
        self.fine = nodo("esito", f"Fine {SEGRETO}")
        idb.aggiorna_nodo(self.leva, segreta=True, testo=SEGRETO)
        for q in (self.q, self.q2):
            idb.aggiorna_combinazione(idb.crea_combinazione(q), prove=[self.a, self.b], testo=f"Ecco {SEGRETO}")
        c = next(iter(idb.get_grafo(ind)["combinazioni"]))
        idb.collega(ind, self.b, "apre", da_nodo=self.a)
        idb.collega(ind, self.q2, "blocca", da_nodo=self.leva)
        idb.collega(ind, self.fine, "apre", da_combinazione=c)
        self.studio, self.cantina = sdb.crea_scena(ind, f"Studio {SEGRETO}"), sdb.crea_scena(ind, "Cantina")
        self.cassetto, self.vetrina = self.oggetto(self.a, nome="Cassetto"), self.oggetto(self.b, nome="Vetrina")
        self.o_leva, self.tappeto = self.oggetto(self.leva, nome="Leva"), self.oggetto(None, nome="Tappeto")
        self.botola = self.oggetto(self.b, compare="disponibile")
        self.nebbia = self.oggetto(None, esaminabile=False)
        self.altrove = self.oggetto(self.a, scena=self.cantina)
        self.id = idb.crea_partita(ind, "Giovedì")

    def oggetto(self, nodo, scena=None, **campi):
        o = sdb.crea_oggetto(scena or self.studio, PNG, 0.5, 0.5, 0.1, 0.1)
        sdb.aggiorna_oggetto(o, **campi)
        if nodo:
            e = sdb.crea_esame(o)
            sdb.aggiorna_esame(e, nodo_id=nodo, richiesta=SEGRETO, nota=SEGRETO)
        return o

    def esami(self, oggetto):
        return next(o for x in sdb.get_scene(self.ind) for o in x["oggetti"] if o["id"] == oggetto)["esami"]

    def concedi(self, oggetto, codice=200):
        """Il gruppo clicca l'oggetto dalla live, la Master concede il suo primo esame."""
        self.live("clic", oggetti=[oggetto])
        r = self.client.post(f"/indagini/partite/{self.id}/concedi", json={"esame_id": self.esami(oggetto)[0]["id"]})
        assert r.status_code == codice
        return self.live()

    def regia(self, azione=None, **corpo):
        base = f"/indagini/partite/{self.id}/"
        r = self.client.post(base + azione, json=corpo) if azione else self.client.get(base + "stato")
        return r.get_json()

    def live(self, azione=None, **corpo):
        r = self.client.post("/indagini/live/" + azione, json=corpo) if azione else self.client.get("/indagini/live/stato")
        assert r.status_code == 200
        return r.get_json()

    def stato(self, nodo):
        return self.regia()["stati"][str(nodo)]


@pytest.fixture
def s(client, ind):
    return Serata(client, ind)


# --- accesso ---

def test_la_live_si_apre_anche_in_vista_giocatrice(client, s, monkeypatch):
    monkeypatch.setattr(registro, "modalita_giocatrice_attiva", True)
    assert client.get("/indagini/live").status_code == 200
    s.live("vista", vista="scena")
    assert s.live("clic", oggetti=[s.cassetto])["scheda"]["titolo"] == "Cassetto"
    assert client.get("/indagini/immagini/1").status_code == 200
    assert client.get(f"/indagini/{s.ind}/scene").status_code == 302
    assert client.get(f"/indagini/{s.ind}/scene/dati").status_code == 403
    for azione in ("live", "concedi", "rispondi"):
        assert client.post(f"/indagini/partite/{s.id}/{azione}", json={"vista": "sipario"}).status_code == 403


def test_live_senza_partite(client, ind):
    assert client.get("/indagini/live").status_code == 200
    r = client.post("/indagini/live/clic", json={"oggetti": [1]})
    assert r.status_code == 200 and r.get_json()["vista"] == "sipario"


# --- segreti ---

def test_nessun_segreto_nella_live(client, s):
    """In ogni inquadratura, dopo ogni mossa che non svela nulla di segreto."""
    def controlla():
        for vista in ("sipario", "scena", "tabellone"):
            s.live("vista", vista=vista)
            assert SEGRETO not in json.dumps(s.live())
            assert SEGRETO not in client.get("/indagini/live").get_data(as_text=True)
    controlla()
    s.regia("clic", oggetti=[s.vetrina])
    controlla()
    s.live("vista", vista="scena")
    s.concedi(s.vetrina, codice=409)                # non disponibile
    controlla()
    s.live("vista", vista="scena")
    s.concedi(s.o_leva)                             # azione segreta
    assert s.stato(s.leva) == "completato"
    controlla()
    s.live("vista", vista="scena")
    s.concedi(s.cassetto)
    controlla()


# --- esami ---

def test_ogni_oggetto_si_apre_allo_stesso_modo(s):
    s.live("vista", vista="scena")
    schede = [s.live("clic", oggetti=[o])["scheda"] for o in (s.cassetto, s.tappeto, s.vetrina)]
    assert [x["titolo"] for x in schede] == ["Cassetto", "Tappeto", "Vetrina"]
    assert len({tuple(x) for x in schede}) == 1 and {x["tipo"] for x in schede} == {"oggetto"}
    assert idb.get_mosse(s.id) == []                         # cliccare non dà mai una prova


def test_la_nebbia_non_copre_e_non_si_apre(s):
    s.live("vista", vista="scena")
    assert s.live("clic", oggetti=[s.nebbia, s.cassetto])["scheda"]["titolo"] == "Cassetto"
    s.live("chiudi")
    assert s.live("clic", oggetti=[s.nebbia])["scheda"] is None
    assert "nulla da esaminare" in s.regia()["live"]["nota"]["testo"]


def test_concedere_un_esame(s):
    sdb.aggiorna_esame(s.esami(s.cassetto)[0]["id"], risultato="Sotto il doppio fondo c'è una lama.")
    s.live("vista", vista="scena")
    v = s.concedi(s.cassetto)
    assert v["scheda"]["testo"] == "Sotto il doppio fondo c'è una lama." and s.stato(s.a) == "completato"
    assert s.live("chiudi")["scheda"]["titolo"] == "Lama"
    assert s.live("chiudi")["scheda"]["titolo"] == "Cassetto"      # si può continuare a esaminarlo
    assert s.live("chiudi")["scheda"] is None
    mosse = len(idb.get_mosse(s.id))
    s.concedi(s.cassetto, codice=409)                        # già trovata
    assert len(idb.get_mosse(s.id)) == mosse


def test_guardare_nel_posto_sbagliato(client, s):
    s.live("vista", vista="scena")
    url = f"/indagini/partite/{s.id}/rispondi"
    assert client.post(url, json={}).status_code == 409      # nessun oggetto aperto
    s.live("clic", oggetti=[s.cassetto])
    s.regia("rispondi")
    assert s.live()["scheda"]["testo"] == "Non trovate nulla di utile."
    s.regia("rispondi", testo="  La serratura è graffiata.  ")
    assert s.live()["scheda"]["testo"] == "La serratura è graffiata."
    assert client.post(url, json={"testo": 3}).status_code == 400
    assert [mo["tipo"] for mo in idb.get_mosse(s.id)] == ["esame", "esame"]      # due azioni, nessuna prova
    assert s.live("chiudi")["scheda"]["tipo"] == "oggetto"


def test_esame_che_non_da_prove(client, s):
    e = sdb.crea_esame(s.tappeto)
    sdb.aggiorna_esame(e, risultato="Solo polvere.")
    s.live("vista", vista="scena")
    assert s.concedi(s.tappeto)["scheda"]["testo"] == "Solo polvere."
    assert s.regia()["azioni"] == 1 and s.regia()["ultima_mossa"]["testo"] == "Esame: Tappeto"
    altra = sdb.crea_esame(sdb.crea_oggetto(sdb.crea_scena(idb.crea_indagine("Altra"), "X"), PNG, .5, .5, .1, .1))
    assert client.post(f"/indagini/partite/{s.id}/concedi", json={"esame_id": altra}).status_code == 404


def test_si_esamina_solo_cio_che_e_inquadrato(s):
    s.live("clic", oggetti=[s.cassetto])                     # sipario
    s.live("vista", vista="scena")
    s.live("clic", oggetti=[s.altrove, s.botola])            # altra scena, oggetto non comparso
    assert s.regia()["live"]["esame"] is None
    assert s.regia("clic", oggetti=[s.altrove])["live"]["esame"] == s.altrove    # la regia può prepararsi
    assert s.live()["scheda"] is None


def test_oggetto_che_compare(s):
    s.live("vista", vista="scena")
    ids = lambda v: [o["id"] for o in v["scena"]["oggetti"]]
    assert s.botola not in ids(s.live())
    assert s.botola in ids(s.concedi(s.cassetto))


# --- scadenze ---

def test_la_vetrina_sparisce(s):
    sdb.aggiorna_oggetto(s.vetrina, scadenza=2)
    s.concedi(s.cassetto)                                    # prima che la scena sia in onda dalla live
    s.regia("annulla", mossa_id=s.regia()["ultima_mossa"]["id"])
    s.live("vista", vista="scena")
    restano = lambda: s.regia()["restano"]["oggetti"].get(str(s.vetrina))
    ids = lambda: [o["id"] for o in s.live()["scena"]["oggetti"]]
    assert restano() == 2
    for _ in range(3):                                       # prenderla e rimetterla non conta
        s.live("clic", oggetti=[s.vetrina])
        s.live("chiudi")
    assert restano() == 2
    s.live("clic", oggetti=[s.tappeto])
    s.regia("rispondi")
    assert restano() == 1 and s.vetrina in ids()
    r = s.regia("rispondi", testo="Niente.")
    assert restano() is None and r["scaduti"] == [s.vetrina] and s.vetrina not in ids()
    s.regia("annulla", mossa_id=r["ultima_mossa"]["id"])
    assert restano() == 1 and s.vetrina in ids()


def test_il_conto_aspetta_che_la_scena_vada_in_onda(s):
    sdb.aggiorna_oggetto(s.altrove, scadenza=1)
    s.live("vista", vista="scena")
    s.live("clic", oggetti=[s.tappeto])
    s.regia("rispondi")
    assert s.regia()["scaduti"] == [] and s.regia()["restano"]["oggetti"] == {}
    s.regia("live", vista="scena", scena_id=s.cantina)
    assert s.regia()["restano"]["oggetti"] == {str(s.altrove): 1}


def test_annullare_non_regala_tempo(s):
    """Il punto di partenza non può restare più avanti delle azioni rimaste."""
    sdb.aggiorna_oggetto(s.altrove, scadenza=1)
    s.live("vista", vista="scena")
    s.live("clic", oggetti=[s.tappeto])
    s.regia("rispondi")
    s.regia("live", vista="scena", scena_id=s.cantina)       # parte dopo la prima azione
    s.regia("annulla", mossa_id=s.regia()["ultima_mossa"]["id"])
    s.live("clic", oggetti=[s.altrove])
    s.regia("rispondi")
    assert s.regia()["scaduti"] == [s.altrove]


def test_la_regia_senza_live_conta_dal_primo_esame(s):
    sdb.aggiorna_oggetto(s.vetrina, scadenza=2)
    s.regia("clic", oggetti=[s.tappeto])
    s.regia("rispondi")
    assert s.regia()["restano"]["oggetti"] == {str(s.vetrina): 1}


# --- gioco dalla live ---

def test_partita_intera_dalla_live(s):
    s.live("vista", vista="scena")
    s.concedi(s.cassetto)
    s.concedi(s.vetrina)
    s.live("vista", vista="tabellone")
    s.live("piazza", quesito_id=s.q, spazio=0, prova_id=s.b)
    assert s.live("conferma", quesito_id=s.q)["avviso"] == 0        # spazio vuoto: nulla in onda
    assert "Riempi" in s.regia()["live"]["nota"]["testo"]
    s.live("piazza", quesito_id=s.q, spazio=1, prova_id=s.a)
    v = s.live("conferma", quesito_id=s.q)
    assert v["scheda"]["tipo"] == "deduzione" and v["scheda"]["testo"].startswith("Ecco")
    assert s.live("chiudi")["scheda"]["tipo"] == "esito"
    assert s.live("chiudi")["scheda"] is None


def test_non_regge(s, ind):
    c = idb.crea_nodo(ind, "prova", "Guanto")
    s.regia("live", vista="tabellone")
    for prova in (s.a, c):
        s.regia("mossa", tipo="completa", nodo_id=prova)
    s.regia("piazza", quesito_id=s.q, spazio=0, prova_id=s.a)
    s.regia("piazza", quesito_id=s.q, spazio=1, prova_id=c)
    assert s.regia("conferma", quesito_id=s.q)["esito"] == "non_regge"
    v = s.live()
    assert (v["avviso"], v["scheda"]) == (1, None)
    assert s.live("conferma", quesito_id=s.q)["avviso"] == 2
    assert not [mo for mo in idb.get_mosse(s.id) if mo["tipo"] == "fallito"]     # tentativi illimitati


def test_tentativi_limitati(s, ind):
    c, az = idb.crea_nodo(ind, "prova", "Guanto"), idb.crea_nodo(ind, "azione", "Il testimone scappa")
    idb.aggiorna_nodo(s.q, tentativi=2, fallimento_id=az)
    for prova in (s.a, c):
        s.regia("mossa", tipo="completa", nodo_id=prova)
    s.regia("live", vista="tabellone")
    s.regia("piazza", quesito_id=s.q, spazio=0, prova_id=s.a)
    s.regia("piazza", quesito_id=s.q, spazio=1, prova_id=c)
    r = s.regia("conferma", quesito_id=s.q)
    assert (r["esito"], r["rimasti"][str(s.q)]) == ("non_regge", 1)
    v = s.live("conferma", quesito_id=s.q)
    assert (v["avviso"], v["scheda"]["tipo"]) == (2, "chiusa")
    assert s.stato(az) == "completato" and s.stato(s.q) == "bloccato"
    ultima = s.regia()["ultima_mossa"]
    assert "Tentativo fallito" in ultima["testo"]
    s.regia("annulla", mossa_id=ultima["id"])
    assert s.regia()["rimasti"] == {str(s.q): 1} and s.stato(az) == "nascosto"


# --- quesito a fuoco ---

def fuoco(s):
    t = s.live()["tabellone"]
    return t and t["fuoco"]


def test_fuoco_dalla_live_e_dalla_regia(client, s):
    s.live("vista", vista="tabellone")
    assert s.live("fuoco", quesito_id=s.q)["tabellone"]["fuoco"] == s.q
    assert s.regia()["live"]["fuoco"] == s.q
    assert s.live("fuoco", quesito_id=None)["tabellone"]["fuoco"] is None
    s.regia("live", vista="scena")
    assert s.regia("live", fuoco=s.q)["live"]["vista"] == "tabellone"      # dalla regia porta sulla lavagna
    assert fuoco(s) == s.q
    s.regia("live", vista="sipario")
    s.regia("live", vista="tabellone")
    assert fuoco(s) is None                                                 # cambiare vista lo chiude
    url = f"/indagini/partite/{s.id}/live"
    assert [client.post(url, json={"fuoco": x}).status_code for x in (s.a, 999, "x")] == [409, 404, 400]


def test_piazzare_dalla_regia_mette_a_fuoco(s):
    s.regia("live", vista="tabellone")
    s.regia("mossa", tipo="completa", nodo_id=s.a)
    s.regia("piazza", quesito_id=s.q, spazio=0, prova_id=s.a)
    assert fuoco(s) == s.q
    s.regia("live", fuoco=None)
    s.regia("piazza", quesito_id=s.q, spazio=0, prova_id=None)              # togliere non riapre
    assert fuoco(s) is None


# --- cosa va in onda ---

def test_la_regia_sceglie_cosa_mostrare(s):
    assert s.live()["vista"] == "sipario"
    assert s.regia("live", vista="scena", scena_id=s.cantina)["live"]["scena_id"] == s.cantina
    assert s.live()["scena"]["id"] == s.cantina
    s.regia("live", vista="tabellone")
    s.live("vista", vista="scena")                           # torna alla stessa scena
    assert s.live()["scena"]["id"] == s.cantina
    sdb.elimina_scena(s.cantina)
    assert s.live()["scena"]["id"] == s.studio
    sdb.elimina_scena(s.studio)
    assert s.live()["vista"] == s.regia()["live"]["vista"] == "sipario"


def test_comandi_live_rifiutati(client, s):
    url = f"/indagini/partite/{s.id}/live"
    altra = sdb.crea_scena(idb.crea_indagine("Altra"), "X")
    for corpo, codice in (({"vista": "boh"}, 400), ({"vista": []}, 400), ({}, 400),
                          ({"vista": "scena", "scena_id": altra}, 404), ({"mostra": s.a}, 409),
                          ({"mostra": 999}, 404), ({"mostra": "x"}, 400)):
        assert client.post(url, json=corpo).status_code == codice, corpo


def test_a_sipario_chiuso_niente_schede_in_arretrato(s):
    s.regia("mossa", tipo="completa", nodo_id=s.a)
    s.regia("live", vista="scena")
    assert s.live()["scheda"] is None
    s.regia("live", mostra=s.a)
    assert s.live()["scheda"]["titolo"] == "Lama"
    assert s.regia()["live"]["schede"] == 1
    s.regia("live", chiudi=True)
    assert s.live()["scheda"] is None


def test_annullo_toglie_la_scheda(s):
    s.live("vista", vista="scena")
    s.concedi(s.cassetto)
    s.regia("annulla", mossa_id=s.regia()["ultima_mossa"]["id"])
    assert s.live()["scheda"]["tipo"] == "oggetto"          # resta aperto, senza la prova
    s.regia("azzera")
    assert s.live()["vista"] == "sipario"


def test_la_live_segue_la_partita_attiva(client, s, ind):
    s.regia("live", vista="scena")
    nuova = idb.crea_partita(ind, "Venerdì")
    assert s.live()["vista"] == "sipario" and not s.regia()["partita"]["attiva"]
    assert client.post(f"/indagini/partite/{s.id}/attiva").get_json()["partita"]["attiva"]
    assert s.live()["vista"] == "scena"
    idb.elimina_partita(s.id)
    assert s.live()["titolo"] == "" and nuova


# --- editor delle scene ---

def test_editor_scene(client, ind):
    assert client.get(f"/indagini/{ind}/scene").status_code == 200
    r = client.post(f"/indagini/{ind}/scene", json={"nome": "Studio"}).get_json()
    scena = r["id"]
    r = client.post(f"/indagini/scene/{scena}/oggetti?x=0.5&y=0.5&larghezza=0.2&altezza=0.1", data=PNG).get_json()
    o = r["id"]
    client.patch(f"/indagini/oggetti/{o}", json={"rotazione": 30, "specchio_x": True})
    copia = client.post(f"/indagini/oggetti/{o}/duplica", json={}).get_json()["id"]
    client.post(f"/indagini/scene/{scena}/livelli", json={"ids": [copia, o]})
    e = client.post(f"/indagini/oggetti/{o}/esami", json={}).get_json()["id"]
    client.patch(f"/indagini/esami/{e}", json={"richiesta": "Lo aprono"})
    r = client.post(f"/indagini/esami/{e}/prova", json={}).get_json()
    assert [x["id"] for x in r["scene"][0]["oggetti"]] == [copia, o]
    [esame] = r["scene"][0]["oggetti"][1]["esami"]
    assert (esame["richiesta"], esame["nodo_id"]) == ("Lo aprono", r["nodi"][0]["id"])
    assert client.delete(f"/indagini/esami/{e}").get_json()["scene"][0]["oggetti"][1]["esami"] == []
    assert client.patch(f"/indagini/esami/{e}", json={}).status_code == 404
    r = client.post(f"/indagini/oggetti/{copia}/sfondo", json={}).get_json()
    assert r["scene"][0]["sfondo_id"] and len(r["scene"][0]["oggetti"]) == 1
    client.delete(f"/indagini/scene/{scena}/sfondo")
    client.put(f"/indagini/scene/{scena}/sfondo", data=PNG)
    client.patch(f"/indagini/scene/{scena}", json={"adattamento": "adatta"})
    altra = client.post(f"/indagini/{ind}/scene", json={"nome": "B"}).get_json()["id"]
    r = client.post(f"/indagini/{ind}/ordine-scene", json={"ids": [altra, scena]}).get_json()
    assert [x["id"] for x in r["scene"]] == [altra, scena]
    client.delete(f"/indagini/oggetti/{o}")
    r = client.delete(f"/indagini/scene/{altra}").get_json()
    assert [(x["adattamento"], x["oggetti"]) for x in r["scene"]] == [("adatta", [])]


def test_editor_scene_errori(client, ind):
    scena = sdb.crea_scena(ind, "A")
    url = f"/indagini/scene/{scena}/oggetti"
    casi = [(client.post(url, data=PNG), 400), (client.post(url + "?x=nan&y=0&larghezza=1&altezza=1", data=PNG), 400),
            (client.post(url + "?x=0&y=0&larghezza=1&altezza=1", data=b"boh"), 400),
            (client.post(f"/indagini/{ind}/scene", json={}), 400), (client.patch("/indagini/oggetti/9", json={}), 404),
            (client.delete("/indagini/scene/99"), 404), (client.put("/indagini/scene/99/sfondo", data=PNG), 404),
            (client.post(f"/indagini/scene/{scena}/livelli", json={"ids": [1]}), 400)]
    assert [r.status_code for r, _ in casi] == [c for _, c in casi]


def test_avviso_fuori_scena_nell_editor_del_grafo(client, s):
    codici = lambda: {a["codice"] for a in client.get(f"/indagini/{s.ind}/grafo").get_json()["avvisi"]}
    assert "fuori_scena" not in codici()
    idb.crea_nodo(s.ind, "prova", "Sola")
    assert "fuori_scena" in codici()
