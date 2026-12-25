"""Le schede dei ritrovamenti: lettura, salvataggio con la foto, eliminazione."""
import hashlib

import db
import indagini_db as idb
from fascicoli import CAMPI, pulisci


class ModificatoAltrove(Exception):
    """La scheda è cambiata dopo l'apertura dell'editor. Messaggio già in italiano."""


def versione(scheda):
    """Cambia appena cambia qualunque cosa l'editor può riscrivere."""
    valori = [pulisci(scheda[c]) for c in CAMPI] + [scheda[c] for c in ("evento_id", "immagine_id", "visibile_giocatrice")]
    return hashlib.sha256(repr(valori).encode()).hexdigest()[:16]


def _scheda(conn, id_):
    return idb._riga(conn, "ritrovamenti", id_, "Questo ritrovamento")


def get_scheda(id_):
    """Il ritrovamento con i dati del suo evento, o None. Contiene il testo in chiaro:
    prima di mostrarlo passa sempre da fascicoli.per_vista."""
    return next((r for r in db.get_all_ritrovamenti() if r["id"] == id_), None)


def salva(id_, campi, evento_id, visibile, foto=None, togli_foto=False, aperta=None):
    """Crea (id_ None) o riscrive una scheda; restituisce il suo id.
    aperta: la versione che l'editor aveva davanti."""
    valori = {c: pulisci(campi.get(c)).strip() for c in CAMPI}
    with idb._connessione() as conn:
        conn.execute("BEGIN IMMEDIATE")
        if id_ is not None and versione(_scheda(conn, id_)) != aperta:
            raise ModificatoAltrove("Questo fascicolo è cambiato dopo che l'hai aperto, forse in un'altra scheda. "
                                    "Il tuo testo è ancora qui: copialo, ricarica la pagina e riportalo.")
        if not valori["nome"].strip("| "):
            raise idb.DatiNonValidi("Serve il nome dell'oggetto.")
        if evento_id is None or not conn.execute("SELECT 1 FROM eventi WHERE id = ?", (evento_id,)).fetchone():
            raise idb.DatiNonValidi("Scegli l'evento in cui è stato trovato.")
        valori.update(evento_id=evento_id, visibile_giocatrice=int(bool(visibile)))
        if foto:
            valori["immagine_id"] = idb._salva_immagine(conn, foto)
        elif togli_foto:
            valori["immagine_id"] = None
        if id_ is None:
            id_ = conn.execute(f"INSERT INTO ritrovamenti ({', '.join(valori)}) VALUES ({', '.join('?' * len(valori))})",
                               tuple(valori.values())).lastrowid
        else:
            conn.execute(f"UPDATE ritrovamenti SET {', '.join(f'{c} = ?' for c in valori)} WHERE id = ?",
                         (*valori.values(), id_))
            idb._elimina_immagini_orfane(conn)
    return id_


def cambia_campo(id_, campo, trasforma):
    """Riscrive un campo con trasforma(testo); se restituisce None non cambia nulla e torna False."""
    assert campo in CAMPI
    with idb._connessione() as conn:
        conn.execute("BEGIN IMMEDIATE")
        nuovo = trasforma(_scheda(conn, id_)[campo])
        if nuovo is not None:
            conn.execute(f"UPDATE ritrovamenti SET {campo} = ? WHERE id = ?", (nuovo, id_))
    return nuovo is not None


def mostra(id_, visibile):
    with idb._connessione() as conn:
        _scheda(conn, id_)
        conn.execute("UPDATE ritrovamenti SET visibile_giocatrice = ? WHERE id = ?", (int(visibile), id_))


def elimina(id_):
    with idb._connessione() as conn:
        conn.execute("DELETE FROM ritrovamenti WHERE id = ?", (id_,))
        idb._elimina_immagini_orfane(conn)


def solo_di_ritrovamenti(immagine_id):
    """True se la foto appartiene ai ritrovamenti e a nessuna indagine."""
    with idb._connessione() as conn:
        return bool(conn.execute(
            """SELECT EXISTS (SELECT 1 FROM ritrovamenti WHERE immagine_id = :i)
                  AND NOT EXISTS (SELECT 1 FROM nodi WHERE immagine_id = :i)
                  AND NOT EXISTS (SELECT 1 FROM scene WHERE sfondo_id = :i)
                  AND NOT EXISTS (SELECT 1 FROM oggetti_scena WHERE immagine_id = :i)""",
            {"i": immagine_id}).fetchone()[0])
