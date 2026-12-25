"""Pagine e chiamate delle indagini a bivi. Riservate alla vista Master."""
from flask import (Blueprint, Response, current_app, flash, redirect, render_template,
                   request, url_for)

import indagini_db as idb
import indagini_motore as motore
import indagini_partita as gioco
import indagini_scene_db as sdb
from indagini_partita import Conflitto
from ritrovamenti_db import solo_di_ritrovamenti

blueprint = Blueprint("indagini", __name__, url_prefix="/indagini")

# --- ACCESSO ED ERRORI ---

# Pagine e moduli: gli errori diventano un messaggio nell'elenco, non JSON
_PAGINE = {"lista", "editor", "pagina_scene", "regia", "nuova", "salva_dati", "elimina",
           "nuova_partita", "gioca", "rinomina_partita", "elimina_partita"}
# La finestra trasmessa funziona anche in vista giocatori: mostra solo ciò che
# il gruppo ha scoperto (vedi indagini_live.py)
_APERTE_A_TUTTI = {"live", "stato_live", "clic_live", "piazza_live", "conferma_live",
                   "inquadra_live", "fuoco_live", "chiudi_live", "immagine"}


def _nome_endpoint():
    return (request.endpoint or "").rpartition(".")[2]


def _e_pagina():
    return _nome_endpoint() in _PAGINE


@blueprint.before_request
def _solo_master():
    if not current_app.config["MODALITA_GIOCATRICE"]() or _nome_endpoint() in _APERTE_A_TUTTI:
        return None
    if _e_pagina() and request.method == "GET":
        return redirect(url_for("sblocca_modalita") + "?next=" + request.path)
    return {"errore": "Serve la vista Master: sblocca con la password e riprova."}, 403


def _risposta_errore(messaggio, codice, **extra):
    if _e_pagina():
        flash(messaggio)
        return redirect(url_for("indagini.lista"))
    return {"errore": messaggio, **extra}, codice


@blueprint.errorhandler(idb.NonTrovato)
def _non_trovato(e):
    return _risposta_errore(str(e), 404)


@blueprint.errorhandler(OverflowError)
def _id_fuori_scala(_):
    return _risposta_errore("Questo elemento non esiste.", 404)


@blueprint.errorhandler(idb.DatiNonValidi)
def _dati_non_validi(e):
    return _risposta_errore(str(e), 400)


@blueprint.errorhandler(Conflitto)
def _conflitto(e):
    return _risposta_errore(str(e), 409, **e.extra)


def corpo_json():
    corpo = request.get_json(silent=True)
    if not isinstance(corpo, dict):
        raise idb.DatiNonValidi("La richiesta non è leggibile.")
    return corpo


def intero(corpo, campo, facoltativo=False):
    valore = corpo.get(campo)
    if valore is None and facoltativo:
        return None
    if not isinstance(valore, int) or isinstance(valore, bool):
        raise idb.DatiNonValidi(f"Il campo «{campo}» manca o non è valido.")
    return valore


def ids_oggetti(corpo):
    ids = corpo.get("oggetti")
    if not isinstance(ids, list) or not all(isinstance(i, int) for i in ids):
        raise idb.DatiNonValidi("L'elenco degli oggetti non è valido.")
    return ids


def dati_piazzamento(corpo):
    return (intero(corpo, "quesito_id"), intero(corpo, "spazio"),
            intero(corpo, "prova_id", facoltativo=True))


def corpo_immagine():
    # Si controlla prima di leggere, per non caricare in memoria file enormi
    if (request.content_length or 0) > idb.MAX_IMMAGINE:
        raise idb.DatiNonValidi("L'immagine supera i 15 MB.")
    return request.get_data()


# --- ELENCO ---

@blueprint.route("/")
def lista():
    return render_template("indagini/lista.html", active="indagini", indagini=idb.elenca_indagini())


@blueprint.route("/nuova", methods=["POST"])
def nuova():
    id_ = idb.crea_indagine(request.form.get("titolo", ""), request.form.get("descrizione", ""))
    return redirect(url_for("indagini.editor", indagine_id=id_))


