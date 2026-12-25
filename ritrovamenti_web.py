"""Registro e fascicoli dei ritrovamenti. Si leggono in entrambe le viste, si
scrivono solo in vista Master. Ogni ritrovamento passa da fascicoli.per_vista
prima di arrivare a una pagina, e nei messaggi non compare mai un nome: Flask
li tiene in un cookie leggibile."""
from flask import (Blueprint, Response, abort, current_app, flash, redirect, render_template,
                   request, url_for)

import cronaca
import db
import fascicoli
import indagini_db as idb
import ritrovamenti_db as rdb

blueprint = Blueprint("ritrovamenti", __name__, url_prefix="/ritrovamenti")

_PER_TUTTI = {"registro", "fascicolo", "foto"}
_JSON = {"salva_nuovo", "salva", "anteprima", "censura", "svela"}


def _giocatrice():
    return current_app.config["MODALITA_GIOCATRICE"]()


def _nome_endpoint():
    return (request.endpoint or "").rpartition(".")[2]


def _rifiuta(messaggio, codice):
    if _nome_endpoint() in _JSON:
        return {"errore": messaggio}, codice
    if _nome_endpoint() == "foto":
        return Response(status=404)
    flash(messaggio)
    return redirect(url_for("ritrovamenti.registro"))


@blueprint.before_request
def _solo_master():
    if _giocatrice() and _nome_endpoint() not in _PER_TUTTI:
        return _rifiuta("Per modificare serve la vista Master.", 403)


@blueprint.after_request
def _senza_memoria(risposta):
    """Il tasto indietro non deve riproporre una pagina della vista Master."""
    risposta.headers["Cache-Control"] = "no-store"
    return risposta


@blueprint.errorhandler(idb.NonTrovato)
@blueprint.errorhandler(OverflowError)
def _non_trovato(_):
    return _rifiuta("Questo ritrovamento non esiste.", 404)


@blueprint.errorhandler(idb.DatiNonValidi)
def _dati_non_validi(e):
    return _rifiuta(str(e), 400)


@blueprint.errorhandler(rdb.ModificatoAltrove)
def _modificato_altrove(e):
    return _rifiuta(str(e), 409)


@blueprint.app_context_processor
def _per_le_pagine():
    return {"html_riga": fascicoli.html_riga, "html_fascicolo": fascicoli.html_fascicolo}


def _leggi(ritrovamento_id):
    """La scheda come la può vedere questa vista: nascosta e inesistente sono la stessa cosa."""
    scheda = fascicoli.per_vista(rdb.get_scheda(ritrovamento_id), _giocatrice())
    if scheda is None:
        raise idb.NonTrovato()
    return scheda


def _intero(valore):
    try:
        return int(valore)
    except (TypeError, ValueError):
        return None


# --- LETTURA ---

@blueprint.route("/")
def registro():
    voci = fascicoli.elenco_per_vista(db.get_all_ritrovamenti(), _giocatrice())
    return render_template("ritrovamenti/registro.html", active="ritrovamenti", voci=voci)


@blueprint.route("/<int:ritrovamento_id>")
def fascicolo(ritrovamento_id):
    return render_template("ritrovamenti/fascicolo.html", active="ritrovamenti", r=_leggi(ritrovamento_id))


@blueprint.route("/<int:ritrovamento_id>/foto")
def foto(ritrovamento_id):
    immagine = idb.get_immagine(_leggi(ritrovamento_id)["immagine_id"])
    if immagine is None:
        abort(404)
    return Response(immagine["dati"], mimetype=immagine["mime"], headers={"X-Content-Type-Options": "nosniff"})


# --- EDITOR ---

def _editor(scheda):
    eventi = db.get_all_eventi()
    return render_template("ritrovamenti/editor.html", active="ritrovamenti", r=scheda, eventi=eventi,
                           sigle=cronaca.sigle(cronaca.per_sessioni(eventi)), versione=rdb.versione(scheda))


@blueprint.route("/scheda")
def nuovo():
    return _editor({"id": None, "visibile_giocatrice": 0, "immagine_id": None, "evento_id": None,
                    **dict.fromkeys(fascicoli.CAMPI, "")})


@blueprint.route("/<int:ritrovamento_id>/scheda")
def modifica_scheda(ritrovamento_id):
    return _editor(_leggi(ritrovamento_id))


def _salva_scheda(ritrovamento_id):
    if (request.content_length or 0) > idb.MAX_IMMAGINE + 2 * 1024 * 1024:
        raise idb.DatiNonValidi("L'immagine supera i 15 MB.")
    file = request.files.get("foto")
    ritrovamento_id = rdb.salva(ritrovamento_id, request.form, _intero(request.form.get("evento_id")),
                                request.form.get("visibile_giocatrice"), file.read() if file else None,
                                request.form.get("togli_foto"), request.form.get("versione"))
    return {"vai": url_for("ritrovamenti.fascicolo", ritrovamento_id=ritrovamento_id)}


