import pytest

import app as registro
import indagini_db as idb

PNG = b"\x89PNG\r\n\x1a\n" + b"contenuto"


# --- accesso ---

def test_vista_giocatrice_non_entra(client, ind, monkeypatch):
    p = idb.crea_partita(ind, "G")
    monkeypatch.setattr(registro, "modalita_giocatrice_attiva", True)
    for percorso in ("/indagini/", f"/indagini/{ind}/editor", f"/indagini/partite/{p}/regia"):
        r = client.get(percorso)
        assert r.status_code == 302
        assert r.location == f"/sblocca-modalita?next={percorso}"
    assert client.get(f"/indagini/{ind}/grafo").status_code == 403
    assert client.get(f"/indagini/partite/{p}/stato").status_code == 403
    assert client.post(f"/indagini/{ind}/nodi", json={"tipo": "prova"}).status_code == 403
    assert client.post(f"/indagini/{ind}/elimina").status_code == 403
    assert idb.elenca_indagini()


# --- elenco ---

def test_crea_modifica_elimina_indagine(client):
    r = client.post("/indagini/nuova", data={"titolo": "Il furto", "descrizione": "d"})
    [voce] = idb.elenca_indagini()
    assert r.location == f"/indagini/{voce['id']}/editor"
    assert client.get(r.location).status_code == 200
    client.post(f"/indagini/{voce['id']}/dati", data={"titolo": "Nuovo <b>", "descrizione": ""})
    pagina = client.get("/indagini/").get_data(as_text=True)
    assert "Nuovo &lt;b&gt;" in pagina and "Nuovo <b>" not in pagina
    client.post(f"/indagini/{voce['id']}/elimina")
    assert idb.elenca_indagini() == []


def test_titolo_vuoto_torna_all_elenco(client):
    r = client.post("/indagini/nuova", data={"titolo": "  "}, follow_redirects=True)
    assert "non può essere vuoto" in r.get_data(as_text=True)
    assert idb.elenca_indagini() == []


def test_pagina_inesistente_torna_all_elenco(client):
    for percorso in ("/indagini/99/editor", "/indagini/partite/99/regia"):
        assert client.get(percorso).location == "/indagini/"


# --- editor ---

def test_costruzione_del_grafo(client, ind):
    crea = lambda tipo: client.post(f"/indagini/{ind}/nodi", json={"tipo": tipo}).get_json()["id"]
    a, b, q, e = crea("prova"), crea("prova"), crea("quesito"), crea("esito")
    assert client.patch(f"/indagini/nodi/{a}", json={"titolo": "Coltello"}).status_code == 200
    c = client.post(f"/indagini/nodi/{q}/combinazioni").get_json()["id"]
    client.patch(f"/indagini/combinazioni/{c}", json={"prove": [a, b], "testo": "Ecco"})
    r = client.post(f"/indagini/{ind}/collegamenti",
                    json={"da_combinazione": c, "a_nodo": e, "tipo": "apre"}).get_json()
    assert client.patch(f"/indagini/collegamenti/{r['id']}", json={"tipo": "blocca"}).status_code == 200
    g = client.get(f"/indagini/{ind}/grafo").get_json()
    assert {n["id"]: n["titolo"] for n in g["nodi"]}[a] == "Coltello"
    assert g["combinazioni"][0]["prove"] == [a, b]
    assert g["collegamenti"][0]["tipo"] == "blocca"
    assert [x["nodo_id"] for x in g["avvisi"]] == [e]
    client.delete(f"/indagini/collegamenti/{r['id']}")
    client.delete(f"/indagini/combinazioni/{c}")
    g = client.delete(f"/indagini/nodi/{a}").get_json()
    assert (len(g["nodi"]), g["combinazioni"], g["collegamenti"]) == (3, [], [])