@blueprint.route("/<int:indagine_id>/dati", methods=["POST"])
def salva_dati(indagine_id):
    idb.aggiorna_indagine(indagine_id, request.form.get("titolo", ""), request.form.get("descrizione", ""))
    flash("Indagine aggiornata.")
    return redirect(url_for("indagini.lista"))


@blueprint.route("/<int:indagine_id>/elimina", methods=["POST"])
def elimina(indagine_id):
    idb.elimina_indagine(indagine_id)
    flash("Indagine eliminata.")
    return redirect(url_for("indagini.lista"))


# --- EDITOR ---

def _risposta_grafo(indagine_id, **extra):
    scene = sdb.get_scene(indagine_id)
    grafo = {**idb.get_grafo(indagine_id), "oggetti": sdb.oggetti_per_motore(scene)}
    in_scena = {e["nodo_id"] for s in scene for o in s["oggetti"] for e in o["esami"]} if scene else None
    return {**gioco.grafo_in_liste(grafo), "avvisi": motore.avvisi(grafo, in_scena), **extra}


def _indagine_della_combinazione(combinazione_id):
    return idb.get_nodo(idb.get_combinazione(combinazione_id)["quesito_id"])["indagine_id"]


def _chiedi_conferma_se_giocato(mosse):
    """Eliminare qualcosa di già giocato cambia le partite in corso."""
    if mosse and request.args.get("conferma") != "1":
        raise Conflitto("Questo elemento è già stato usato in una partita.", mosse=mosse)


@blueprint.route("/<int:indagine_id>/editor")
def editor(indagine_id):
    return render_template("indagini/editor.html", active="indagini",
                           indagine=idb.get_indagine(indagine_id), grafo=_risposta_grafo(indagine_id))


@blueprint.route("/<int:indagine_id>/grafo")
def leggi_grafo(indagine_id):
    return _risposta_grafo(indagine_id)


@blueprint.route("/<int:indagine_id>/nodi", methods=["POST"])
def crea_nodo(indagine_id):
    corpo = corpo_json()
    id_ = idb.crea_nodo(indagine_id, corpo.get("tipo"), corpo.get("titolo", ""),
                        corpo.get("x", 0), corpo.get("y", 0))
    return _risposta_grafo(indagine_id, id=id_)


@blueprint.route("/nodi/<int:nodo_id>", methods=["PATCH"])
def modifica_nodo(nodo_id):
    idb.aggiorna_nodo(nodo_id, **corpo_json())
    return _risposta_grafo(idb.get_nodo(nodo_id)["indagine_id"])


@blueprint.route("/nodi/<int:nodo_id>", methods=["DELETE"])
def elimina_nodo(nodo_id):
    indagine_id = idb.get_nodo(nodo_id)["indagine_id"]
    _chiedi_conferma_se_giocato(idb.conta_mosse_nodo(nodo_id))
    idb.elimina_nodo(nodo_id)
    return _risposta_grafo(indagine_id)


@blueprint.route("/nodi/<int:nodo_id>/immagine", methods=["PUT", "DELETE"])
def immagine_nodo(nodo_id):
    indagine_id = idb.get_nodo(nodo_id)["indagine_id"]
    if request.method == "DELETE":
        idb.imposta_immagine_nodo(nodo_id, None)
    else:
        idb.imposta_immagine_nodo(nodo_id, corpo_immagine())
    return _risposta_grafo(indagine_id)


@blueprint.route("/immagini/<int:immagine_id>")
def immagine(immagine_id):
    img = idb.get_immagine(immagine_id)
    # Le foto dei ritrovamenti si aprono solo da lì, dove si controlla se sono visibili
    if img is None or solo_di_ritrovamenti(immagine_id):
        raise idb.NonTrovato("Questa immagine non esiste più.")
    # Gli id non si riusano (AUTOINCREMENT), quindi il contenuto non cambia mai
    return Response(img["dati"], mimetype=img["mime"], headers={
        "Cache-Control": "private, max-age=31536000, immutable",
        "X-Content-Type-Options": "nosniff",
    })


@blueprint.route("/nodi/<int:nodo_id>/combinazioni", methods=["POST"])
def crea_combinazione(nodo_id):
    id_ = idb.crea_combinazione(nodo_id)
    return _risposta_grafo(idb.get_nodo(nodo_id)["indagine_id"], id=id_)


