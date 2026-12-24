"""Lettura e scrittura delle scene e degli oggetti incollati sopra."""
import indagini_db as idb
from indagini_db import DatiNonValidi, _connessione, _coordinata, _intero, _riga

ADATTAMENTI = ("riempi", "adatta")
# Un oggetto può sporgere dalla tela, ma non perdersi lontano
POSIZIONE_MAX, DIMENSIONE_MAX = 5, 10
_BOOLEANI = ("specchio_x", "specchio_y", "bloccato", "esaminabile")


def _scena(conn, id_):
    return _riga(conn, "scene", id_, "Questa scena")


def _oggetto(conn, id_):
    return _riga(conn, "oggetti_scena", id_, "Questo oggetto")


def _esame(conn, id_):
    return _riga(conn, "esami", id_, "Questo esame")


def get_scene(indagine_id):
    """Le scene in ordine, ognuna con i suoi oggetti dal più basso al più alto.
    Ogni oggetto porta i propri esami."""
    with _connessione() as conn:
        idb._indagine(conn, indagine_id)
        scene = [{**dict(r), "oggetti": []} for r in conn.execute(
            "SELECT * FROM scene WHERE indagine_id = ? ORDER BY ordine, id", (indagine_id,))]
        per_id = {s["id"]: s for s in scene}
        for r in conn.execute(
                """SELECT o.* FROM oggetti_scena o JOIN scene s ON s.id = o.scena_id
                   WHERE s.indagine_id = ? ORDER BY o.livello, o.id""", (indagine_id,)):
            oggetto = {**dict(r), "esami": []}
            del oggetto["nodo_id"]
            for campo in _BOOLEANI:
                oggetto[campo] = bool(oggetto[campo])
            per_id[oggetto["scena_id"]]["oggetti"].append(oggetto)
        oggetti = {o["id"]: o for s in scene for o in s["oggetti"]}
        for r in conn.execute(
                """SELECT e.* FROM esami e JOIN oggetti_scena o ON o.id = e.oggetto_id
                   JOIN scene s ON s.id = o.scena_id WHERE s.indagine_id = ? ORDER BY e.id""", (indagine_id,)):
            oggetti[r["oggetto_id"]]["esami"].append(dict(r))
    return scene


def oggetti_per_motore(scene, viste=None):
    """Gli oggetti nella forma usata da indagini_motore.
    viste: {scena: azioni già passate quando è andata in onda}."""
    viste = viste or {}
    return [{**{c: o[c] for c in ("id", "compare", "dopo", "scadenza", "scadenza_id")},
             "nodi": [e["nodo_id"] for e in o["esami"] if e["nodo_id"] is not None],
             "vista": viste.get(s["id"])} for s in scene for o in s["oggetti"]]


def indagine_della_scena(id_):
    with _connessione() as conn:
        return _scena(conn, id_)["indagine_id"]


def indagine_dell_oggetto(id_):
    with _connessione() as conn:
        return _scena(conn, _oggetto(conn, id_)["scena_id"])["indagine_id"]


def indagine_dell_esame(id_):
    with _connessione() as conn:
        oggetto_id = _esame(conn, id_)["oggetto_id"]
    return indagine_dell_oggetto(oggetto_id)


# --- SCENE ---

def crea_scena(indagine_id, nome):
    nome = idb._testo_obbligatorio(nome, "Il nome della scena")
    with _connessione() as conn:
        idb._indagine(conn, indagine_id)
        return conn.execute(
            """INSERT INTO scene (indagine_id, nome, ordine) VALUES
               (?, ?, (SELECT COALESCE(MAX(ordine), -1) + 1 FROM scene WHERE indagine_id = ?))""",
            (indagine_id, nome, indagine_id)).lastrowid


def aggiorna_scena(id_, **campi):
    for campo, valore in campi.items():
        if campo == "nome":
            campi[campo] = idb._testo_obbligatorio(valore, "Il nome della scena")
        elif campo != "adattamento":
            raise DatiNonValidi(f"Il campo «{campo}» non si può modificare.")
        elif valore not in ADATTAMENTI:
            raise DatiNonValidi("Lo sfondo può riempire la tela o adattarsi.")
    with _connessione() as conn:
        _scena(conn, id_)
        _aggiorna(conn, "scene", id_, campi)


def _aggiorna(conn, tabella, id_, campi):
    if campi:
        assegnazioni = ", ".join(f"{c} = ?" for c in campi)
        conn.execute(f"UPDATE {tabella} SET {assegnazioni} WHERE id = ?", (*campi.values(), id_))