@pytest.mark.parametrize("metodo,percorso", [
    ("get", "/indagini/99/grafo"), ("post", "/indagini/99/nodi"),
    ("patch", "/indagini/nodi/99"), ("delete", "/indagini/nodi/99"),
    ("put", "/indagini/nodi/99/immagine"), ("delete", "/indagini/nodi/99/immagine"),
    ("post", "/indagini/nodi/99/combinazioni"), ("patch", "/indagini/combinazioni/99"),
    ("delete", "/indagini/combinazioni/99"), ("patch", "/indagini/collegamenti/99"),
    ("delete", "/indagini/collegamenti/99"), ("get", "/indagini/immagini/99"),
    ("get", "/indagini/partite/99/stato"), ("post", "/indagini/partite/99/mossa"),
    ("post", "/indagini/partite/99/azzera"),
])
def test_inesistenti(client, metodo, percorso):
    corpo = {"put": {"data": PNG}, "get": {}, "delete": {}}.get(
        metodo, {"json": {"tipo": "prova" if "nodi" in percorso else "apre"}})
    if percorso == "/indagini/nodi/99":
        corpo = {"json": {"titolo": "x"}} if metodo == "patch" else {}
    if percorso.endswith("mossa"):
        corpo = {"json": {"tipo": "completa", "nodo_id": 1}}
    r = getattr(client, metodo)(percorso, **corpo)
    assert r.status_code == 404 and r.get_json()["errore"]


def test_corpi_non_validi(client, ind):
    n = idb.crea_nodo(ind, "prova")
    p = idb.crea_partita(ind, "G")
    url_nodi, url_filo = f"/indagini/{ind}/nodi", f"/indagini/{ind}/collegamenti"
    casi = [
        client.post(url_nodi), client.post(url_nodi, data="{rotto", content_type="application/json"),
        client.post(url_nodi, json=[1]), client.post(url_nodi, json={"tipo": ["prova"]}),
        client.post(url_nodi, json={"tipo": "prova", "x": "a"}),
        client.patch(f"/indagini/nodi/{n}", json={"spazi": None}),
        client.patch(f"/indagini/nodi/{n}", json={"titolo": {"a": 1}}),
        client.patch(f"/indagini/nodi/{n}", json={"esito_tipo": []}),
        client.post(url_filo, json={"da_nodo": n, "tipo": "apre"}),
        client.post(url_filo, json={"da_nodo": {}, "a_nodo": n, "tipo": "apre"}),
        client.post(url_filo, json={"da_nodo": n, "a_nodo": n, "tipo": {}}),
        client.post(f"/indagini/partite/{p}/mossa", json={"tipo": "boh", "nodo_id": n}),
        client.post(f"/indagini/partite/{p}/mossa", json={"tipo": ["completa"], "nodo_id": n}),
        client.post(f"/indagini/partite/{p}/mossa", json={"tipo": "completa", "nodo_id": []}),
        client.post(f"/indagini/partite/{p}/piazza", json={"quesito_id": n, "spazio": "0"}),
        client.post(f"/indagini/partite/{p}/conferma", json={}),
        client.post(f"/indagini/partite/{p}/annulla", json={}),
    ]
    for i, r in enumerate(casi):
        assert r.status_code == 400, (i, r.status_code, r.get_data(as_text=True)[:200])
        assert r.get_json()["errore"]


def test_eliminare_cio_che_e_gia_stato_giocato_chiede_conferma(client, ind):
    a, q = idb.crea_nodo(ind, "prova"), idb.crea_nodo(ind, "quesito")
    c = idb.crea_combinazione(q)
    p = idb.crea_partita(ind, "G")
    idb.aggiungi_mossa(p, "completa", a)
    idb.aggiungi_mossa(p, "risolvi", q, c)
    for percorso in (f"/indagini/nodi/{a}", f"/indagini/combinazioni/{c}"):
        r = client.delete(percorso)
        assert r.status_code == 409 and r.get_json()["mosse"] == 1
        assert client.delete(percorso + "?conferma=1").status_code == 200
    s = client.get(f"/indagini/partite/{p}/stato")
    assert s.status_code == 200 and s.get_json()["stati"] == {str(q): "aperto"}


def test_immagine(client, ind):
    n = idb.crea_nodo(ind, "prova")
    g = client.put(f"/indagini/nodi/{n}/immagine", data=PNG).get_json()
    img = g["nodi"][0]["immagine_id"]
    r = client.get(f"/indagini/immagini/{img}")
    assert (r.data, r.mimetype, r.headers["X-Content-Type-Options"]) == (PNG, "image/png", "nosniff")
    assert client.put(f"/indagini/nodi/{n}/immagine", data=b"<svg/>").status_code == 400
    troppo = client.put(f"/indagini/nodi/{n}/immagine", data=PNG + b"0" * idb.MAX_IMMAGINE)
    assert troppo.status_code == 400 and "15 MB" in troppo.get_json()["errore"]
    g = client.delete(f"/indagini/nodi/{n}/immagine").get_json()
    assert g["nodi"][0]["immagine_id"] is None