@blueprint.route("/combinazioni/<int:combinazione_id>", methods=["PATCH"])
def modifica_combinazione(combinazione_id):
    corpo = corpo_json()
    idb.aggiorna_combinazione(combinazione_id, testo=corpo.get("testo"), prove=corpo.get("prove"))
    return _risposta_grafo(_indagine_della_combinazione(combinazione_id))


@blueprint.route("/combinazioni/<int:combinazione_id>", methods=["DELETE"])
def elimina_combinazione(combinazione_id):
    indagine_id = _indagine_della_combinazione(combinazione_id)
    _chiedi_conferma_se_giocato(idb.conta_mosse_combinazione(combinazione_id))
    idb.elimina_combinazione(combinazione_id)
    return _risposta_grafo(indagine_id)


@blueprint.route("/<int:indagine_id>/collegamenti", methods=["POST"])
def crea_collegamento(indagine_id):
    corpo = corpo_json()
    id_ = idb.collega(indagine_id, intero(corpo, "a_nodo"), corpo.get("tipo"),
                      da_nodo=intero(corpo, "da_nodo", facoltativo=True),
                      da_combinazione=intero(corpo, "da_combinazione", facoltativo=True))
    return _risposta_grafo(indagine_id, id=id_)


@blueprint.route("/collegamenti/<int:collegamento_id>", methods=["PATCH", "DELETE"])
def modifica_collegamento(collegamento_id):
    indagine_id = idb.get_collegamento(collegamento_id)["indagine_id"]
    if request.method == "DELETE":
        idb.elimina_collegamento(collegamento_id)
    else:
        idb.aggiorna_collegamento(collegamento_id, corpo_json().get("tipo"))
    return _risposta_grafo(indagine_id)


# --- PARTITE ---

@blueprint.route("/<int:indagine_id>/partite", methods=["POST"])
def nuova_partita(indagine_id):
    id_ = idb.crea_partita(indagine_id, request.form.get("nome", ""))
    return redirect(url_for("indagini.regia", partita_id=id_))


@blueprint.route("/partite/<int:partita_id>/gioca", methods=["POST"])
def gioca(partita_id):
    idb.attiva_partita(partita_id)
    return redirect(url_for("indagini.regia", partita_id=partita_id))


@blueprint.route("/partite/<int:partita_id>/rinomina", methods=["POST"])
def rinomina_partita(partita_id):
    idb.rinomina_partita(partita_id, request.form.get("nome", ""))
    return redirect(url_for("indagini.lista"))


@blueprint.route("/partite/<int:partita_id>/elimina", methods=["POST"])
def elimina_partita(partita_id):
    idb.elimina_partita(partita_id)
    flash("Partita eliminata.")
    return redirect(url_for("indagini.lista"))


# --- REGIA ---

@blueprint.route("/partite/<int:partita_id>/regia")
def regia(partita_id):
    stato = gioco.stato_regia(partita_id)
    return render_template("indagini/regia.html", active="indagini", stato=stato,
                           indagine=idb.get_indagine(stato["partita"]["indagine_id"]))


@blueprint.route("/partite/<int:partita_id>/stato")
def stato_partita(partita_id):
    return gioco.stato_regia(partita_id)


@blueprint.route("/partite/<int:partita_id>/attiva", methods=["POST"])
def attiva(partita_id):
    idb.attiva_partita(partita_id)
    return gioco.stato_regia(partita_id)


@blueprint.route("/partite/<int:partita_id>/mossa", methods=["POST"])
def mossa(partita_id):
    corpo = corpo_json()
    tipo = corpo.get("tipo")
    if tipo not in gioco.TIPI_MOSSA:
        raise idb.DatiNonValidi("La mossa non è valida.")
    gioco.muovi(partita_id, tipo, intero(corpo, "nodo_id"),
                intero(corpo, "combinazione_id", facoltativo=True) if tipo == "risolvi" else None,
                forza=corpo.get("forza") is True)
    return gioco.stato_regia(partita_id)


@blueprint.route("/partite/<int:partita_id>/clic", methods=["POST"])
def clic(partita_id):
    """Apre l'oggetto più alto sotto il cursore. Si può agire in ogni scena."""
    gioco.clicca(partita_id, ids_oggetti(corpo_json()))
    return gioco.stato_regia(partita_id)


