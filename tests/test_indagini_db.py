import os
import sqlite3

import pytest

import db
import indagini_db as idb
import indagini_motore as motore
from conftest import RADICE

PNG = b"\x89PNG\r\n\x1a\n" + b"contenuto"
JPEG = b"\xff\xd8\xff\xe0" + b"contenuto"
GIF = b"GIF89a" + b"contenuto"
WEBP = b"RIFF\x10\x00\x00\x00WEBPVP8 "


def contenuto(percorso):
    conn = sqlite3.connect(percorso)
    tabelle = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")]
    dati = {t: conn.execute(f'SELECT * FROM "{t}"').fetchall()
            for t in tabelle if t != "sqlite_sequence"}
    conn.close()
    return dati


def test_lo_schema_si_aggiunge_senza_toccare_i_dati(tmp_path, monkeypatch):
    copia = tmp_path / "campagna.db"
    conn = sqlite3.connect(copia)
    with open(os.path.join(RADICE, "tests", "schemi", "0_originale.sql"), encoding="utf-8") as f:
        conn.executescript(f.read())
    conn.close()
    prima = contenuto(copia)
    assert prima["fazioni"], "la copia deve contenere dati veri"
    monkeypatch.setattr(db, "DB_PATH", str(copia))
    db.applica_schema()
    db.applica_schema()
    dopo = contenuto(copia)
    # le colonne aggiunte stanno in fondo: ciò che c'era prima resta identico
    assert {t: [r[:len(v[0])] for r in dopo[t]] for t, v in prima.items() if v} == {t: v for t, v in prima.items() if v}
    assert "indagini" in dopo


@pytest.fixture
def ind(database):
    return idb.crea_indagine("Il furto", "Descrizione")


def test_grafo_completo(ind):
    a = idb.crea_nodo(ind, "prova", "Coltello", 10, 20)
    b = idb.crea_nodo(ind, "prova", "Lettera")
    q = idb.crea_nodo(ind, "quesito", "Chi è stato?")
    e = idb.crea_nodo(ind, "esito", "Il maggiordomo")
    idb.aggiorna_nodo(a, testo="Sporco", x=1.5)
    idb.aggiorna_nodo(e, esito_tipo="soluzione")
    c = idb.crea_combinazione(q)
    idb.aggiorna_combinazione(c, testo="Ma certo", prove=[a, b])
    idb.collega(ind, e, "apre", da_combinazione=c)
    g = idb.get_grafo(ind)
    assert g["nodi"][a]["titolo"] == "Coltello"
    assert (g["nodi"][a]["x"], g["nodi"][a]["y"], g["nodi"][a]["testo"]) == (1.5, 20, "Sporco")
    assert sorted(g["combinazioni"][c]["prove"]) == [a, b]
    assert motore.avvisi(g) == []
    p = idb.crea_partita(ind, "Gruppo")
    idb.aggiungi_mossa(p, "risolvi", q, c)
    assert motore.calcola_stato(g, idb.get_mosse(p)).stati[e] == "completato"


def test_una_sola_partita_attiva_in_tutta_l_app(ind):
    altra = idb.crea_indagine("Altra")
    p1, p2 = idb.crea_partita(ind, "A"), idb.crea_partita(altra, "B")
    assert (idb.get_partita(p1)["attiva"], idb.get_partita(p2)["attiva"]) == (0, 1)
    idb.attiva_partita(p1)
    assert (idb.get_partita(p1)["attiva"], idb.get_partita(p2)["attiva"]) == (1, 0)


def test_eliminare_un_nodo_toglie_cio_che_lo_usa(ind):
    a, b = idb.crea_nodo(ind, "prova"), idb.crea_nodo(ind, "prova")
    q = idb.crea_nodo(ind, "quesito")
    c = idb.crea_combinazione(q)
    idb.aggiorna_combinazione(c, prove=[a, b])
    idb.collega(ind, q, "apre", da_nodo=a)
    p = idb.crea_partita(ind, "G")
    idb.aggiungi_mossa(p, "completa", a)
    idb.aggiungi_mossa(p, "completa", b)
    assert idb.conta_mosse_nodo(a) == 1
    idb.elimina_nodo(a)
    g = idb.get_grafo(ind)
    assert a not in g["nodi"] and g["collegamenti"] == []
    assert g["combinazioni"][c]["prove"] == [b]
    assert [mo["nodo_id"] for mo in idb.get_mosse(p)] == [b]


