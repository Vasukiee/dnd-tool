"""Lettura e scrittura delle indagini a bivi, con la validazione dei dati."""
import hashlib
import json
import math
from contextlib import contextmanager

import db
from indagini_motore import SPAZI_MAX, SPAZI_MIN, TIPI_NODO

TENTATIVI_MAX = 9
SCADENZA_MAX = 99
MAX_IMMAGINE = 15 * 1024 * 1024
TIPI_COLLEGAMENTO = ("apre", "blocca")
TIPI_ESITO = ("ipotesi", "soluzione")


class NonTrovato(Exception):
    """Un elemento richiesto non esiste (più). Messaggio già in italiano."""


class DatiNonValidi(Exception):
    """I dati ricevuti non sono accettabili. Messaggio già in italiano."""


@contextmanager
def _connessione():
    """Conferma alla fine, annulla tutto se qualcosa va storto."""
    conn = db.get_connection()
    try:
        with conn:
            yield conn
    finally:
        conn.close()


def _riga(conn, tabella, id_, nome):
    riga = conn.execute(f"SELECT * FROM {tabella} WHERE id = ?", (id_,)).fetchone()
    if riga is None:
        raise NonTrovato(f"{nome} non esiste più.")
    return dict(riga)


def _indagine(conn, id_):
    return _riga(conn, "indagini", id_, "Questa indagine")


def _nodo(conn, id_):
    return _riga(conn, "nodi", id_, "Questo nodo")


def _combinazione(conn, id_):
    return _riga(conn, "combinazioni", id_, "Questa combinazione")


def _partita(conn, id_):
    return _riga(conn, "partite", id_, "Questa partita")


def _testo_obbligatorio(valore, campo):
    valore = valore.strip() if isinstance(valore, str) else ""
    if not valore:
        raise DatiNonValidi(f"{campo} non può essere vuoto.")
    return valore


# --- INDAGINI ---

def crea_indagine(titolo, descrizione=""):
    titolo = _testo_obbligatorio(titolo, "Il titolo")
    with _connessione() as conn:
        return conn.execute("INSERT INTO indagini (titolo, descrizione) VALUES (?, ?)",
                            (titolo, descrizione.strip())).lastrowid


def aggiorna_indagine(id_, titolo, descrizione):
    titolo = _testo_obbligatorio(titolo, "Il titolo")
    with _connessione() as conn:
        _indagine(conn, id_)
        conn.execute("UPDATE indagini SET titolo = ?, descrizione = ? WHERE id = ?",
                     (titolo, descrizione.strip(), id_))


def elimina_indagine(id_):
    with _connessione() as conn:
        _indagine(conn, id_)
        conn.execute("DELETE FROM indagini WHERE id = ?", (id_,))
        _elimina_immagini_orfane(conn)


def elenca_indagini():
    with _connessione() as conn:
        indagini = [dict(r) for r in conn.execute(
            """SELECT indagini.*, (SELECT COUNT(*) FROM nodi WHERE indagine_id = indagini.id) AS numero_nodi
               FROM indagini ORDER BY id DESC""")]
        partite = {}
        for p in conn.execute("SELECT id, indagine_id, nome, attiva FROM partite ORDER BY id"):
            partite.setdefault(p["indagine_id"], []).append(dict(p))
    for i in indagini:
        i["partite"] = partite.get(i["id"], [])
    return indagini


def get_indagine(id_):
    with _connessione() as conn:
        return _indagine(conn, id_)