# --- regia ---

class Partita:
    """Prove a e b aprono il quesito q; {a,b} porta a sx, {a,c} porta a dx.
    L'azione az blocca b."""

    def __init__(self, client, ind):
        self.client = client
        self.a, self.b, self.c = (idb.crea_nodo(ind, "prova", t) for t in ("Coltello", "Lettera", "Chiave"))
        self.az = idb.crea_nodo(ind, "azione", "Bruciano la lettera")
        self.q = idb.crea_nodo(ind, "quesito", "Chi è stato?")
        self.sx, self.dx = idb.crea_nodo(ind, "esito", "Sx"), idb.crea_nodo(ind, "esito", "Dx")
        self.c1, self.c2 = idb.crea_combinazione(self.q), idb.crea_combinazione(self.q)
        idb.aggiorna_combinazione(self.c1, prove=[self.a, self.b], testo="Prima")
        idb.aggiorna_combinazione(self.c2, prove=[self.a, self.c], testo="Seconda")
        idb.collega(ind, self.q, "apre", da_nodo=self.a)
        idb.collega(ind, self.b, "blocca", da_nodo=self.az)
        idb.collega(ind, self.sx, "apre", da_combinazione=self.c1)
        idb.collega(ind, self.dx, "apre", da_combinazione=self.c2)
        self.id = idb.crea_partita(ind, "Giovedì")

    def post(self, azione, **corpo):
        return self.client.post(f"/indagini/partite/{self.id}/{azione}", json=corpo)

    def raccogli(self, *prove):
        for prova in prove:
            r = self.post("mossa", tipo="completa", nodo_id=prova)
            assert r.status_code == 200
        return r.get_json()

    def stato(self):
        return self.client.get(f"/indagini/partite/{self.id}/stato").get_json()

    def stati(self):
        return {int(k): v for k, v in self.stato()["stati"].items()}


@pytest.fixture
def p(client, ind):
    return Partita(client, ind)


def test_raccogliere_apre_il_quesito(p):
    s = p.raccogli(p.a)
    assert s["stati"][str(p.q)] == "aperto"
    assert s["piazzamenti"] == {str(p.q): [None, None]}
    assert "Coltello" in s["ultima_mossa"]["testo"]


def test_mossa_non_ammessa_solo_con_forza(p):
    p.raccogli(p.az)
    assert p.post("mossa", tipo="completa", nodo_id=p.b).status_code == 409
    assert p.post("mossa", tipo="completa", nodo_id=p.b, forza=True).status_code == 200
    assert p.stati()[p.b] == "completato"


def test_doppio_clic_conta_una_volta(p):
    p.raccogli(p.a)
    for forza in (False, True):
        assert p.post("mossa", tipo="completa", nodo_id=p.a, forza=forza).status_code == 409
    assert len(idb.get_mosse(p.id)) == 1


def test_forzare_un_quesito_con_la_combinazione_scelta(p):
    assert p.post("mossa", tipo="completa", nodo_id=p.q, forza=True).status_code == 400
    assert p.post("mossa", tipo="risolvi", nodo_id=p.q, combinazione_id=p.c2).status_code == 409
    r = p.post("mossa", tipo="risolvi", nodo_id=p.q, combinazione_id=p.c2, forza=True).get_json()
    assert (r["stati"][str(p.dx)], r["stati"][str(p.sx)]) == ("completato", "nascosto")


def test_forzature(p):
    for tipo, atteso in (("forza_apri", "aperto"), ("forza_blocca", "bloccato"),
                         ("forza_sblocca", "nascosto")):
        assert p.post("mossa", tipo=tipo, nodo_id=p.q).status_code == 200
        assert p.stati()[p.q] == atteso
    p.raccogli(p.a)
    assert p.post("mossa", tipo="forza_blocca", nodo_id=p.a).status_code == 409


