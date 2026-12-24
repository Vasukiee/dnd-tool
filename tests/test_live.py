import json

import pytest

import indagini_live as live
import indagini_motore as motore
from test_motore import Grafo, m

SEGRETO = "SEGRETISSIMO"


def arricchisci(g):
    """Ogni testo dei nodi e delle combinazioni è riconoscibile dal suo id."""
    for n in g.dati["nodi"].values():
        n.update(titolo=f"T{n['id']}-{SEGRETO}", testo=f"D{n['id']}-{SEGRETO}", immagine_id=n["id"] * 1000,
                 esito_tipo="ipotesi", segreta=0, x=n["id"] * 7000, y=0, tentativi=0, fallimento_id=None,
                 scadenza=0, scadenza_id=None)
    for c in g.dati["combinazioni"].values():
        c["testo"] = f"C{c['id']}-{SEGRETO}"


@pytest.fixture
def mondo():
    """a+b → esito sx; a+c → esito dx. L'azione az blocca il quesito q2, sempre
    aperto, e il quesito q3, che si apre solo con c."""
    g = Grafo()
    g.a, g.b, g.c, g.az = g.nodo("prova"), g.nodo("prova"), g.nodo("prova"), g.nodo("azione")
    g.q, g.q2, g.q3 = g.nodo("quesito"), g.nodo("quesito"), g.nodo("quesito")
    g.sx, g.dx = g.nodo("esito"), g.nodo("esito")
    g.c1, g.c2 = g.combinazione(g.q, g.a, g.b), g.combinazione(g.q, g.a, g.c)
    g.f_q = g.filo(g.q, "apre", da=g.a)
    g.filo(g.q3, "apre", da=g.c)
    g.filo(g.q2, "blocca", da=g.az)
    g.filo(g.q3, "blocca", da=g.az)
    g.f_sx = g.filo(g.sx, "apre", comb=g.c1)
    g.filo(g.dx, "apre", comb=g.c2)
    arricchisci(g)
    return g


def oggetto(id_, *nodi, compare="sempre", dopo="resta", esaminabile=True):
    return {"id": id_, "immagine_id": id_ * 10, "x": 0.5, "y": 0.5, "larghezza": 0.1, "altezza": 0.1,
            "rotazione": 5, "specchio_x": False, "specchio_y": True, "opacita": 1, "bloccato": False,
            "livello": 0, "nome": f"Oggetto {id_}", "descrizione": f"Vista {id_}", "esaminabile": esaminabile,
            "compare": compare, "dopo": dopo,
            "esami": [{"id": id_ * 100 + i, "richiesta": "R-" + SEGRETO, "nota": "N-" + SEGRETO,
                       "risultato": f"Trovano {id_ * 100 + i}", "nodo_id": n} for i, n in enumerate(nodi)]}


def scena(id_=1, *oggetti):
    return {"id": id_, "nome": f"S{id_}-{SEGRETO}", "sfondo_id": 77, "adattamento": "riempi", "oggetti": list(oggetti)}


def vedi(g, mosse=(), stato_live=None, scene=(), piazzamenti=None):
    s = g.stato(*mosse)
    puliti = motore.pulisci_piazzamenti(g.dati, s, piazzamenti or {})
    return live.vista_live("Titolo", g.dati, s, puliti, list(scene), stato_live or {})


def test_sipario_iniziale_mostra_solo_il_titolo(mondo):
    v = vedi(mondo, [m("completa", mondo.a)], scene=[scena(1, oggetto(1, mondo.a))])
    assert v["vista"] == "sipario" and v["titolo"] == "Titolo"
    assert SEGRETO not in json.dumps(v)
    assert v["scena"] is v["tabellone"] is v["scheda"] is None


def test_scena_senza_indizi_su_cosa_conta(mondo):
    v = vedi(mondo, scene=[scena(1, oggetto(1, mondo.a), oggetto(2))], stato_live={"vista": "scena", "scena_id": 1})
    assert SEGRETO not in json.dumps(v)
    collegato, decorativo = v["scena"]["oggetti"]
    assert collegato.keys() == decorativo.keys()
    assert not {"esami", "compare", "dopo", "bloccato", "esaminabile", "nome"} & collegato.keys()


@pytest.mark.parametrize("compare,dopo,attesi", [
    ("sempre", "resta", [True, True, True, True]),
    ("disponibile", "resta", [False, True, True, False]),
    ("sempre", "sparisce", [True, True, False, True]),
    ("disponibile", "sparisce", [False, True, False, False])])