def get_grafo(indagine_id):
    """Il grafo completo, nella forma usata da indagini_motore."""
    with _connessione() as conn:
        _indagine(conn, indagine_id)
        nodi = {r["id"]: dict(r) for r in conn.execute(
            "SELECT * FROM nodi WHERE indagine_id = ? ORDER BY id", (indagine_id,))}
        combinazioni = {r["id"]: {**dict(r), "prove": []} for r in conn.execute(
            """SELECT c.* FROM combinazioni c JOIN nodi n ON n.id = c.quesito_id
               WHERE n.indagine_id = ? ORDER BY c.id""", (indagine_id,))}
        for r in conn.execute(
                """SELECT cp.* FROM combinazioni_prove cp
                   JOIN combinazioni c ON c.id = cp.combinazione_id
                   JOIN nodi n ON n.id = c.quesito_id
                   WHERE n.indagine_id = ? ORDER BY cp.prova_id""", (indagine_id,)):
            combinazioni[r["combinazione_id"]]["prove"].append(r["prova_id"])
        collegamenti = [dict(r) for r in conn.execute(
            "SELECT * FROM collegamenti WHERE indagine_id = ? ORDER BY id", (indagine_id,))]
    return {"nodi": nodi, "combinazioni": combinazioni, "collegamenti": collegamenti}


# --- NODI ---

def _intero(valore):
    return isinstance(valore, int) and not isinstance(valore, bool)


def _coordinata(valore):
    return (isinstance(valore, (int, float)) and not isinstance(valore, bool)
            and math.isfinite(valore))


# Valgono sia per i quesiti sia per gli oggetti in scena
CAMPI_SCADENZA = {
    "scadenza": (lambda v: _intero(v) and 0 <= v <= SCADENZA_MAX,
                 f"Le azioni vanno da 1 a {SCADENZA_MAX}, oppure 0 perché non sparisca mai."),
    "scadenza_id": (lambda v: v is None or _intero(v), "La conseguenza non è valida."),
}


def _controlla_conseguenze(conn, indagine_id, campi):
    for campo in ("fallimento_id", "scadenza_id"):
        if campi.get(campo) is None:
            continue
        azione = conn.execute("SELECT tipo, indagine_id FROM nodi WHERE id = ?", (campi[campo],)).fetchone()
        if azione is None or tuple(azione) != ("azione", indagine_id):
            raise DatiNonValidi("La conseguenza dev'essere un'azione di questa indagine.")


_CAMPI_NODO = {
    "titolo": (lambda v: isinstance(v, str), "Il titolo non è valido."),
    "testo": (lambda v: isinstance(v, str), "Il testo non è valido."),
    "spazi": (lambda v: _intero(v) and SPAZI_MIN <= v <= SPAZI_MAX,
              f"Gli spazi vanno da {SPAZI_MIN} a {SPAZI_MAX}."),
    "esito_tipo": (lambda v: v in TIPI_ESITO, "Il tipo di esito non è valido."),
    "segreta": (lambda v: isinstance(v, bool), "Il valore di «segreta» non è valido."),
    "tentativi": (lambda v: _intero(v) and 0 <= v <= TENTATIVI_MAX,
                  f"I tentativi vanno da 1 a {TENTATIVI_MAX}, oppure 0 per non limitarli."),
    "fallimento_id": (lambda v: v is None or _intero(v), "La conseguenza non è valida."),
    **CAMPI_SCADENZA,
    "x": (_coordinata, "La posizione non è valida."),
    "y": (_coordinata, "La posizione non è valida."),
}


def _controlla_campi_nodo(campi):
    for campo, valore in campi.items():
        if campo not in _CAMPI_NODO:
            raise DatiNonValidi(f"Il campo «{campo}» non si può modificare.")
        valido, messaggio = _CAMPI_NODO[campo]
        if not valido(valore):
            raise DatiNonValidi(messaggio)


def crea_nodo(indagine_id, tipo, titolo="", x=0, y=0):
    if tipo not in TIPI_NODO:
        raise DatiNonValidi("Il tipo di nodo non è valido.")
    _controlla_campi_nodo({"titolo": titolo, "x": x, "y": y})
    with _connessione() as conn:
        _indagine(conn, indagine_id)
        return conn.execute(
            "INSERT INTO nodi (indagine_id, tipo, titolo, x, y) VALUES (?, ?, ?, ?, ?)",
            (indagine_id, tipo, titolo, x, y)).lastrowid


def aggiorna_nodo(id_, **campi):
    _controlla_campi_nodo(campi)
    with _connessione() as conn:
        nodo = _nodo(conn, id_)
        _controlla_conseguenze(conn, nodo["indagine_id"], campi)
        if campi:
            assegnazioni = ", ".join(f"{c} = ?" for c in campi)
            conn.execute(f"UPDATE nodi SET {assegnazioni} WHERE id = ?", (*campi.values(), id_))