def elimina_scena(id_):
    with _connessione() as conn:
        _scena(conn, id_)
        conn.execute("DELETE FROM scene WHERE id = ?", (id_,))
        idb._elimina_immagini_orfane(conn)


def _controlla_ordine(ids, attuali):
    if not isinstance(ids, list) or not all(_intero(i) for i in ids) or sorted(ids) != sorted(attuali):
        raise DatiNonValidi("L'ordine non è valido: ricarica la pagina.")


def riordina_scene(indagine_id, ids):
    with _connessione() as conn:
        _controlla_ordine(ids, [r["id"] for r in conn.execute(
            "SELECT id FROM scene WHERE indagine_id = ?", (indagine_id,))])
        conn.executemany("UPDATE scene SET ordine = ? WHERE id = ?", list(enumerate(ids)))


def imposta_sfondo(scena_id, dati):
    """Sostituisce lo sfondo; con None lo toglie."""
    with _connessione() as conn:
        _scena(conn, scena_id)
        immagine_id = None if dati is None else idb._salva_immagine(conn, dati)
        conn.execute("UPDATE scene SET sfondo_id = ? WHERE id = ?", (immagine_id, scena_id))
        idb._elimina_immagini_orfane(conn)


# --- OGGETTI ---

def _posizione(v):
    return _coordinata(v) and abs(v) <= POSIZIONE_MAX


def _dimensione(v):
    return _coordinata(v) and 0 < v <= DIMENSIONE_MAX


_CAMPI_OGGETTO = {
    "x": (_posizione, "La posizione non è valida."),
    "y": (_posizione, "La posizione non è valida."),
    "larghezza": (_dimensione, "Le dimensioni non sono valide."),
    "altezza": (_dimensione, "Le dimensioni non sono valide."),
    "rotazione": (_coordinata, "La rotazione non è valida."),
    "opacita": (lambda v: _coordinata(v) and 0 <= v <= 1, "L'opacità va da 0 a 1."),
    "compare": (lambda v: v in ("sempre", "disponibile"), "La scelta su quando compare non è valida."),
    "dopo": (lambda v: v in ("resta", "sparisce"), "La scelta su cosa succede dopo il clic non è valida."),
    "nome": (lambda v: isinstance(v, str), "Il nome non è valido."),
    "descrizione": (lambda v: isinstance(v, str), "La descrizione non è valida."),
    **idb.CAMPI_SCADENZA,
    **{c: (lambda v: isinstance(v, bool), "Il valore non è valido.") for c in _BOOLEANI},
}


_CAMPI_ESAME = {
    **{c: (lambda v: isinstance(v, str), "Il testo non è valido.") for c in ("richiesta", "nota", "risultato")},
    "nodo_id": (lambda v: v is None or _intero(v), "Ciò che si ottiene non è valido."),
}


def _controlla_campi(campi, ammessi=None):
    ammessi = ammessi or _CAMPI_OGGETTO
    for campo, valore in campi.items():
        if campo not in ammessi:
            raise DatiNonValidi(f"Il campo «{campo}» non si può modificare.")
        valido, messaggio = ammessi[campo]
        if not valido(valore):
            raise DatiNonValidi(messaggio)


_LIVELLO_IN_CIMA = "(SELECT COALESCE(MAX(livello), -1) + 1 FROM oggetti_scena WHERE scena_id = ?)"


def crea_oggetto(scena_id, dati, x, y, larghezza, altezza):
    _controlla_campi({"x": x, "y": y, "larghezza": larghezza, "altezza": altezza})
    with _connessione() as conn:
        _scena(conn, scena_id)
        immagine_id = idb._salva_immagine(conn, dati)
        return conn.execute(
            f"""INSERT INTO oggetti_scena (scena_id, immagine_id, x, y, larghezza, altezza, livello)
                VALUES (?, ?, ?, ?, ?, ?, {_LIVELLO_IN_CIMA})""",
            (scena_id, immagine_id, x, y, larghezza, altezza, scena_id)).lastrowid


def aggiorna_oggetto(id_, **campi):
    _controlla_campi(campi)
    with _connessione() as conn:
        indagine_id = _scena(conn, _oggetto(conn, id_)["scena_id"])["indagine_id"]
        idb._controlla_conseguenze(conn, indagine_id, campi)
        _aggiorna(conn, "oggetti_scena", id_, campi)