def test_mossa_di_un_altra_indagine(p):
    estraneo = idb.crea_nodo(idb.crea_indagine("Altra"), "prova")
    assert p.post("mossa", tipo="completa", nodo_id=estraneo, forza=True).status_code == 404


def test_piazzare_e_spostare(p):
    p.raccogli(p.a, p.b)
    riga = lambda r: r.get_json()["piazzamenti"][str(p.q)]
    assert riga(p.post("piazza", quesito_id=p.q, spazio=0, prova_id=p.a)) == [p.a, None]
    assert riga(p.post("piazza", quesito_id=p.q, spazio=1, prova_id=p.a)) == [None, p.a]
    assert riga(p.post("piazza", quesito_id=p.q, spazio=1, prova_id=p.b)) == [None, p.b]
    assert riga(p.post("piazza", quesito_id=p.q, spazio=1, prova_id=None)) == [None, None]
    assert p.post("piazza", quesito_id=p.q, spazio=0, prova_id=p.c).status_code == 409
    for spazio in (2, -1):
        assert p.post("piazza", quesito_id=p.q, spazio=spazio, prova_id=p.a).status_code == 400
    assert p.post("piazza", quesito_id=p.a, spazio=0, prova_id=p.a).status_code == 409


def test_conferma(p, ind):
    altra = idb.crea_nodo(ind, "prova", "Guanto")
    p.raccogli(p.a, p.b, p.c, altra)
    p.post("piazza", quesito_id=p.q, spazio=0, prova_id=altra)
    assert p.post("conferma", quesito_id=p.q).status_code == 400          # uno spazio è vuoto
    p.post("piazza", quesito_id=p.q, spazio=1, prova_id=p.a)
    mosse = len(idb.get_mosse(p.id))
    r = p.post("conferma", quesito_id=p.q).get_json()
    assert r["esito"] == "non_regge" and "deduzione" not in r
    assert r["piazzamenti"][str(p.q)] == [altra, p.a]
    assert len(idb.get_mosse(p.id)) == mosse
    p.post("piazza", quesito_id=p.q, spazio=0, prova_id=p.c)
    r = p.post("conferma", quesito_id=p.q).get_json()
    assert (r["esito"], r["deduzione"]) == ("regge", "Seconda")
    assert r["risolti"] == {str(p.q): p.c2}
    assert (r["stati"][str(p.dx)], r["stati"][str(p.sx)]) == ("completato", "nascosto")
    assert p.post("conferma", quesito_id=p.q).status_code == 409


def test_annulla_una_volta_per_clic(p):
    p.raccogli(p.a)
    ultima = p.raccogli(p.b)["ultima_mossa"]["id"]
    assert p.post("annulla", mossa_id=ultima).status_code == 200
    assert p.post("annulla", mossa_id=ultima).status_code == 409
    assert [mo["nodo_id"] for mo in idb.get_mosse(p.id)] == [p.a]


def test_azzera_lascia_il_grafo(p, ind):
    p.raccogli(p.a, p.b)
    s = p.post("azzera").get_json()
    assert s["ultima_mossa"] is None and s["stati"][str(p.a)] == "aperto"
    assert len(idb.get_grafo(ind)["nodi"]) == 7


def test_vicolo_cieco_segnalato(p):
    p.raccogli(p.a, p.az)
    assert p.stato()["vicoli"] == []
    p.post("mossa", tipo="forza_blocca", nodo_id=p.c)
    assert p.stato()["vicoli"] == [p.q]


def test_giocare_attiva_la_partita(client, p, ind):
    r = client.post(f"/indagini/{ind}/partite", data={"nome": "Venerdì"})
    assert r.status_code == 302 and "/regia" in r.location
    assert client.get(r.location).status_code == 200
    assert not idb.get_partita(p.id)["attiva"]
    client.post(f"/indagini/partite/{p.id}/gioca")
    assert idb.get_partita(p.id)["attiva"]
    client.post(f"/indagini/partite/{p.id}/rinomina", data={"nome": "Sabato"})
    assert idb.get_partita(p.id)["nome"] == "Sabato"
    client.post(f"/indagini/partite/{p.id}/elimina")
    assert [x["nome"] for x in idb.elenca_indagini()[0]["partite"]] == ["Venerdì"]