def get_nodo(id_):
    with _connessione() as conn:
        return _nodo(conn, id_)


def conta_mosse_nodo(id_):
    """Mosse già giocate che sparirebbero eliminando il nodo."""
    with _connessione() as conn:
        return conn.execute("SELECT COUNT(*) FROM mosse WHERE nodo_id = ?", (id_,)).fetchone()[0]


def elimina_nodo(id_):
    with _connessione() as conn:
        _nodo(conn, id_)
        conn.execute("DELETE FROM nodi WHERE id = ?", (id_,))
        _elimina_immagini_orfane(conn)


# --- COMBINAZIONI ---

def crea_combinazione(quesito_id):
    with _connessione() as conn:
        if _nodo(conn, quesito_id)["tipo"] != "quesito":
            raise DatiNonValidi("Solo i quesiti hanno combinazioni.")
        return conn.execute("INSERT INTO combinazioni (quesito_id) VALUES (?)",
                            (quesito_id,)).lastrowid


def get_combinazione(id_):
    with _connessione() as conn:
        return _combinazione(conn, id_)


def aggiorna_combinazione(id_, testo=None, prove=None):
    with _connessione() as conn:
        combinazione = _combinazione(conn, id_)
        if testo is not None:
            if not isinstance(testo, str):
                raise DatiNonValidi("Il testo della deduzione non è valido.")
            conn.execute("UPDATE combinazioni SET testo = ? WHERE id = ?", (testo, id_))
        if prove is not None:
            _controlla_prove(conn, combinazione, prove)
            conn.execute("DELETE FROM combinazioni_prove WHERE combinazione_id = ?", (id_,))
            conn.executemany("INSERT INTO combinazioni_prove VALUES (?, ?)", [(id_, p) for p in prove])


def _controlla_prove(conn, combinazione, prove):
    if not isinstance(prove, list) or not all(_intero(p) for p in prove):
        raise DatiNonValidi("L'elenco delle prove non è valido.")
    if len(set(prove)) != len(prove):
        raise DatiNonValidi("La stessa prova compare due volte.")
    quesito = _nodo(conn, combinazione["quesito_id"])
    ammesse = {r["id"] for r in conn.execute(
        "SELECT id FROM nodi WHERE indagine_id = ? AND tipo = 'prova'", (quesito["indagine_id"],))}
    if not set(prove) <= ammesse:
        raise DatiNonValidi("Una combinazione può contenere solo prove di questa indagine.")
    if len(prove) != quesito["spazi"]:
        return   # ancora in costruzione: la segnala l'avviso dell'editor
    altre = {}
    for r in conn.execute(
            """SELECT cp.* FROM combinazioni_prove cp JOIN combinazioni c ON c.id = cp.combinazione_id
               WHERE c.quesito_id = ? AND c.id <> ?""", (quesito["id"], combinazione["id"])):
        altre.setdefault(r["combinazione_id"], set()).add(r["prova_id"])
    if set(prove) in altre.values():
        raise DatiNonValidi("Un'altra combinazione di questo quesito usa già le stesse prove.")


def conta_mosse_combinazione(id_):
    """Mosse già giocate che sparirebbero eliminando la combinazione."""
    with _connessione() as conn:
        return conn.execute("SELECT COUNT(*) FROM mosse WHERE combinazione_id = ?", (id_,)).fetchone()[0]


def elimina_combinazione(id_):
    with _connessione() as conn:
        _combinazione(conn, id_)
        conn.execute("DELETE FROM combinazioni WHERE id = ?", (id_,))


# --- COLLEGAMENTI ---

def _controlla_tipo_collegamento(tipo):
    if tipo not in TIPI_COLLEGAMENTO:
        raise DatiNonValidi("Un collegamento può solo aprire o bloccare.")


