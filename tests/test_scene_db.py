import pytest

import indagini_db as idb
import indagini_scene_db as sdb

PNG = b"\x89PNG\r\n\x1a\n" + b"uno"
GIF = b"GIF89a" + b"due"


@pytest.fixture
def ind(database):
    return idb.crea_indagine("Il furto")


@pytest.fixture
def scena(ind):
    return sdb.crea_scena(ind, "Studio")


def ogg(scena, dati=PNG, x=0.5, y=0.5):
    return sdb.crea_oggetto(scena, dati, x, y, 0.2, 0.3)


def test_scene_in_ordine(ind):
    a, b, c = (sdb.crea_scena(ind, n) for n in "ABC")
    assert [s["nome"] for s in sdb.get_scene(ind)] == ["A", "B", "C"]
    sdb.riordina_scene(ind, [c, a, b])
    assert [s["id"] for s in sdb.get_scene(ind)] == [c, a, b]
    for ids in ([a, b], [a, b, b], [a, b, 99], "abc", [a, b, None]):
        with pytest.raises(idb.DatiNonValidi):
            sdb.riordina_scene(ind, ids)
    sdb.elimina_scena(a)
    assert [s["id"] for s in sdb.get_scene(ind)] == [c, b]


def test_campi_scena(scena, ind):
    sdb.aggiorna_scena(scena, nome="Cantina", adattamento="adatta")
    [s] = sdb.get_scene(ind)
    assert (s["nome"], s["adattamento"]) == ("Cantina", "adatta")
    for campi in ({"nome": "  "}, {"nome": 3}, {"adattamento": "boh"}, {"adattamento": []}, {"ordine": 1}):
        with pytest.raises(idb.DatiNonValidi):
            sdb.aggiorna_scena(scena, **campi)


def test_oggetti_dal_piu_basso_al_piu_alto(scena, ind):
    a, b, c = ogg(scena), ogg(scena), ogg(scena)
    ids = lambda: [o["id"] for o in sdb.get_scene(ind)[0]["oggetti"]]
    assert ids() == [a, b, c]
    sdb.riordina_oggetti(scena, [b, c, a])
    assert ids() == [b, c, a]
    d = sdb.duplica_oggetto(b)
    assert ids() == [b, c, a, d]                    # la copia va in primo piano


def test_campi_oggetto(scena, ind):
    o = ogg(scena)
    az = idb.crea_nodo(ind, "azione")
    campi = dict(x=0.1, y=-0.2, larghezza=0.4, altezza=0.1, rotazione=-37.5, specchio_x=True,
                 specchio_y=True, opacita=0.3, bloccato=True, nome="Il calice", descrizione="Mezzo pieno.",
                 esaminabile=False, compare="disponibile", dopo="sparisce", scadenza=4, scadenza_id=az)
    sdb.aggiorna_oggetto(o, **campi)
    letto = sdb.get_scene(ind)[0]["oggetti"][0]
    assert {k: letto[k] for k in campi} == campi
    assert letto["esami"] == []


def test_campi_oggetto_rifiutati(scena, ind):
    o = ogg(scena)
    prova = idb.crea_nodo(ind, "prova")
    estranea = idb.crea_nodo(idb.crea_indagine("Altra"), "azione")
    for campi in ({"x": "1"}, {"x": float("inf")}, {"x": 100}, {"larghezza": 0}, {"altezza": -1},
                  {"larghezza": 50}, {"opacita": 1.1}, {"opacita": None}, {"specchio_x": 1},
                  {"compare": "mai"}, {"dopo": {}}, {"nome": 3}, {"descrizione": None},
                  {"esaminabile": 1}, {"nodo_id": 1}, {"scadenza": -1}, {"scadenza": "2"},
                  {"scadenza_id": prova}, {"scadenza_id": estranea}, {"scadenza_id": 999}, {"livello": 3}, {"immagine_id": 1}):
        with pytest.raises(idb.DatiNonValidi):
            sdb.aggiorna_oggetto(o, **campi)
    with pytest.raises(idb.DatiNonValidi):
        ogg(scena, b"<svg/>")
    with pytest.raises(idb.NonTrovato):
        ogg(999)


def esami(ind):
    return sdb.get_scene(ind)[0]["oggetti"][0]["esami"]