def elimina_oggetto(id_):
    with _connessione() as conn:
        _oggetto(conn, id_)
        conn.execute("DELETE FROM oggetti_scena WHERE id = ?", (id_,))
        idb._elimina_immagini_orfane(conn)


def duplica_oggetto(id_):
    """Una copia in primo piano, spostata di poco e senza esami."""
    with _connessione() as conn:
        o = _oggetto(conn, id_)
        return conn.execute(
            f"""INSERT INTO oggetti_scena (scena_id, immagine_id, x, y, larghezza, altezza, rotazione,
                                           specchio_x, specchio_y, opacita, nome, descrizione, esaminabile, livello)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, {_LIVELLO_IN_CIMA})""",
            (o["scena_id"], o["immagine_id"], min(o["x"] + 0.03, POSIZIONE_MAX), min(o["y"] + 0.03, POSIZIONE_MAX),
             o["larghezza"], o["altezza"], o["rotazione"], o["specchio_x"], o["specchio_y"], o["opacita"],
             o["nome"], o["descrizione"], o["esaminabile"], o["scena_id"])).lastrowid


def riordina_oggetti(scena_id, ids):
    with _connessione() as conn:
        _scena(conn, scena_id)
        _controlla_ordine(ids, [r["id"] for r in conn.execute(
            "SELECT id FROM oggetti_scena WHERE scena_id = ?", (scena_id,))])
        conn.executemany("UPDATE oggetti_scena SET livello = ? WHERE id = ?", list(enumerate(ids)))


def oggetto_come_sfondo(id_):
    with _connessione() as conn:
        o = _oggetto(conn, id_)
        conn.execute("UPDATE scene SET sfondo_id = ? WHERE id = ?", (o["immagine_id"], o["scena_id"]))
        conn.execute("DELETE FROM oggetti_scena WHERE id = ?", (id_,))
        idb._elimina_immagini_orfane(conn)


# --- ESAMI ---

def crea_esame(oggetto_id):
    with _connessione() as conn:
        _oggetto(conn, oggetto_id)
        return conn.execute("INSERT INTO esami (oggetto_id) VALUES (?)", (oggetto_id,)).lastrowid


def get_esame(id_):
    with _connessione() as conn:
        return _esame(conn, id_)


def elimina_esame(id_):
    with _connessione() as conn:
        _esame(conn, id_)
        conn.execute("DELETE FROM esami WHERE id = ?", (id_,))


def aggiorna_esame(id_, **campi):
    _controlla_campi(campi, _CAMPI_ESAME)
    with _connessione() as conn:
        oggetto = _oggetto(conn, _esame(conn, id_)["oggetto_id"])
        if campi.get("nodo_id") is not None:
            nodo = conn.execute("SELECT * FROM nodi WHERE id = ?", (campi["nodo_id"],)).fetchone()
            if (nodo is None or nodo["tipo"] not in ("prova", "azione")
                    or nodo["indagine_id"] != _scena(conn, oggetto["scena_id"])["indagine_id"]):
                raise DatiNonValidi("Un esame può dare una prova o un'azione di questa indagine.")
            if nodo["tipo"] == "prova" and nodo["immagine_id"] is None:
                # Così la prova ha una foto anche in archivio e sul tabellone
                conn.execute("UPDATE nodi SET immagine_id = ? WHERE id = ?", (oggetto["immagine_id"], nodo["id"]))
        _aggiorna(conn, "esami", id_, campi)


def prova_da_esame(id_):
    """Crea una prova con l'immagine dell'oggetto e la assegna all'esame."""
    with _connessione() as conn:
        esame = _esame(conn, id_)
        if esame["nodo_id"] is not None:
            raise DatiNonValidi("Questo esame dà già qualcosa.")
        o = _oggetto(conn, esame["oggetto_id"])
        indagine_id = _scena(conn, o["scena_id"])["indagine_id"]
        # Nel grafo va in fondo alla prima colonna, sotto le carte che ci sono già
        posto = conn.execute("SELECT MIN(x) AS x, MAX(y) AS y FROM nodi WHERE indagine_id = ?",
                             (indagine_id,)).fetchone()
        x, y = (0, 0) if posto["x"] is None else (posto["x"], posto["y"] + 200)
        nodo_id = conn.execute(
            "INSERT INTO nodi (indagine_id, tipo, immagine_id, x, y) VALUES (?, 'prova', ?, ?, ?)",
            (indagine_id, o["immagine_id"], x, y)).lastrowid
        conn.execute("UPDATE esami SET nodo_id = ? WHERE id = ?", (nodo_id, id_))
        return nodo_id