def test_collegamenti_rifiutati(ind):
    a, q = idb.crea_nodo(ind, "prova"), idb.crea_nodo(ind, "quesito")
    c = idb.crea_combinazione(q)
    estraneo = idb.crea_nodo(idb.crea_indagine("Altra"), "prova")
    rifiutati = [
        dict(a_nodo=a, da_nodo=a), dict(a_nodo=q, da_combinazione=c),
        dict(a_nodo=a, da_nodo=q), dict(a_nodo=estraneo, da_nodo=a),
        dict(a_nodo=q, da_nodo=estraneo), dict(a_nodo=q),
        dict(a_nodo=q, da_nodo=a, da_combinazione=c),
    ]
    for r in rifiutati:
        with pytest.raises((idb.DatiNonValidi, idb.NonTrovato)):
            idb.collega(ind, tipo="apre", **r)
    with pytest.raises(idb.DatiNonValidi):
        idb.collega(ind, q, "boh", da_nodo=a)
    assert idb.get_grafo(ind)["collegamenti"] == []


def test_ricollegare_aggiorna_il_tipo(ind):
    a, q = idb.crea_nodo(ind, "prova"), idb.crea_nodo(ind, "quesito")
    primo = idb.collega(ind, q, "apre", da_nodo=a)
    assert idb.collega(ind, q, "blocca", da_nodo=a) == primo
    assert [c["tipo"] for c in idb.get_grafo(ind)["collegamenti"]] == ["blocca"]


def test_combinazioni_rifiutate(ind):
    a, b, az = idb.crea_nodo(ind, "prova"), idb.crea_nodo(ind, "prova"), idb.crea_nodo(ind, "azione")
    q = idb.crea_nodo(ind, "quesito")
    estranea = idb.crea_nodo(idb.crea_indagine("Altra"), "prova")
    c1, c2 = idb.crea_combinazione(q), idb.crea_combinazione(q)
    idb.aggiorna_combinazione(c1, prove=[a, b])
    for prove in ([a, az], [a, estranea], [a, 9999], [a, a], [b, a]):
        with pytest.raises(idb.DatiNonValidi):
            idb.aggiorna_combinazione(c2, prove=prove)
    idb.aggiorna_combinazione(c2, prove=[a])       # incompleta: ammessa mentre si costruisce
    idb.aggiorna_combinazione(c1, prove=[b, a])    # non è doppione di sé stessa
    with pytest.raises(idb.DatiNonValidi):
        idb.crea_combinazione(a)


def test_campi_nodo_rifiutati(ind):
    q = idb.crea_nodo(ind, "quesito")
    for campi in ({"spazi": 0}, {"spazi": 7}, {"spazi": "3"}, {"spazi": True},
                  {"esito_tipo": "boh"}, {"titolo": 3}, {"x": float("nan")}, {"tipo": "prova"}):
        with pytest.raises(idb.DatiNonValidi):
            idb.aggiorna_nodo(q, **campi)
    with pytest.raises(idb.DatiNonValidi):
        idb.crea_nodo(ind, "drago")
    with pytest.raises(idb.NonTrovato):
        idb.aggiorna_nodo(9999, titolo="x")
    with pytest.raises(idb.NonTrovato):
        idb.crea_nodo(9999, "prova")


@pytest.mark.parametrize("dati,mime", [
    (PNG, "image/png"), (JPEG, "image/jpeg"), (GIF, "image/gif"), (WEBP, "image/webp")])
def test_formati_immagine(ind, dati, mime):
    n = idb.crea_nodo(ind, "prova")
    img = idb.get_immagine(idb.imposta_immagine_nodo(n, dati))
    assert (img["mime"], img["dati"]) == (mime, dati)


def test_immagini_rifiutate(ind):
    n = idb.crea_nodo(ind, "prova")
    for dati in (b"", b"<svg xmlns='http://www.w3.org/2000/svg'/>", b"ciao",
                 PNG + b"0" * idb.MAX_IMMAGINE):
        with pytest.raises(idb.DatiNonValidi):
            idb.imposta_immagine_nodo(n, dati)


def test_immagini_senza_doppioni_e_senza_orfane(ind):
    a, b = idb.crea_nodo(ind, "prova"), idb.crea_nodo(ind, "prova")
    img = idb.imposta_immagine_nodo(a, PNG)
    assert idb.imposta_immagine_nodo(b, PNG) == img
    nuova = idb.imposta_immagine_nodo(a, GIF)
    assert idb.get_immagine(img) is not None       # la usa ancora b
    idb.elimina_nodo(b)
    assert idb.get_immagine(img) is None
    idb.imposta_immagine_nodo(a, None)
    assert idb.get_immagine(nuova) is None
    ultima = idb.imposta_immagine_nodo(a, JPEG)
    idb.elimina_indagine(ind)
    assert idb.get_immagine(ultima) is None