def test_oggetto_presente(mondo, compare, dopo, attesi):
    o = oggetto(1, mondo.b, compare=compare, dopo=dopo)
    for stato, atteso in zip(("nascosto", "aperto", "completato", "bloccato"), attesi):
        assert live.oggetto_presente(o, motore.Stato(stati={mondo.b: stato})) is atteso


@pytest.mark.parametrize("stati,disponibile,sparisce", [
    (("aperto", "nascosto"), True, True), (("completato", "aperto"), True, True),
    (("completato", "completato"), True, False), (("bloccato", "nascosto"), False, True)])
def test_oggetto_con_piu_esami(mondo, stati, disponibile, sparisce):
    """Compare se almeno un esame può dare qualcosa; sparisce quando ha dato tutto."""
    s = motore.Stato(stati=dict(zip((mondo.a, mondo.b), stati)))
    nodi = (mondo.a, None, mondo.b)
    assert live.oggetto_presente(oggetto(1, *nodi, compare="disponibile"), s) is disponibile
    assert live.oggetto_presente(oggetto(1, *nodi, dopo="sparisce"), s) is sparisce


def test_oggetto_senza_prove_c_e_sempre(mondo):
    o = oggetto(1, None, compare="disponibile", dopo="sparisce")
    assert live.oggetto_presente(o, motore.Stato()) is True


# --- esame in primo piano ---

def in_esame(g, o, *mosse, **stato_live):
    return vedi(g, mosse, {"vista": "scena", "scena_id": 1, "esame": o["id"], **stato_live}, [scena(1, o)])["scheda"]


def test_oggetto_in_esame_mostra_solo_cio_che_si_vede(mondo):
    s = in_esame(mondo, oggetto(3, mondo.a, None))
    assert (s["tipo"], s["titolo"], s["testo"], s["immagine_id"]) == ("oggetto", "Oggetto 3", "Vista 3", 30)
    assert SEGRETO not in json.dumps(s) and "Trovano" not in json.dumps(s)
    assert s.keys() == in_esame(mondo, oggetto(4)).keys()      # utile o inutile, è uguale


def test_esame_solo_se_l_oggetto_e_in_onda(mondo):
    o = oggetto(3, mondo.a, dopo="sparisce")
    assert in_esame(mondo, o, m("completa", mondo.a)) is None
    assert in_esame(mondo, o, vista="tabellone") is None
    assert in_esame(mondo, oggetto(3), scena_id=1, esame=99) is None


def test_risultato_di_un_esame(mondo):
    o = oggetto(3, None, mondo.a)
    s = in_esame(mondo, o, schede=[{"tipo": "risultato", "esame_id": 300}])
    assert (s["tipo"], s["testo"]) == ("risultato", "Trovano 300")
    # Il risultato che dà una prova vale finché la prova è raccolta
    con_prova = [{"tipo": "risultato", "esame_id": 301}]
    assert in_esame(mondo, o, schede=con_prova)["tipo"] == "oggetto"
    assert in_esame(mondo, o, m("completa", mondo.a), schede=con_prova)["testo"] == "Trovano 301"
    assert in_esame(mondo, o, schede=[{"tipo": "risposta", "testo": "Nulla."}])["testo"] == "Nulla."


# --- scadenze ---

def test_le_scadenze_non_arrivano_alla_live(mondo):
    """Né il conto né un indizio che esista: la live è identica con o senza."""
    def tutto():
        scene = [scena(1, oggetto(1, mondo.a))]
        return [vedi(mondo, [m("esame", mondo.a)], {"vista": v, "scena_id": 1, "esame": 1}, scene) for v in live.VISTE]
    prima = tutto()
    mondo.dati["oggetti"] = [{"id": 1, "nodi": [mondo.a], "scadenza": 9, "scadenza_id": None, "vista": 0,
                              "compare": "sempre", "dopo": "resta"}]
    mondo.dati["nodi"][mondo.q2]["scadenza"] = 9
    assert tutto() == prima


def test_oggetto_scaduto_non_c_e_piu(mondo):
    o = oggetto(1, None)
    assert live.oggetto_presente(o, motore.Stato(scaduti={1})) is False