def collega(indagine_id, a_nodo, tipo, da_nodo=None, da_combinazione=None):
    """Crea il collegamento; se quei due punti sono già collegati ne cambia il tipo."""
    _controlla_tipo_collegamento(tipo)
    if (da_nodo is None) == (da_combinazione is None):
        raise DatiNonValidi("Il collegamento deve avere una sola origine.")
    with _connessione() as conn:
        if da_combinazione is not None:
            origine = _nodo(conn, _combinazione(conn, da_combinazione)["quesito_id"])
        else:
            origine = _nodo(conn, da_nodo)
            if origine["tipo"] == "quesito":
                raise DatiNonValidi("Da un quesito si parte da una delle sue combinazioni.")
        destinazione = _nodo(conn, a_nodo)
        if not (origine["indagine_id"] == destinazione["indagine_id"] == indagine_id):
            raise DatiNonValidi("I due nodi non appartengono alla stessa indagine.")
        if origine["id"] == destinazione["id"]:
            raise DatiNonValidi("Un nodo non può collegarsi a sé stesso.")
        esistente = conn.execute(
            "SELECT id FROM collegamenti WHERE a_nodo = ? AND da_nodo IS ? AND da_combinazione IS ?",
            (a_nodo, da_nodo, da_combinazione)).fetchone()
        if esistente:
            conn.execute("UPDATE collegamenti SET tipo = ? WHERE id = ?", (tipo, esistente["id"]))
            return esistente["id"]
        return conn.execute(
            """INSERT INTO collegamenti (indagine_id, da_nodo, da_combinazione, a_nodo, tipo)
               VALUES (?, ?, ?, ?, ?)""",
            (indagine_id, da_nodo, da_combinazione, a_nodo, tipo)).lastrowid


def get_collegamento(id_):
    with _connessione() as conn:
        return _riga(conn, "collegamenti", id_, "Questo collegamento")


def aggiorna_collegamento(id_, tipo):
    _controlla_tipo_collegamento(tipo)
    with _connessione() as conn:
        _riga(conn, "collegamenti", id_, "Questo collegamento")
        conn.execute("UPDATE collegamenti SET tipo = ? WHERE id = ?", (tipo, id_))


def elimina_collegamento(id_):
    with _connessione() as conn:
        _riga(conn, "collegamenti", id_, "Questo collegamento")
        conn.execute("DELETE FROM collegamenti WHERE id = ?", (id_,))


# --- IMMAGINI ---

def _riconosci_formato(dati):
    if dati.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if dati.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if dati.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    if dati[:4] == b"RIFF" and dati[8:12] == b"WEBP":
        return "image/webp"
    return None


def _salva_immagine(conn, dati):
    if len(dati) > MAX_IMMAGINE:
        raise DatiNonValidi("L'immagine supera i 15 MB.")
    mime = _riconosci_formato(dati)
    if mime is None:
        raise DatiNonValidi("Il file non è un'immagine PNG, JPEG, WebP o GIF.")
    impronta = hashlib.sha256(dati).hexdigest()
    esistente = conn.execute("SELECT id FROM immagini WHERE impronta = ?", (impronta,)).fetchone()
    if esistente:
        return esistente["id"]
    return conn.execute("INSERT INTO immagini (impronta, mime, dati) VALUES (?, ?, ?)",
                        (impronta, mime, dati)).lastrowid


def _elimina_immagini_orfane(conn):
    conn.execute("""DELETE FROM immagini WHERE id NOT IN (
                        SELECT immagine_id FROM nodi WHERE immagine_id IS NOT NULL
                        UNION SELECT sfondo_id FROM scene WHERE sfondo_id IS NOT NULL
                        UNION SELECT immagine_id FROM ritrovamenti WHERE immagine_id IS NOT NULL
                        UNION SELECT immagine_id FROM oggetti_scena)""")


def imposta_immagine_nodo(nodo_id, dati):
    """Sostituisce l'immagine del nodo; con None la toglie."""
    with _connessione() as conn:
        _nodo(conn, nodo_id)
        immagine_id = None if dati is None else _salva_immagine(conn, dati)
        conn.execute("UPDATE nodi SET immagine_id = ? WHERE id = ?", (immagine_id, nodo_id))
        _elimina_immagini_orfane(conn)
        return immagine_id