@blueprint.route("/scheda", methods=["POST"])
def salva_nuovo():
    return _salva_scheda(None)


@blueprint.route("/<int:ritrovamento_id>/scheda", methods=["POST"])
def salva(ritrovamento_id):
    return _salva_scheda(ritrovamento_id)


def _testi(*nomi):
    corpo = request.get_json(silent=True)
    if not isinstance(corpo, dict) or not all(isinstance(corpo.get(n), str) for n in nomi):
        raise idb.DatiNonValidi("La richiesta non è leggibile.")
    return corpo


@blueprint.route("/anteprima", methods=["POST"])
def anteprima():
    """Il fascicolo nelle due viste, scritto dallo stesso codice della pagina vera."""
    corpo = _testi(*fascicoli.CAMPI)
    evento = db.get_evento(_intero(corpo.get("evento_id"))) or {}
    scheda = {**evento, **{c: corpo[c] for c in fascicoli.CAMPI}, "visibile_giocatrice": 1,
              "id": _intero(corpo.get("id")), "immagine_id": corpo.get("con_foto") or None}
    return {nome: render_template("ritrovamenti/_foglio.html", r=fascicoli.per_vista(scheda, giocatrice), bozza=True)
            for nome, giocatrice in (("master", False), ("giocatrice", True))}


@blueprint.route("/censura", methods=["POST"])
def censura():
    corpo = _testi("prima", "scelta", "dopo")
    return {"pezzi": fascicoli.censura(corpo["prima"], corpo["scelta"], corpo["dopo"])}


@blueprint.route("/<int:ritrovamento_id>/svela", methods=["POST"])
def svela(ritrovamento_id):
    corpo = _testi("campo", "versione")
    indice = corpo.get("indice")
    if corpo["campo"] not in fascicoli.CAMPI or type(indice) is not int:
        raise idb.DatiNonValidi("La richiesta non è leggibile.")
    if not rdb.cambia_campo(ritrovamento_id, corpo["campo"],
                            lambda testo: fascicoli.svela(testo, indice, corpo["versione"])):
        return {"errore": "Il testo è cambiato nel frattempo: ricarica la pagina."}, 409
    return {"ok": True}


# --- AZIONI ---

@blueprint.route("/<int:ritrovamento_id>/visibile", methods=["POST"])
def mostra(ritrovamento_id):
    visibile = request.form.get("visibile") == "1"
    rdb.mostra(ritrovamento_id, visibile)
    flash("Ora i giocatori lo vedono." if visibile else "Ora i giocatori non lo vedono più.")
    return redirect(url_for("ritrovamenti.fascicolo", ritrovamento_id=ritrovamento_id))


def _torna_in_cronaca(episodio_id=None):
    return redirect(url_for("lista_eventi", aperto=episodio_id or 0))


@blueprint.route("/<int:ritrovamento_id>/elimina", methods=["POST"])
def elimina(ritrovamento_id):
    scheda = rdb.get_scheda(ritrovamento_id) or {}
    rdb.elimina(ritrovamento_id)
    flash("Ritrovamento eliminato.")
    if request.form.get("da") == "registro":
        return redirect(url_for("ritrovamenti.registro"))
    return _torna_in_cronaca(scheda.get("episodio_id"))


def _salva_dalla_cronaca(salva_, messaggio):
    """Il modulo breve della cronaca tocca solo nome ed evento: il fascicolo resta com'è."""
    nome = request.form.get("nome", "").strip()
    evento = db.get_evento(_intero(request.form.get("evento_id")))
    if not nome.strip("| ") or evento is None:
        flash("Servono il nome dell'oggetto e l'evento in cui è stato trovato.")
        return redirect(url_for("lista_eventi"))
    salva_(nome, evento["id"])
    flash(messaggio)
    return _torna_in_cronaca(evento["episodio_id"])


@blueprint.route("/nuovo", methods=["POST"])
def nuovo_rapido():
    return _salva_dalla_cronaca(db.add_ritrovamento, "Ritrovamento aggiunto: per ora lo vedi solo tu.")


@blueprint.route("/<int:ritrovamento_id>/modifica", methods=["POST"])
def modifica_rapida(ritrovamento_id):
    return _salva_dalla_cronaca(lambda *campi: db.aggiorna_ritrovamento(ritrovamento_id, *campi),
                                "Ritrovamento aggiornato.")