def test_quesito_scaduto(mondo):
    mondo.dati["nodi"][mondo.q2]["scadenza"] = 1
    [q2] = vedi(mondo, [m("esame")], TAB)["tabellone"]["nodi"]
    assert (q2["stato"], q2["causa"]) == ("chiuso", "Troppo tardi")


# --- tentativi ---

def test_tacche_e_strada_chiusa_per_tentativi(mondo):
    mondo.dati["nodi"][mondo.q2]["tentativi"] = 2
    no = m("fallito", mondo.q2)
    [q2] = vedi(mondo, [no], TAB)["tabellone"]["nodi"]
    assert (q2["tentativi"], q2["rimasti"]) == (2, 1)
    [q2] = vedi(mondo, [no, no], TAB)["tabellone"]["nodi"]
    assert (q2["stato"], q2["causa"]) == ("chiuso", "Tentativi esauriti")


def test_oggetto_assente_non_arriva_alla_live(mondo):
    v = vedi(mondo, scene=[scena(1, oggetto(1, mondo.q3), oggetto(2, mondo.sx, compare="disponibile"))],
             stato_live={"vista": "scena", "scena_id": 1})
    assert [o["id"] for o in v["scena"]["oggetti"]] == [1]


def test_scena_eliminata(mondo):
    sl = {"vista": "scena", "scena_id": 99}
    assert vedi(mondo, scene=[scena(5)], stato_live=sl)["scena"]["sfondo_id"] == 77
    assert vedi(mondo, scene=[], stato_live=sl)["vista"] == "sipario"


def svelati(v):
    """Gli id dei nodi i cui testi arrivano alla live."""
    import re
    return {int(x) for x in re.findall(r"[TD](\d+)-" + SEGRETO, json.dumps(v))}


TAB = {"vista": "tabellone"}


def test_tabellone_iniziale(mondo):
    v = vedi(mondo, stato_live=TAB)
    assert svelati(v) == {mondo.q2}                       # l'unico quesito aperto
    assert "C" + str(mondo.c1) not in json.dumps(v)
    assert v["tabellone"]["archivio"] == [] and v["tabellone"]["collegamenti"] == []


def test_le_prove_stanno_in_archivio_e_non_tra_le_note(mondo):
    v = vedi(mondo, [m("completa", mondo.a), m("completa", mondo.b)], TAB)["tabellone"]
    assert [p["id"] for p in v["archivio"]] == [mondo.a, mondo.b]
    assert v["archivio"][0]["testo"] == f"D{mondo.a}-{SEGRETO}"
    assert {n["id"] for n in v["nodi"]} == {mondo.q, mondo.q2}
    # il filo dalla prova resta: la foto si appende prima del quesito che ha aperto
    assert [(f["da_nodo"], f["a_nodo"]) for f in v["collegamenti"]] == [(mondo.a, mondo.q)]
    [q] = [n for n in v["nodi"] if n["id"] == mondo.q]
    assert q["spazi"] == [None, None] and q["stato"] == "aperto"


def test_quesito_risolto_mostra_solo_la_strada_scelta(mondo):
    mosse = [m("completa", mondo.a), m("completa", mondo.b), m("risolvi", mondo.q, mondo.c1)]
    v = vedi(mondo, mosse, TAB)
    assert svelati(v) == {mondo.a, mondo.b, mondo.q, mondo.q2, mondo.sx}
    [q] = [n for n in v["tabellone"]["nodi"] if n["id"] == mondo.q]
    assert (q["stato"], q["spazi"], q["deduzione"]) == ("risolto", [mondo.a, mondo.b], f"C{mondo.c1}-{SEGRETO}")
    assert f"C{mondo.c2}-" not in json.dumps(v)


def test_risposta_forzata_non_svela_prove_mai_trovate(mondo):
    v = vedi(mondo, [m("risolvi", mondo.q, mondo.c1)], TAB)
    [q] = [n for n in v["tabellone"]["nodi"] if n["id"] == mondo.q]
    assert q["spazi"] == [None, None]
    assert svelati(v) == {mondo.q, mondo.q2, mondo.sx}


def test_strada_chiusa_solo_se_era_visibile(mondo):
    v = vedi(mondo, [m("completa", mondo.az)], TAB)
    [q2] = v["tabellone"]["nodi"]
    assert (q2["id"], q2["stato"], q2["causa"]) == (mondo.q2, "chiuso", f"T{mondo.az}-{SEGRETO}")
    assert v["tabellone"]["collegamenti"] == []
    assert mondo.q3 not in svelati(v)