@blueprint.route("/partite/<int:partita_id>/concedi", methods=["POST"])
def concedi(partita_id):
    gioco.concedi(partita_id, intero(corpo_json(), "esame_id"))
    return gioco.stato_regia(partita_id)


@blueprint.route("/partite/<int:partita_id>/rispondi", methods=["POST"])
def rispondi(partita_id):
    """Senza testo vale la risposta standard: niente di utile."""
    gioco.rispondi(partita_id, corpo_json().get("testo"))
    return gioco.stato_regia(partita_id)


@blueprint.route("/partite/<int:partita_id>/piazza", methods=["POST"])
def piazza(partita_id):
    gioco.piazza(partita_id, *dati_piazzamento(corpo_json()))
    return gioco.stato_regia(partita_id)


@blueprint.route("/partite/<int:partita_id>/conferma", methods=["POST"])
def conferma(partita_id):
    esito = gioco.conferma(partita_id, intero(corpo_json(), "quesito_id"))
    return {**gioco.stato_regia(partita_id), **esito}


@blueprint.route("/partite/<int:partita_id>/annulla", methods=["POST"])
def annulla(partita_id):
    gioco.annulla(partita_id, intero(corpo_json(), "mossa_id"))
    return gioco.stato_regia(partita_id)


@blueprint.route("/partite/<int:partita_id>/azzera", methods=["POST"])
def azzera(partita_id):
    gioco.azzera(partita_id)
    return gioco.stato_regia(partita_id)


@blueprint.route("/partite/<int:partita_id>/live", methods=["POST"])
def comanda_live(partita_id):
    """Cosa va in onda: {"vista", "scena_id"}, {"mostra": prova}, {"chiudi": true}
    o {"fuoco": quesito o null}."""
    corpo = corpo_json()
    if corpo.get("chiudi") is True:
        gioco.chiudi_scheda(partita_id)
    elif "mostra" in corpo:
        gioco.mostra_prova(partita_id, intero(corpo, "mostra"))
    elif "fuoco" in corpo:
        gioco.metti_a_fuoco(partita_id, intero(corpo, "fuoco", facoltativo=True))
    else:
        gioco.inquadra(partita_id, corpo.get("vista"), intero(corpo, "scena_id", facoltativo=True))
    return gioco.stato_regia(partita_id)


# --- LIVE ---
# Ogni risposta è la vista live e nient'altro: un errore non deve mai portare
# in onda un messaggio. Il motivo di un clic a vuoto lo legge la regia.

def _nella_live(azione, *argomenti):
    partita_id = idb.get_partita_attiva()
    if partita_id is not None:
        try:
            azione(partita_id, *argomenti)
        except (idb.NonTrovato, idb.DatiNonValidi, Conflitto) as e:
            gioco.annota(partita_id, str(e))
    return gioco.stato_live(partita_id)


@blueprint.route("/live")
def live():
    return render_template("indagini/live.html", stato=gioco.stato_live(idb.get_partita_attiva()))


@blueprint.route("/live/stato")
def stato_live():
    return gioco.stato_live(idb.get_partita_attiva())


@blueprint.route("/live/clic", methods=["POST"])
def clic_live():
    return _nella_live(gioco.clicca_in_onda, ids_oggetti(corpo_json()))


@blueprint.route("/live/piazza", methods=["POST"])
def piazza_live():
    return _nella_live(gioco.piazza, *dati_piazzamento(corpo_json()))


@blueprint.route("/live/conferma", methods=["POST"])
def conferma_live():
    return _nella_live(gioco.conferma, intero(corpo_json(), "quesito_id"))


@blueprint.route("/live/vista", methods=["POST"])
def inquadra_live():
    return _nella_live(gioco.inquadra, corpo_json().get("vista"), None)


@blueprint.route("/live/fuoco", methods=["POST"])
def fuoco_live():
    return _nella_live(gioco.metti_a_fuoco, intero(corpo_json(), "quesito_id", facoltativo=True))


@blueprint.route("/live/chiudi", methods=["POST"])
def chiudi_live():
    return _nella_live(gioco.chiudi_scheda)