def test_partita_e_piazzamenti(ind):
    p = idb.crea_partita(ind, "Giovedì")
    idb.salva_piazzamenti(p, {3: [None, 5]})
    partita = idb.get_partita(p)
    assert partita["piazzamenti"] == {3: [None, 5]} and partita["nome"] == "Giovedì"
    q = idb.crea_nodo(ind, "quesito")
    idb.aggiungi_mossa(p, "forza_apri", q)
    idb.azzera_partita(p)
    assert idb.get_mosse(p) == [] and idb.get_partita(p)["piazzamenti"] == {}
    assert idb.get_grafo(ind)["nodi"]
    idb.elimina_partita(p)
    with pytest.raises(idb.NonTrovato):
        idb.get_partita(p)


def test_elenco(ind):
    idb.crea_nodo(ind, "prova")
    idb.crea_partita(ind, "A")
    [voce] = idb.elenca_indagini()
    assert (voce["titolo"], voce["numero_nodi"]) == ("Il furto", 1)
    assert [p["nome"] for p in voce["partite"]] == ["A"]


def test_tentativi_e_conseguenza(ind):
    q, az, p = (idb.crea_nodo(ind, t) for t in ("quesito", "azione", "prova"))
    estranea = idb.crea_nodo(idb.crea_indagine("Altra"), "azione")
    idb.aggiorna_nodo(q, tentativi=3, fallimento_id=az, scadenza=5, scadenza_id=az)
    letto = idb.get_grafo(ind)["nodi"][q]
    assert (letto["tentativi"], letto["fallimento_id"]) == (3, az)
    for campi in ({"tentativi": -1}, {"tentativi": 10}, {"tentativi": "3"}, {"fallimento_id": p},
                  {"fallimento_id": estranea}, {"fallimento_id": 999}, {"fallimento_id": "1"},
                  {"scadenza": -1}, {"scadenza": 100}, {"scadenza": True}, {"scadenza_id": p}, {"scadenza_id": 999}):
        with pytest.raises(idb.DatiNonValidi):
            idb.aggiorna_nodo(q, **campi)
    idb.elimina_nodo(az)
    assert idb.get_nodo(q)["fallimento_id"] is None


@pytest.mark.parametrize("versione", ["1_bivi", "2_esami"])
def test_un_database_precedente_si_converte(tmp_path, monkeypatch, versione):
    """Oggetti già collegati e partite in corso non devono perdere nulla."""
    percorso = tmp_path / "vecchio.db"
    conn = sqlite3.connect(percorso)
    with open(os.path.join(RADICE, "tests", "schemi", versione + ".sql"), encoding="utf-8") as f:
        conn.executescript(f.read())
    conn.executescript("""
        INSERT INTO indagini (titolo) VALUES ('Mia');
        INSERT INTO immagini (impronta, mime, dati) VALUES ('x', 'image/png', x'00');
        INSERT INTO nodi (indagine_id, tipo, titolo) VALUES (1, 'prova', 'Lama'), (1, 'quesito', 'Q');
        INSERT INTO scene (indagine_id, nome) VALUES (1, 'Studio');
        INSERT INTO oggetti_scena (scena_id, immagine_id, x, y, larghezza, altezza, nodo_id, dopo)
            VALUES (1, 1, .5, .5, .1, .1, 1, 'sparisce'), (1, 1, .5, .5, .1, .1, NULL, 'resta');
        INSERT INTO partite (indagine_id, nome, attiva) VALUES (1, 'G', 1);
        INSERT INTO mosse (partita_id, tipo, nodo_id) VALUES (1, 'completa', 1), (1, 'forza_blocca', 2);
        DELETE FROM mosse WHERE id = 2;
        INSERT INTO mosse (partita_id, tipo, nodo_id) VALUES (1, 'forza_apri', 2);
    """)
    conn.commit()
    conn.close()
    monkeypatch.setattr(db, "DB_PATH", str(percorso))
    for _ in range(2):                               # ripetere l'avvio non duplica
        db.applica_schema()
        import indagini_scene_db as sdb
        a, b = sdb.get_scene(1)[0]["oggetti"]
        assert [e["nodo_id"] for e in a["esami"]] == [1] and b["esami"] == []
        assert a["dopo"] == "sparisce" and a["esaminabile"] is True
        assert [(m["id"], m["tipo"], m["nodo_id"]) for m in idb.get_mosse(1)] == [
            (1, "completa", 1), (3, "forza_apri", 2)]
    assert idb.aggiungi_mossa(1, "fallito", 2) == 4   # gli id continuano da dove erano
    assert idb.aggiungi_mossa(1, "esame", None, oggetto_id=1) == 5
    sdb.elimina_oggetto(1)                           # l'azione resta contata
    assert idb.get_mosse(1)[-1]["oggetto_id"] is None
    assert a["scadenza"] == 0 and idb.get_nodo(2)["scadenza"] == 0
    assert idb.get_nodo(2)["tentativi"] == 0