def test_azione_solo_titolo_e_segreta_mai(mondo):
    v = vedi(mondo, [m("completa", mondo.az)], TAB)
    assert f"T{mondo.az}-" in json.dumps(v) and f"D{mondo.az}-" not in json.dumps(v)
    mondo.dati["nodi"][mondo.az]["segreta"] = 1
    v = vedi(mondo, [m("completa", mondo.az)], TAB)
    assert svelati(v) == {mondo.q2} and v["tabellone"]["nodi"][0]["causa"] is None


def test_azione_sulla_lavagna_solo_se_apre_qualcosa_di_visibile(mondo):
    az, q = mondo.nodo("azione"), mondo.nodo("quesito")
    mondo.filo(q, "apre", da=az)
    arricchisci(mondo)
    ids = lambda *mosse: {n["id"] for n in vedi(mondo, mosse, TAB)["tabellone"]["nodi"]}
    assert ids(m("completa", az)) == {mondo.q2, az, q}
    assert mondo.az not in ids(m("completa", mondo.az))


def test_quesito_a_fuoco(mondo):
    fuoco = lambda *mosse: vedi(mondo, mosse, {**TAB, "fuoco": mondo.q})["tabellone"]["fuoco"]
    a, b = m("completa", mondo.a), m("completa", mondo.b)
    assert fuoco() is None                              # non ancora aperto: non deve trapelare
    assert fuoco(a) == mondo.q
    assert fuoco(a, b, m("risolvi", mondo.q, mondo.c1)) is None


# --- schede ---

def novita(g, prima, dopo):
    return motore.novita(g.dati, g.stato(*prima), g.stato(*dopo))


def test_novita(mondo):
    a, b, az = m("completa", mondo.a), m("completa", mondo.b), m("completa", mondo.az)
    assert novita(mondo, [], [a]) == [{"tipo": "prova", "nodo_id": mondo.a}]
    assert novita(mondo, [], [az]) == [{"tipo": "chiusa", "nodo_id": mondo.q2}]
    assert novita(mondo, [a, b], [a, b, m("risolvi", mondo.q, mondo.c1)]) == [
        {"tipo": "deduzione", "nodo_id": mondo.q}, {"tipo": "esito", "nodo_id": mondo.sx}]
    assert novita(mondo, [a], [a]) == []


def scheda(g, mosse, *schede):
    return vedi(g, mosse, {"vista": "tabellone", "schede": list(schede)})["scheda"]


def test_schede(mondo):
    a = m("completa", mondo.a)
    s = scheda(mondo, [a], {"tipo": "prova", "nodo_id": mondo.a})
    assert (s["tipo"], s["titolo"], s["testo"]) == ("prova", f"T{mondo.a}-{SEGRETO}", f"D{mondo.a}-{SEGRETO}")
    s = scheda(mondo, [m("risolvi", mondo.q, mondo.c1)], {"tipo": "deduzione", "nodo_id": mondo.q})
    assert s["testo"] == f"C{mondo.c1}-{SEGRETO}"
    s = scheda(mondo, [m("completa", mondo.az)], {"tipo": "chiusa", "nodo_id": mondo.q2})
    assert (s["tipo"], s["testo"]) == ("chiusa", f"T{mondo.az}-{SEGRETO}")


def test_schede_non_piu_vere_saltate(mondo):
    """Dopo un annullo, o con un nodo eliminato, la scheda non deve restare."""
    for s in ({"tipo": "prova", "nodo_id": mondo.a}, {"tipo": "deduzione", "nodo_id": mondo.q},
              {"tipo": "esito", "nodo_id": mondo.sx}, {"tipo": "chiusa", "nodo_id": mondo.q2},
              {"tipo": "prova", "nodo_id": 999}):
        assert scheda(mondo, [], s) is None
    valida = {"tipo": "prova", "nodo_id": mondo.a}
    s = scheda(mondo, [m("completa", mondo.a)], {"tipo": "esito", "nodo_id": mondo.sx}, valida)
    assert s["tipo"] == "prova"


def test_avviso_prova_fuori_scena():
    g = Grafo()
    a, b = g.nodo("prova"), g.nodo("prova")
    codici = lambda in_scena: [(x["nodo_id"], x["codice"]) for x in motore.avvisi(g.dati, in_scena)]
    assert codici(None) == []
    assert codici({a}) == [(b, "fuori_scena")]