def get_immagine(id_):
    with _connessione() as conn:
        riga = conn.execute("SELECT mime, dati FROM immagini WHERE id = ?", (id_,)).fetchone()
        return dict(riga) if riga else None


# --- PARTITE ---

def _attiva(conn, id_):
    conn.execute("UPDATE partite SET attiva = 0 WHERE attiva = 1")
    conn.execute("UPDATE partite SET attiva = 1 WHERE id = ?", (id_,))


def crea_partita(indagine_id, nome):
    """La partita nuova diventa subito quella attiva."""
    nome = _testo_obbligatorio(nome, "Il nome della partita")
    with _connessione() as conn:
        _indagine(conn, indagine_id)
        id_ = conn.execute("INSERT INTO partite (indagine_id, nome) VALUES (?, ?)",
                           (indagine_id, nome)).lastrowid
        _attiva(conn, id_)
        return id_


def attiva_partita(id_):
    with _connessione() as conn:
        _partita(conn, id_)
        _attiva(conn, id_)


def rinomina_partita(id_, nome):
    nome = _testo_obbligatorio(nome, "Il nome della partita")
    with _connessione() as conn:
        _partita(conn, id_)
        conn.execute("UPDATE partite SET nome = ? WHERE id = ?", (nome, id_))


def elimina_partita(id_):
    with _connessione() as conn:
        _partita(conn, id_)
        conn.execute("DELETE FROM partite WHERE id = ?", (id_,))


def get_partita(id_):
    with _connessione() as conn:
        partita = _partita(conn, id_)
    # Il JSON ha solo chiavi di testo: qui tornano id di quesiti
    partita["piazzamenti"] = {int(q): prove for q, prove in json.loads(partita["piazzamenti"]).items()}
    partita["live"] = json.loads(partita["live"])
    return partita


def get_partita_attiva():
    """Id della partita in onda, o None."""
    with _connessione() as conn:
        riga = conn.execute("SELECT id FROM partite WHERE attiva = 1").fetchone()
        return riga["id"] if riga else None


def riepilogo_partita_attiva():
    """Partita e indagine in corso, per il sommario; None se non ce n'è una."""
    with _connessione() as conn:
        riga = conn.execute("""SELECT p.id, p.nome, i.id AS indagine_id, i.titolo,
                                      (SELECT COUNT(*) FROM mosse WHERE partita_id = p.id) AS mosse
                               FROM partite p JOIN indagini i ON i.id = p.indagine_id WHERE p.attiva = 1""").fetchone()
        return dict(riga) if riga else None


def salva_live(id_, live):
    with _connessione() as conn:
        conn.execute("UPDATE partite SET live = ? WHERE id = ?", (json.dumps(live), id_))


def salva_piazzamenti(id_, piazzamenti):
    with _connessione() as conn:
        _partita(conn, id_)
        conn.execute("UPDATE partite SET piazzamenti = ? WHERE id = ?", (json.dumps(piazzamenti), id_))


def get_mosse(partita_id):
    with _connessione() as conn:
        return [dict(r) for r in conn.execute(
            "SELECT * FROM mosse WHERE partita_id = ? ORDER BY id", (partita_id,))]


def aggiungi_mossa(partita_id, tipo, nodo_id, combinazione_id=None, oggetto_id=None):
    with _connessione() as conn:
        _partita(conn, partita_id)
        return conn.execute(
            "INSERT INTO mosse (partita_id, tipo, nodo_id, combinazione_id, oggetto_id) VALUES (?, ?, ?, ?, ?)",
            (partita_id, tipo, nodo_id, combinazione_id, oggetto_id)).lastrowid


def elimina_mossa(id_):
    with _connessione() as conn:
        conn.execute("DELETE FROM mosse WHERE id = ?", (id_,))


def azzera_partita(id_):
    with _connessione() as conn:
        _partita(conn, id_)
        conn.execute("DELETE FROM mosse WHERE partita_id = ?", (id_,))
        conn.execute("UPDATE partite SET piazzamenti = '{}', live = '{}' WHERE id = ?", (id_,))
