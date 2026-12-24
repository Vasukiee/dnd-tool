"""Pagina e chiamate dell'editor delle scene. Usa il blueprint delle indagini."""
import math

from flask import render_template, request

import indagini_db as idb
import indagini_scene_db as sdb
from indagini_web import blueprint, corpo_immagine, corpo_json


def _risposta(indagine_id, **extra):
    """Ogni modifica risponde con tutte le scene e i nodi a cui collegarle."""
    nodi = idb.get_grafo(indagine_id)["nodi"].values()
    return {
        "scene": sdb.get_scene(indagine_id),
        "nodi": [{c: n[c] for c in ("id", "tipo", "titolo", "testo")} for n in nodi if n["tipo"] in ("prova", "azione")],
        **extra,
    }


@blueprint.route("/<int:indagine_id>/scene")
def pagina_scene(indagine_id):
    return render_template("indagini/scene.html", active="indagini",
                           indagine=idb.get_indagine(indagine_id), dati=_risposta(indagine_id))


@blueprint.route("/<int:indagine_id>/scene/dati")
def leggi_scene(indagine_id):
    return _risposta(indagine_id)


@blueprint.route("/<int:indagine_id>/scene", methods=["POST"])
def crea_scena(indagine_id):
    return _risposta(indagine_id, id=sdb.crea_scena(indagine_id, corpo_json().get("nome")))


@blueprint.route("/<int:indagine_id>/ordine-scene", methods=["POST"])
def ordina_scene(indagine_id):
    sdb.riordina_scene(indagine_id, corpo_json().get("ids"))
    return _risposta(indagine_id)


@blueprint.route("/scene/<int:scena_id>", methods=["PATCH", "DELETE"])
def modifica_scena(scena_id):
    indagine_id = sdb.indagine_della_scena(scena_id)
    if request.method == "DELETE":
        sdb.elimina_scena(scena_id)
    else:
        sdb.aggiorna_scena(scena_id, **corpo_json())
    return _risposta(indagine_id)


@blueprint.route("/scene/<int:scena_id>/sfondo", methods=["PUT", "DELETE"])
def sfondo_scena(scena_id):
    indagine_id = sdb.indagine_della_scena(scena_id)
    sdb.imposta_sfondo(scena_id, None if request.method == "DELETE" else corpo_immagine())
    return _risposta(indagine_id)


@blueprint.route("/scene/<int:scena_id>/oggetti", methods=["POST"])
def crea_oggetto(scena_id):
    """Il corpo è l'immagine; posizione e dimensioni arrivano nell'indirizzo."""
    indagine_id = sdb.indagine_della_scena(scena_id)
    misure = [request.args.get(c, math.nan, type=float) for c in ("x", "y", "larghezza", "altezza")]
    return _risposta(indagine_id, id=sdb.crea_oggetto(scena_id, corpo_immagine(), *misure))


@blueprint.route("/scene/<int:scena_id>/livelli", methods=["POST"])
def ordina_oggetti(scena_id):
    indagine_id = sdb.indagine_della_scena(scena_id)
    sdb.riordina_oggetti(scena_id, corpo_json().get("ids"))
    return _risposta(indagine_id)


@blueprint.route("/oggetti/<int:oggetto_id>", methods=["PATCH", "DELETE"])
def modifica_oggetto(oggetto_id):
    indagine_id = sdb.indagine_dell_oggetto(oggetto_id)
    if request.method == "DELETE":
        sdb.elimina_oggetto(oggetto_id)
    else:
        sdb.aggiorna_oggetto(oggetto_id, **corpo_json())
    return _risposta(indagine_id)


@blueprint.route("/oggetti/<int:oggetto_id>/duplica", methods=["POST"])
def duplica_oggetto(oggetto_id):
    return _risposta(sdb.indagine_dell_oggetto(oggetto_id), id=sdb.duplica_oggetto(oggetto_id))


@blueprint.route("/oggetti/<int:oggetto_id>/sfondo", methods=["POST"])
def oggetto_come_sfondo(oggetto_id):
    indagine_id = sdb.indagine_dell_oggetto(oggetto_id)
    sdb.oggetto_come_sfondo(oggetto_id)
    return _risposta(indagine_id)


@blueprint.route("/oggetti/<int:oggetto_id>/esami", methods=["POST"])
def crea_esame(oggetto_id):
    return _risposta(sdb.indagine_dell_oggetto(oggetto_id), id=sdb.crea_esame(oggetto_id))


@blueprint.route("/esami/<int:esame_id>", methods=["PATCH", "DELETE"])
def modifica_esame(esame_id):
    indagine_id = sdb.indagine_dell_esame(esame_id)
    if request.method == "DELETE":
        sdb.elimina_esame(esame_id)
    else:
        sdb.aggiorna_esame(esame_id, **corpo_json())
    return _risposta(indagine_id)


@blueprint.route("/esami/<int:esame_id>/prova", methods=["POST"])
def prova_da_esame(esame_id):
    indagine_id = sdb.indagine_dell_esame(esame_id)
    sdb.prova_da_esame(esame_id)
    return _risposta(indagine_id)