def test_esami(scena, ind):
    o = ogg(scena)
    n = idb.crea_nodo(ind, "prova")
    a, b = sdb.crea_esame(o), sdb.crea_esame(o)
    campi = dict(richiesta="Annusano il vino", nota="Medicina CD 13", risultato="Sa di mandorle.", nodo_id=n)
    sdb.aggiorna_esame(a, **campi)
    assert [e["id"] for e in esami(ind)] == [a, b]
    assert {k: esami(ind)[0][k] for k in campi} == campi
    assert sdb.get_esame(a)["oggetto_id"] == o
    sdb.elimina_esame(b)
    idb.elimina_nodo(n)                              # l'esame resta, senza prova
    assert [(e["id"], e["nodo_id"]) for e in esami(ind)] == [(a, None)]
    sdb.elimina_oggetto(o)
    with pytest.raises(idb.NonTrovato):
        sdb.get_esame(a)


def test_esami_rifiutati(scena, ind):
    e = sdb.crea_esame(ogg(scena))
    quesito = idb.crea_nodo(ind, "quesito")
    estranea = idb.crea_nodo(idb.crea_indagine("Altra"), "prova")
    for campi in ({"nodo_id": quesito}, {"nodo_id": estranea}, {"nodo_id": 999}, {"nodo_id": "1"},
                  {"richiesta": None}, {"nota": 1}, {"risultato": []}, {"oggetto_id": 1}):
        with pytest.raises(idb.DatiNonValidi):
            sdb.aggiorna_esame(e, **campi)
    with pytest.raises(idb.NonTrovato):
        sdb.crea_esame(999)


def test_immagini_delle_scene_non_sono_orfane(scena, ind):
    o = ogg(scena, PNG)
    sdb.imposta_sfondo(scena, GIF)
    s = sdb.get_scene(ind)[0]
    img, sfondo = s["oggetti"][0]["immagine_id"], s["sfondo_id"]
    idb.elimina_nodo(idb.crea_nodo(ind, "prova"))    # fa partire la pulizia
    assert idb.get_immagine(img) and idb.get_immagine(sfondo)
    sdb.elimina_oggetto(o)
    assert idb.get_immagine(img) is None
    sdb.elimina_scena(scena)
    assert idb.get_immagine(sfondo) is None


def test_oggetto_come_sfondo(scena, ind):
    o = ogg(scena, PNG)
    img = sdb.get_scene(ind)[0]["oggetti"][0]["immagine_id"]
    sdb.imposta_sfondo(scena, GIF)
    sdb.oggetto_come_sfondo(o)
    s = sdb.get_scene(ind)[0]
    assert (s["sfondo_id"], s["oggetti"]) == (img, [])
    sdb.imposta_sfondo(scena, None)
    assert sdb.get_scene(ind)[0]["sfondo_id"] is None


def test_prova_da_esame(scena, ind):
    idb.crea_nodo(ind, "prova", "Altra", 40, 300)
    o = ogg(scena)
    e = sdb.crea_esame(o)
    n = sdb.prova_da_esame(e)
    nodo = idb.get_nodo(n)
    letto = sdb.get_scene(ind)[0]["oggetti"][0]
    assert (nodo["tipo"], nodo["immagine_id"]) == ("prova", letto["immagine_id"])
    assert letto["esami"][0]["nodo_id"] == n
    assert nodo["y"] > 300                            # non copre le carte esistenti
    with pytest.raises(idb.DatiNonValidi):
        sdb.prova_da_esame(e)                         # ne ha già una


def test_collegare_da_l_immagine_a_una_prova_che_non_ce_l_ha(scena, ind):
    img = lambda n: idb.get_nodo(n)["immagine_id"]
    e = sdb.crea_esame(ogg(scena, PNG))
    nuda, vestita, azione = (idb.crea_nodo(ind, t) for t in ("prova", "prova", "azione"))
    sua = idb.imposta_immagine_nodo(vestita, GIF)
    for n in (nuda, vestita, azione):
        sdb.aggiorna_esame(e, nodo_id=n)
    assert img(nuda) == sdb.get_scene(ind)[0]["oggetti"][0]["immagine_id"]
    assert (img(vestita), img(azione)) == (sua, None)


def test_la_copia_non_porta_gli_esami(scena, ind):
    o = ogg(scena)
    sdb.aggiorna_oggetto(o, nome="Vaso", descrizione="Di coccio.")
    sdb.crea_esame(o)
    sdb.duplica_oggetto(o)
    copia = sdb.get_scene(ind)[0]["oggetti"][1]
    assert (copia["nome"], copia["descrizione"], copia["esami"]) == ("Vaso", "Di coccio.", [])
