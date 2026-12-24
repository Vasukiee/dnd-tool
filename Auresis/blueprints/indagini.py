import json
import math
import re
import threading
import time
from datetime import datetime

import copioni
import db
from auth import richiedi_master, utente_e_master, vista_ristretta
from sincronia import NonRaggiungibile
from flask import Blueprint, abort, current_app, flash, jsonify, redirect, render_template, request, url_for, \
    Response

bp = Blueprint("indagini", __name__, url_prefix="/indagini")

# Cache brevissima (per processo) delle risposte di polling: con più schede
# aperte sulla stessa indagine, lo stato si calcola una volta al secondo
# invece che a ogni richiesta. Le scritture (POST) la svuotano per intero.
_CACHE_POLLING_TTL_S = 1.0
_cache_polling = {}
_cache_polling_lock = threading.Lock()


def _polling_in_cache(chiave, calcola):
    """Ritorna una Response JSON fresca di al massimo _CACHE_POLLING_TTL_S.
    `calcola()` produce la risposta (Response o tupla (Response, status))."""
    ora = time.monotonic()
    with _cache_polling_lock:
        voce = _cache_polling.get(chiave)
    if voce and ora - voce[0] < _CACHE_POLLING_TTL_S:
        corpo, status = voce[1], voce[2]
    else:
        risposta = calcola()
        resp, status = risposta if isinstance(risposta, tuple) else (risposta, risposta.status_code)
        corpo = resp.get_data()
        with _cache_polling_lock:
            _cache_polling[chiave] = (ora, corpo, status)
    return Response(corpo, status=status, mimetype="application/json")


@bp.after_request
def _svuota_cache_polling_dopo_scrittura(resp):
    if request.method in ("POST", "PUT", "PATCH", "DELETE"):
        with _cache_polling_lock:
            _cache_polling.clear()
    return resp


def _json_per_script(obj):
    """Serializza in JSON reso sicuro per l'inserimento dentro un tag <script>.
    json.dumps NON escapa <, >, &: senza questo un valore utente come
    '</script>...' potrebbe chiudere il tag e iniettare HTML (XSS)."""
    return (
        json.dumps(obj, default=str)
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("&", "\\u0026")
        .replace(" ", "\\u2028")
        .replace(" ", "\\u2029")
    )


def _calcola_stati_nodi(nodi, collegamenti, stati_sblocco, scena_corrente=None):
    """Calcola lo stato visivo di ogni nodo: ASSENTE, BLOCCATO_VISIBILE, SCOPERTO.
    stati_sblocco: dict {nodo_id: {scoperto, sbloccato_manualmente}} dalla cronologia attiva.
    scena_corrente: se fornita, i nodi di scene future vengono forzati ad ASSENTE (Concetto 3).
    Ritorna un dict {nodo_id: stato_str}.

    Addendum 9: dentro una scena già raggiunta ogni nodo è sempre BLOCCATO_VISIBILE
    indipendentemente dai genitori. La gerarchia genitore→figlio non è più un gatekeeper
    per lo sblocco — serve solo a decidere quando disegnare una freccia (lato frontend).

    Un nodo già scoperto resta SCOPERTO anche se la scena corrente torna indietro:
    le scene si possono giocare fuori ordine (es. sessione 3, piste 2-3-4).
    """
    stati = {}
    for nodo in nodi:
        nid = nodo["id"]
        if stati_sblocco.get(nid, {}).get("scoperto"):
            stati[nid] = "SCOPERTO"
        elif scena_corrente is not None and nodo["numero_nodo"] // 10 > scena_corrente:
            stati[nid] = "ASSENTE"
        else:
            stati[nid] = "BLOCCATO_VISIBILE"
    return stati


def _prima_scena_nodi(nodi):
    scene = [n["numero_nodo"] // 10 for n in nodi]
    return min(scene) if scene else 0


def _scena_corrente_effettiva(nodi, cronologia_attiva):
    scena = cronologia_attiva.get("scena_corrente", 0) if cronologia_attiva else 0
    return scena if scena > 0 else _prima_scena_nodi(nodi)


def _redigi_nodi_non_scoperti(nodi):
    """Versione player-safe della lista nodi: i non scoperti diventano stub
    con i soli campi necessari al layout (id, numero_nodo). Titoli, descrizioni
    e immagini dei nodi non ancora rivelati NON devono raggiungere il browser:
    la player view è pubblica e il sorgente della pagina è leggibile da chiunque.
    """
    redatti = []
    for n in nodi:
        if n.get("scoperto"):
            redatti.append(n)
        else:
            redatti.append({
                "id": n["id"],
                "numero_nodo": n["numero_nodo"],
                "titolo": "",
                "descrizione": None,
                "immagine_url": None,
                "tipo_speciale": None,
                "scoperto": False,
                "sbloccato_manualmente": False,
            })
    return redatti


# Articoli iniziali ignorati nell'ordinamento: "Il letto" va sotto la L.
_ARTICOLO_INIZIALE = re.compile(r"^(?:(?:il|lo|la|i|gli|le|un|uno|una)\s+|l'|un')", re.IGNORECASE)


def _etichetta_lista(nodo):
    """Voce del nodo nella lista "Da esaminare": il punto d'interesse se c'è,
    altrimenti il titolo, così in lista c'è ogni indizio elencato al tavolo.
    Le rivelazioni senza punto d'interesse restano fuori: il titolo le anticiperebbe."""
    etichetta = (nodo.get("punto_interesse") or "").strip()
    if etichetta or nodo.get("tipo_speciale") == "rivelazione":
        return etichetta
    return (nodo.get("titolo") or "").strip()


def _chiave_punto_extra(scena, etichetta):
    return f"{scena}|{etichetta.strip().casefold()}"


def _punti_interesse(nodi, stati_sblocco, scena_corrente, punti_extra, extra_esaminati, per_master=False):
    """Cosa si può esaminare nella scena corrente, per la lista "Da esaminare".

    Le voci vengono dai nodi della scena (_etichetta_lista) e dalle
    esche della scena (cose da guardare che non nascondono indizi). Solo la scena
    in corso, mai descrizioni. Più indizi con la stessa etichetta sono
    una voce sola, esaminata appena uno è scoperto: la lista non tradisce quanti
    indizi nasconde un oggetto. L'ordine è alfabetico, così le esche non si
    riconoscono dalla posizione. Il flag "esca" va solo al master."""
    voci = {}

    def voce(etichetta):
        return voci.setdefault(etichetta.casefold(), {"etichetta": etichetta, "esaminato": False, "nodi": 0})

    for n in nodi:
        etichetta = _etichetta_lista(n)
        if not etichetta or n["numero_nodo"] // 10 != scena_corrente:
            continue
        v = voce(etichetta)
        v["nodi"] += 1
        if stati_sblocco.get(n["id"], {}).get("scoperto"):
            v["esaminato"] = True
    for etichetta in punti_extra.get(scena_corrente, []):
        v = voce(etichetta)
        if v["nodi"] == 0 and _chiave_punto_extra(scena_corrente, etichetta) in extra_esaminati:
            v["esaminato"] = True

    ordinate = sorted(voci.values(), key=lambda v: _ARTICOLO_INIZIALE.sub("", v["etichetta"].casefold()))
    if per_master:
        return [{"etichetta": v["etichetta"], "esaminato": v["esaminato"], "esca": v["nodi"] == 0} for v in ordinate]
    return [{"etichetta": v["etichetta"], "esaminato": v["esaminato"]} for v in ordinate]


def _lista_mostrata(cronologia, scena):
    """La lista di una scena compare ai giocatori solo dopo che il master l'ha
    mostrata (bottone @esamina del copione o interruttore della vista live)."""
    mostrate = cronologia.get("liste_mostrate") if cronologia else None
    return bool(mostrate) and scena in json.loads(mostrate)


def _punti_interesse_indagine(indagine_id, nodi, stati_sblocco, cronologia, scena_corrente, per_master=False,
                              scene=None):
    """`scene` (facoltativo) è db.get_scene_info(): evita di rileggere le scene."""
    if not per_master and not _lista_mostrata(cronologia, scena_corrente):
        return []
    esaminati = cronologia.get("punti_extra_esaminati") if cronologia else None
    return _punti_interesse(
        nodi, stati_sblocco, scena_corrente,
        scene["punti_extra"] if scene else db.get_punti_extra(indagine_id),
        set(json.loads(esaminati)) if esaminati else set(),
        per_master=per_master,
    )


def _tacche_orologio(nodi, stati_sblocco, scena, punti_extra, extra_esaminati):
    """Quante cose sono state esaminate nella scena: indizi scoperti ed esche
    barrate, contate come le voci della lista "Da esaminare" (più indizi sotto
    la stessa etichetta sono un solo esame; un indizio senza etichetta conta da sé)."""
    esaminati = set()
    etichette_nodi = set()
    for n in nodi:
        if n["numero_nodo"] // 10 != scena:
            continue
        etichetta = _etichetta_lista(n).casefold()
        if etichetta:
            etichette_nodi.add(etichetta)
        if stati_sblocco.get(n["id"], {}).get("scoperto"):
            esaminati.add(("voce", etichetta) if etichetta else ("nodo", n["id"]))
    for etichetta in punti_extra.get(scena, []):
        chiave = etichetta.strip().casefold()
        if chiave not in etichette_nodi and _chiave_punto_extra(scena, etichetta) in extra_esaminati:
            esaminati.add(("voce", chiave))
    return len(esaminati)


def _orologio(indagine_id, nodi, stati_sblocco, cronologia, scena, scene=None):
    """Stato dell'orologio della scena, o None se la scena non lo prevede.
    {"tacche", "soglia", "base", "sirena"}: base sono le tacche contate dalla
    cronologia, tacche includono la correzione manuale del master; sirena dice
    se passata la soglia parte da sola la sirena. Va anche alla player view,
    ma solo per la scena in corso: quali altre scene abbiano l'orologio
    anticiperebbe il copione. `scene` (facoltativo) è db.get_scene_info()."""
    if scene:
        abilitato, soglia, sirena = scene["orologi"].get(scena, (False, None, False))
    else:
        abilitato, soglia, sirena = db.get_orologio_scena(indagine_id, scena)
    if not abilitato:
        return None
    esaminati = cronologia.get("punti_extra_esaminati") if cronologia else None
    base = _tacche_orologio(
        nodi, stati_sblocco, scena, scene["punti_extra"] if scene else db.get_punti_extra(indagine_id),
        set(json.loads(esaminati)) if esaminati else set())
    tacche = max(0, base + db.get_orologio_offset(cronologia, scena))
    return {"tacche": tacche, "soglia": soglia, "base": base, "sirena": sirena}


def _orologio_player(*args, **kwargs):
    """Per la giocatrice la sirena compare solo una volta passata la soglia:
    prima, il sorgente della pagina non deve dire che qualcosa sta per suonare."""
    stato = _orologio(*args, **kwargs)
    if not stato:
        return None
    oltre = bool(stato["soglia"]) and stato["tacche"] > stato["soglia"]
    return {"tacche": stato["tacche"], "soglia": stato["soglia"], "sirena": stato["sirena"] and oltre}


def _alba(indagine_id, cronologia, scene=None):
    """Stato dell'alba, il tempo della partita: vive nella cronologia, non in
    una scena, e convive con l'orologio di scena. {"attiva", "tacche",
    "soglia", "sirena", "in_ritardo"}; None se l'indagine non la prevede e non
    è accesa. In ritardo da soglia tacche in su. `scene`: db.get_scene_info()."""
    if scene is not None:
        config = scene["alba"][:2] if scene["alba"] else None
    else:
        config = db.get_alba_config(indagine_id)
    attiva = bool(cronologia and cronologia.get("alba_attiva"))
    if not config and not attiva:
        return None
    soglia, sirena = config or (None, False)
    tacche = int(cronologia.get("alba_tacche") or 0) if attiva else 0
    return {"attiva": attiva, "tacche": tacche, "soglia": soglia, "sirena": sirena,
            "in_ritardo": bool(soglia) and tacche >= soglia}


def _luce_alba(tacche, soglia):
    """Quanto è salito il sole, da 0 (alba fredda) a 1 (sole alto). Alla soglia
    è già giorno fatto; una tacca oltre è pieno mezzogiorno."""
    passi = (soglia + 1) if soglia else 3
    return round(min(1.0, tacche / passi), 3)


def _alba_player(*args, **kwargs):
    """Alla giocatrice solo la luce e un contatore di passi (serve al suono a
    ogni tacca): né soglia né esito. None se l'alba è spenta."""
    stato = _alba(*args, **kwargs)
    if not stato or not stato["attiva"]:
        return None
    return {"luce": _luce_alba(stato["tacche"], stato["soglia"]), "passi": stato["tacche"],
            "sirena": stato["sirena"]}


def _merge_sblocco_in_nodi(nodi, stati_sblocco):
    """Inietta scoperto/sbloccato_manualmente dalla cronologia nei dict nodo."""
    for n in nodi:
        s = stati_sblocco.get(n["id"], {})
        n["scoperto"] = s.get("scoperto", False)
        n["sbloccato_manualmente"] = s.get("sbloccato_manualmente", False)
    return nodi


def _scene_gifs_dirette(indagine_id, scene_gifs=None):
    """Solo le immagini impostate sulla scena stessa (per i campi dell'editor)."""
    out = {}
    if scene_gifs is None:
        scene_gifs = db.get_scene_gifs(indagine_id)
    for numero, info in scene_gifs.items():
        if info["has_file"]:
            out[numero] = url_for(
                ".indagini_scena_sfondo",
                indagine_id=indagine_id,
                numero_scena=numero,
                v=info["versione"],
            )
        elif info["gif_url"]:
            out[numero] = info["gif_url"]
    return out


def _scene_gifs_ereditate(indagine_id, sfondi=None):
    """Sfondi ereditati dal luogo della scena (o dal primo antenato che ne ha uno).
    {numero_scena: (url, nome_luogo)}"""
    out = {}
    if sfondi is None:
        sfondi = db.get_sfondi_ereditati(indagine_id)
    for numero, info in sfondi.items():
        if info["has_file"]:
            url = url_for("indagini.sfondo_location", location_id=info["location_id"], v=info["versione"])
        else:
            url = info["url"]
        out[numero] = (url, info["location_nome"])
    return out


def _scene_gifs_display(indagine_id, scene=None):
    """Sfondo effettivo per scena: immagine propria, altrimenti quella del luogo.
    Le scene senza nessuno dei due cadono sullo sfondo di default lato client.
    `scene` (facoltativo) è db.get_scene_info(indagine_id, con_sfondi=True)."""
    ereditate = _scene_gifs_ereditate(indagine_id, scene["sfondi_ereditati"] if scene else None)
    out = {n: url for n, (url, _) in ereditate.items()}
    out.update(_scene_gifs_dirette(indagine_id, scene["scene_gifs"] if scene else None))
    return out


LAVAGNA_MAX_FILI = 500


def _coordinata(v):
    """Frazione 0..1 della bacheca; None se non è un numero finito."""
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        return None
    return min(1.0, max(0.0, float(v)))


def _normalizza_lavagna(raw, ammessi):
    """Riduce lo stato della bacheca ai soli indizi in `ammessi` (gli scoperti
    della cronologia) e scarta tutto ciò che non ha la forma attesa. Si usa sia
    in scrittura (dati dal client) sia in lettura (la player view è pubblica)."""
    raw = raw if isinstance(raw, dict) else {}

    posizioni = {}
    pos_raw = raw.get("posizioni")
    if isinstance(pos_raw, dict):
        for k, v in pos_raw.items():
            try:
                nid = int(k)
            except (TypeError, ValueError):
                continue
            if nid not in ammessi or not isinstance(v, (list, tuple)) or len(v) != 2:
                continue
            x, y = _coordinata(v[0]), _coordinata(v[1])
            if x is not None and y is not None:
                posizioni[str(nid)] = [round(x, 4), round(y, 4)]

    rimossi = []
    rim_raw = raw.get("rimossi")
    if isinstance(rim_raw, list):
        for v in rim_raw:
            if isinstance(v, int) and not isinstance(v, bool) and v in ammessi and v not in rimossi:
                rimossi.append(v)

    fili, visti = [], set()
    fili_raw = raw.get("fili")
    if isinstance(fili_raw, list):
        for f in fili_raw:
            if not isinstance(f, (list, tuple)) or len(f) != 2:
                continue
            a, b = f
            if not all(isinstance(v, int) and not isinstance(v, bool) for v in (a, b)):
                continue
            chiave = (min(a, b), max(a, b))
            if a == b or a not in ammessi or b not in ammessi or chiave in visti:
                continue
            visti.add(chiave)
            fili.append(list(chiave))
            if len(fili) >= LAVAGNA_MAX_FILI:
                break

    return {"posizioni": posizioni, "rimossi": rimossi, "fili": fili}


def _lavagna_player(cronologia_attiva, scoperti_ids):
    """Stato della lavagna per la player view. `attiva` dice solo se il master
    l'ha aperta per tutti ORA (l'elenco delle scene marcate anticiperebbe il
    copione). Il contenuto parte sempre: la giocatrice può aprirla da sé, solo
    sul suo schermo, e contiene soltanto indizi già scoperti."""
    db.assicura_colonne_lavagna()
    attiva = bool(cronologia_attiva and cronologia_attiva.get("lavagna_aperta"))
    out = {"attiva": attiva, "versione": 0, "cronologia": None}
    if cronologia_attiva:
        out["cronologia"] = cronologia_attiva["id"]
        out["versione"] = cronologia_attiva.get("lavagna_versione") or 0
        out.update(_normalizza_lavagna(db.get_lavagna(cronologia_attiva), set(scoperti_ids)))
    return out


def _chiave_spunti(scena, nome):
    return f"{scena}|{nome.strip().casefold()}"


def _spunti_player(cronologia, scena):
    """Il biglietto "Spunti di conversazione" aperto nella scena in corso, o
    None. Gli altri personaggi e le voci non ancora mostrate restano fuori."""
    return _biglietto_aperto(db.leggi_spunti(cronologia), scena)


def _biglietto_aperto(stato, scena):
    aperta = stato["aperta"]
    if not aperta or not aperta.startswith(f"{scena}|"):
        return None
    return stato["schede"].get(aperta)


def _spegni_hud_se_solo_gif(indagine_id, scena, stato, scene=None):
    """Nelle scene "solo GIF" la player view mostra soltanto lo sfondo: lista,
    orologio, alba e lavagna non partono proprio, così niente compare (né suona) per
    errore. Il flag riguarda solo la scena in corso, come per l'orologio.
    `scene` (db.get_scene_info) evita una query quando il polling l'ha già."""
    if scene is not None:
        solo = bool(scene["scene_gifs"].get(scena, {}).get("solo_gif"))
    else:
        solo = db.scena_e_solo_gif(indagine_id, scena)
    stato["solo_gif"] = solo
    if solo:
        stato["punti_interesse"] = []
        stato["orologio"] = None
        # L'alba tingerebbe la GIF (e la sua sirena potrebbe suonare)
        stato["alba"] = None
        stato["spunti"] = None
        stato["lavagna"]["attiva"] = False
    return stato


def _nascosta_alla_giocatrice(indagine):
    """True se l'indagine non va mostrata a chi è in vista giocatrice:
    come per copioni e personaggi, conta il flag visibile_giocatrice."""
    return vista_ristretta() and not indagine.get("visibile_giocatrice")


@bp.route("/")
def lista_indagini():
    indagini = db.get_all_indagini(solo_visibili=vista_ristretta())
    return render_template("indagini_lista.html", active="indagini", indagini=indagini)


@bp.route("/nuova", methods=["GET", "POST"])
@richiedi_master
def nuova_indagine():
    if request.method == "POST":
        titolo = request.form["titolo"].strip()
        descrizione = db.testo_o_null(request.form.get("descrizione"))
        attiva = request.form.get("attiva") == "1"
        visibile_giocatrice = request.form.get("visibile_giocatrice") == "1"
        ind_id = db.add_indagine(titolo, descrizione, attiva, visibile_giocatrice)
        flash(f"Indagine '{titolo}' creata.")
        return redirect(url_for(".indagini_editor", indagine_id=ind_id))
    return render_template("indagini_form.html", active="indagini", indagine=None)


@bp.route("/<int:indagine_id>/edita", methods=["GET", "POST"])
@richiedi_master
def edita_indagine(indagine_id):
    indagine = db.get_indagine(indagine_id)
    if not indagine:
        flash("Indagine non trovata.")
        return redirect(url_for(".lista_indagini"))
    if request.method == "POST":
        titolo = request.form["titolo"].strip()
        descrizione = db.testo_o_null(request.form.get("descrizione"))
        attiva = request.form.get("attiva") == "1"
        visibile_giocatrice = request.form.get("visibile_giocatrice") == "1"
        db.update_indagine(indagine_id, titolo=titolo, descrizione=descrizione, attiva=attiva, visibile_giocatrice=visibile_giocatrice)
        flash(f"Indagine '{titolo}' aggiornata.")
        return redirect(url_for(".lista_indagini"))
    return render_template("indagini_form.html", active="indagini", indagine=indagine)


@bp.route("/<int:indagine_id>/elimina", methods=["POST"])
@richiedi_master
def elimina_indagine(indagine_id):
    db.delete_indagine(indagine_id)
    flash("Indagine eliminata.")
    return redirect(url_for(".lista_indagini"))


@bp.route("/<int:indagine_id>/editor")
@richiedi_master
def indagini_editor(indagine_id):
    indagine = db.get_indagine(indagine_id)
    if not indagine:
        flash("Indagine non trovata.")
        return redirect(url_for(".lista_indagini"))
    nodi = db.get_nodi_indagine(indagine_id)
    collegamenti = db.get_collegamenti(indagine_id)
    scene_gifs = _scene_gifs_dirette(indagine_id)
    scene_ereditate = _scene_gifs_ereditate(indagine_id)
    info_scene = db.get_scene_gifs(indagine_id)
    scene_location = {n: info["location_id"] for n, info in info_scene.items()}
    scene_lavagna = {n for n, info in info_scene.items() if info["lavagna"]}
    scene_solo_gif = {n for n, info in info_scene.items() if info["solo_gif"]}
    # Anche le scene senza indizi (i buchi nella numerazione) vanno mostrate:
    # il copione può passarci con @scena e hanno comunque bisogno di un luogo.
    # Più una scena oltre l'ultima: di solito è lì che va la lavagna di fine sessione.
    scene_note = {n["numero_nodo"] // 10 for n in nodi} | set(scene_location)
    scene_numeri = sorted(set(range(1, max(scene_note) + 2)) | scene_note) if scene_note else [1]
    graph_data = _json_per_script({
        "nodi": nodi,
        "collegamenti": collegamenti,
    })
    return render_template(
        "indagini_editor.html",
        active="indagini",
        indagine=indagine,
        nodi=nodi,
        collegamenti=collegamenti,
        graph_data=graph_data,
        scene_numeri=scene_numeri,
        scene_gifs=scene_gifs,
        scene_ereditate=scene_ereditate,
        scene_location=scene_location,
        punti_extra=db.get_punti_extra(indagine_id),
        scene_lavagna=scene_lavagna,
        scene_solo_gif=scene_solo_gif,
        scene_orologio=db.get_orologi_scene(indagine_id),
        scene_alba=db.get_scene_alba(indagine_id),
        locations=db.get_all_locations(),
    )


@bp.route("/<int:indagine_id>/scene/<int:numero_scena>/gif", methods=["POST"])
@richiedi_master
def indagini_salva_scena_gif(indagine_id, numero_scena):
    """Collega la scena a un luogo: lo sfondo si sceglie nella pagina del luogo.
    Le immagini salvate in passato sulla scena restano (e hanno la precedenza)
    finché non vengono rimosse da qui."""
    db.set_scena_location(indagine_id, numero_scena, request.form.get("location_id", type=int))
    # Checkbox: se non è spuntata il browser non manda nulla.
    db.set_scena_lavagna(indagine_id, numero_scena, request.form.get("lavagna") == "1")
    db.set_scena_solo_gif(indagine_id, numero_scena, request.form.get("solo_gif") == "1")
    soglia = request.form.get("orologio_soglia", type=int)
    db.set_scena_orologio(indagine_id, numero_scena, request.form.get("orologio") == "1",
                          soglia if soglia and soglia > 0 else None,
                          request.form.get("orologio_sirena") == "1")
    soglia_alba = request.form.get("alba_soglia", type=int)
    db.set_scena_alba(indagine_id, numero_scena, request.form.get("alba_inizio") == "1",
                      soglia_alba if soglia_alba and soglia_alba > 0 else None,
                      request.form.get("alba_sirena") == "1")
    if request.form.get("rimuovi_immagine") == "1":
        db.upsert_scena_gif(indagine_id, numero_scena, None)
    return redirect(url_for(".indagini_editor", indagine_id=indagine_id))


@bp.route("/sfondi-luogo/<int:location_id>")
def sfondo_location(location_id):
    """Serve lo sfondo di un luogo salvato nel DB. Pubblico come quello di scena:
    la player view ne ha bisogno."""
    risultato = db.get_sfondo_location_file(location_id)
    if not risultato:
        abort(404)
    data, mime = risultato
    resp = Response(data, mimetype=mime or "application/octet-stream")
    resp.headers["Cache-Control"] = "public, max-age=31536000, immutable"
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.add_etag()
    return resp.make_conditional(request)


@bp.route("/<int:indagine_id>/scene/<int:numero_scena>/sfondo")
def indagini_scena_sfondo(indagine_id, numero_scena):
    """Serve l'immagine di sfondo salvata nel DB. Accessibile anche in
    modalità giocatrice: la player view ne ha bisogno."""
    indagine = db.get_indagine(indagine_id)
    if not indagine or _nascosta_alla_giocatrice(indagine):
        abort(404)
    risultato = db.get_scena_gif_file(indagine_id, numero_scena)
    if not risultato:
        abort(404)
    data, mime = risultato
    resp = Response(data, mimetype=mime or "application/octet-stream")
    resp.headers["Cache-Control"] = "public, max-age=31536000, immutable"
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.add_etag()
    return resp.make_conditional(request)


@bp.route("/<int:indagine_id>/nodi/nuovo", methods=["POST"])
@richiedi_master
def indagini_nuovo_nodo(indagine_id):
    titolo = request.form["titolo"].strip()
    numero_nodo = int(request.form.get("numero_nodo") or 0)
    descrizione = db.testo_o_null(request.form.get("descrizione"))
    immagine_url = db.testo_o_null(request.form.get("immagine_url"))
    regola_sblocco = request.form.get("regola_sblocco", "TUTTI")
    tipo_speciale = db.testo_o_null(request.form.get("tipo_speciale"))
    punto_interesse = db.testo_o_null(request.form.get("punto_interesse"))
    db.add_nodo(indagine_id, numero_nodo, titolo, descrizione, immagine_url, regola_sblocco, tipo_speciale,
                punto_interesse)
    return redirect(url_for(".indagini_editor", indagine_id=indagine_id))


@bp.route("/<int:indagine_id>/nodi/<int:nodo_id>/edita", methods=["POST"])
@richiedi_master
def indagini_edita_nodo(indagine_id, nodo_id):
    titolo = request.form["titolo"].strip()
    numero_nodo = int(request.form.get("numero_nodo") or 0)
    descrizione = db.testo_o_null(request.form.get("descrizione"))
    immagine_url = db.testo_o_null(request.form.get("immagine_url"))
    regola_sblocco = request.form.get("regola_sblocco", "TUTTI")
    tipo_speciale = db.testo_o_null(request.form.get("tipo_speciale"))
    kwargs = dict(
        titolo=titolo,
        numero_nodo=numero_nodo,
        descrizione=descrizione,
        immagine_url=immagine_url,
        regola_sblocco=regola_sblocco,
        tipo_speciale=tipo_speciale,
        punto_interesse=db.testo_o_null(request.form.get("punto_interesse")),
    )
    livello_sfx_str = request.form.get("livello_sfx", "").strip()
    if livello_sfx_str in ("1", "2", "3"):
        kwargs["livello_sfx"] = int(livello_sfx_str)
        kwargs["livello_sfx_manuale"] = True
    db.update_nodo(nodo_id, **kwargs)
    return redirect(url_for(".indagini_editor", indagine_id=indagine_id))


@bp.route("/<int:indagine_id>/nodi/<int:nodo_id>/ricalcola-sfx", methods=["POST"])
@richiedi_master
def indagini_ricalcola_sfx(indagine_id, nodo_id):
    db.ricalcola_livello_sfx_singolo(nodo_id)
    return redirect(url_for(".indagini_editor", indagine_id=indagine_id))


@bp.route("/<int:indagine_id>/nodi/<int:nodo_id>/elimina", methods=["POST"])
@richiedi_master
def indagini_elimina_nodo(indagine_id, nodo_id):
    db.delete_nodo(nodo_id)
    return redirect(url_for(".indagini_editor", indagine_id=indagine_id))


@bp.route("/<int:indagine_id>/collegamenti/nuovo", methods=["POST"])
@richiedi_master
def indagini_nuovo_collegamento(indagine_id):
    genitore_id = int(request.form["nodo_genitore_id"])
    figlio_id = int(request.form["nodo_figlio_id"])
    if genitore_id != figlio_id:
        db.add_collegamento(indagine_id, genitore_id, figlio_id)
    return redirect(url_for(".indagini_editor", indagine_id=indagine_id))


@bp.route("/<int:indagine_id>/collegamenti/<int:collegamento_id>/elimina", methods=["POST"])
@richiedi_master
def indagini_elimina_collegamento(indagine_id, collegamento_id):
    db.delete_collegamento(collegamento_id)
    return redirect(url_for(".indagini_editor", indagine_id=indagine_id))


@bp.route("/<int:indagine_id>/live")
@richiedi_master
def indagini_live(indagine_id):
    indagine = db.get_indagine(indagine_id)
    if not indagine:
        flash("Indagine non trovata.")
        return redirect(url_for(".lista_indagini"))
    nodi = db.get_nodi_indagine(indagine_id)
    collegamenti = db.get_collegamenti(indagine_id)
    cronologia_attiva = db.get_cronologia_attiva(indagine_id)
    stati_sblocco = db.get_stato_nodi_cronologia(cronologia_attiva["id"]) if cronologia_attiva else {}
    scena_corrente_val = _scena_corrente_effettiva(nodi, cronologia_attiva)
    nodi = _merge_sblocco_in_nodi(nodi, stati_sblocco)
    stati = _calcola_stati_nodi(nodi, collegamenti, stati_sblocco, scena_corrente=scena_corrente_val)
    cronologie = db.get_cronologie_indagine(indagine_id)
    info_scene = db.get_scene_gifs(indagine_id)
    graph_data = _json_per_script({
        "nodi": nodi,
        "collegamenti": collegamenti,
        "stati": stati,
        "cronologia_id": cronologia_attiva["id"] if cronologia_attiva else None,
        "scena_corrente": scena_corrente_val,
        "sipario_aperto": cronologia_attiva.get("sipario_aperto", False) if cronologia_attiva else False,
        "punti_interesse": _punti_interesse_indagine(
            indagine_id, nodi, stati_sblocco, cronologia_attiva, scena_corrente_val, per_master=True),
        "lista_mostrata": _lista_mostrata(cronologia_attiva, scena_corrente_val),
        "orologio": _orologio(indagine_id, nodi, stati_sblocco, cronologia_attiva, scena_corrente_val),
        "alba": _alba(indagine_id, cronologia_attiva),
        # Le scene lavagna di solito non hanno indizi: senza questo elenco
        # "Avanza →" non ci arriverebbe mai. Vista solo master.
        "scene_lavagna": sorted(n for n, info in info_scene.items() if info["lavagna"]),
        # Idem per le scene "solo GIF": il finale di solito è senza indizi.
        "scene_solo_gif": sorted(n for n, info in info_scene.items() if info["solo_gif"]),
    })
    return render_template(
        "indagini_live.html",
        active="indagini",
        indagine=indagine,
        cronologia_attiva=cronologia_attiva,
        cronologie=cronologie,
        graph_data=graph_data,
    )


@bp.route("/<int:indagine_id>/stato-live")
@richiedi_master
def indagini_stato_live(indagine_id):
    return _polling_in_cache(("live", indagine_id), lambda: _stato_live(indagine_id))


def _stato_live(indagine_id):
    """API JSON per sincronizzare la vista live master con comandi esterni
    come copione, player controls e toggle sipario."""
    indagine = db.get_indagine(indagine_id)
    if not indagine:
        return jsonify({"error": "non trovata"}), 404
    cronologia_attiva = db.get_cronologia_attiva(indagine_id)
    nodi, stati_sblocco = db.get_nodi_con_stato(
        indagine_id, cronologia_attiva["id"] if cronologia_attiva else None)
    collegamenti = db.get_collegamenti(indagine_id)
    scene = db.get_scene_info(indagine_id)
    scena_corrente_val = _scena_corrente_effettiva(nodi, cronologia_attiva)
    stati = _calcola_stati_nodi(nodi, collegamenti, stati_sblocco, scena_corrente=scena_corrente_val)
    return jsonify({
        "cronologia_id": cronologia_attiva["id"] if cronologia_attiva else None,
        "scena_corrente": scena_corrente_val,
        "sipario_aperto": cronologia_attiva.get("sipario_aperto", False) if cronologia_attiva else False,
        "stati": stati,
        "punti_interesse": _punti_interesse_indagine(
            indagine_id, nodi, stati_sblocco, cronologia_attiva, scena_corrente_val, per_master=True,
            scene=scene),
        "lista_mostrata": _lista_mostrata(cronologia_attiva, scena_corrente_val),
        "orologio": _orologio(indagine_id, nodi, stati_sblocco, cronologia_attiva, scena_corrente_val,
                              scene=scene),
        "alba": _alba(indagine_id, cronologia_attiva, scene=scene),
    })


@bp.route("/<int:indagine_id>/reset", methods=["POST"])
@richiedi_master
def indagini_reset(indagine_id):
    db.disattiva_cronologia_attiva(indagine_id)
    flash("Cronologia archiviata. La prossima indagine partirà da zero al primo sblocco.")
    return redirect(url_for(".indagini_live", indagine_id=indagine_id))


@bp.route("/<int:indagine_id>/nodi/<int:nodo_id>/sblocca", methods=["POST"])
@richiedi_master
def indagini_sblocca_nodo(indagine_id, nodo_id):
    nodo = db.get_nodo(nodo_id)
    if not nodo or nodo["indagine_id"] != indagine_id:
        return jsonify({"error": "nodo non trovato"}), 404
    manuale = request.json.get("manuale", True) if request.is_json else True

    cronologia_attiva = db.get_cronologia_attiva(indagine_id)
    cronologia_nuova = None
    if not cronologia_attiva:
        nome = f"Cronologia del {datetime.now().strftime('%d/%m/%Y %H:%M')}"
        cronologia_nuova = db.crea_cronologia(indagine_id, nome)
        cronologia_attiva = cronologia_nuova

    db.sblocca_nodo(nodo_id, manuale, cronologia_attiva["id"])

    nodi = db.get_nodi_indagine(indagine_id)
    collegamenti = db.get_collegamenti(indagine_id)
    stati_sblocco = db.get_stato_nodi_cronologia(cronologia_attiva["id"])
    scena_corrente_val = _scena_corrente_effettiva(nodi, cronologia_attiva)
    nodi = _merge_sblocco_in_nodi(nodi, stati_sblocco)
    stati = _calcola_stati_nodi(nodi, collegamenti, stati_sblocco, scena_corrente=scena_corrente_val)
    return jsonify({
        "nodi": nodi,
        "stati": stati,
        "punti_interesse": _punti_interesse_indagine(
            indagine_id, nodi, stati_sblocco, cronologia_attiva, scena_corrente_val, per_master=True),
        "orologio": _orologio(indagine_id, nodi, stati_sblocco, cronologia_attiva, scena_corrente_val),
        "cronologia_nuova": {
            "id": cronologia_nuova["id"],
            "nome": cronologia_nuova["nome"],
            "creata_il": str(cronologia_nuova["creata_il"]),
        } if cronologia_nuova else None,
    })


@bp.route("/<int:indagine_id>/cronologie/<int:cronologia_id>/attiva", methods=["POST"])
@richiedi_master
def indagini_attiva_cronologia(indagine_id, cronologia_id):
    db.attiva_cronologia(cronologia_id, indagine_id)
    return redirect(url_for(".indagini_live", indagine_id=indagine_id))


@bp.route("/<int:indagine_id>/cronologie/<int:cronologia_id>/elimina", methods=["POST"])
@richiedi_master
def indagini_elimina_cronologia(indagine_id, cronologia_id):
    db.elimina_cronologia(cronologia_id)
    return redirect(url_for(".indagini_live", indagine_id=indagine_id))


@bp.route("/<int:indagine_id>/cronologie/<int:cronologia_id>/rinomina", methods=["POST"])
@richiedi_master
def indagini_rinomina_cronologia(indagine_id, cronologia_id):
    nome = (request.json.get("nome", "") if request.is_json else request.form.get("nome", "")).strip()
    if not nome:
        return jsonify({"error": "nome vuoto"}), 400
    db.rinomina_cronologia(cronologia_id, nome)
    return jsonify({"nome": nome})


@bp.route("/<int:indagine_id>/avanza-scena", methods=["POST"])
@richiedi_master
def indagini_avanza_scena(indagine_id):
    req_scena = request.json.get("scena_corrente") if request.is_json else None
    nuova_scena = int(req_scena) if req_scena is not None else 2

    cronologia_attiva = db.get_cronologia_attiva(indagine_id)
    cronologia_nuova = None
    if not cronologia_attiva:
        nome = f"Cronologia del {datetime.now().strftime('%d/%m/%Y %H:%M')}"
        cronologia_nuova = db.crea_cronologia(indagine_id, nome)
        cronologia_attiva = cronologia_nuova

    sipario_aperto = cronologia_attiva.get("sipario_aperto", False)
    db.avanza_scena_cronologia(cronologia_attiva["id"], nuova_scena)
    # La conversazione finisce con la scena: il biglietto degli spunti si chiude
    # e non ricompare tornando indietro (le voci già chieste restano segnate)
    db.modifica_spunti(cronologia_attiva["id"], lambda stato, _: (
        {**stato, "aperta": None}
        if stato["aperta"] and not stato["aperta"].startswith(f"{nuova_scena}|") else None))
    # Entrando in una scena la lavagna segue il segno dell'editor; il copione
    # può poi commutarla a mano (indagini_stato_lavagna).
    lavagna_aperta = db.scena_e_lavagna(indagine_id, nuova_scena)
    db.set_lavagna_aperta(cronologia_attiva["id"], lavagna_aperta)
    # Entrando nella scena dove parte l'alba, se è spenta si accende a zero
    # (accesa resta com'è: tornare indietro di scena non la azzera)
    if nuova_scena in db.get_scene_alba(indagine_id):
        db.modifica_alba(cronologia_attiva["id"], lambda attiva, tacche: (True, tacche if attiva else 0))
    if nuova_scena == 0:
        db.set_sipario_aperto(cronologia_attiva["id"], True)
        sipario_aperto = True

    nodi = db.get_nodi_indagine(indagine_id)
    collegamenti = db.get_collegamenti(indagine_id)
    stati_sblocco = db.get_stato_nodi_cronologia(cronologia_attiva["id"])
    nodi = _merge_sblocco_in_nodi(nodi, stati_sblocco)
    stati = _calcola_stati_nodi(nodi, collegamenti, stati_sblocco, scena_corrente=nuova_scena)

    return jsonify({
        "scena_corrente": nuova_scena,
        "sipario_aperto": sipario_aperto,
        "lavagna_aperta": lavagna_aperta,
        "stati": stati,
        "punti_interesse": _punti_interesse_indagine(
            indagine_id, nodi, stati_sblocco, cronologia_attiva, nuova_scena, per_master=True),
        "lista_mostrata": _lista_mostrata(db.get_cronologia_attiva(indagine_id), nuova_scena),
        "orologio": _orologio(indagine_id, nodi, stati_sblocco, cronologia_attiva, nuova_scena),
        "alba": _alba(indagine_id, db.get_cronologia_attiva(indagine_id)),
        "cronologia_nuova": {
            "id": cronologia_nuova["id"],
            "nome": cronologia_nuova["nome"],
            "creata_il": str(cronologia_nuova["creata_il"]),
        } if cronologia_nuova else None,
    })


@bp.route("/<int:indagine_id>/player")
def indagini_player(indagine_id):
    """Pagina player-facing: mostra solo gli indizi scoperti, senza controlli DM.
    Pensata per screenshare Discord — si aggiorna via polling."""
    indagine = db.get_indagine(indagine_id)
    if not indagine:
        flash("Indagine non trovata.")
        return redirect(url_for(".lista_indagini"))
    if _nascosta_alla_giocatrice(indagine):
        flash("Questa indagine non è ancora disponibile.")
        return redirect(url_for(".lista_indagini"))
    nodi = db.get_nodi_indagine(indagine_id)
    collegamenti = db.get_collegamenti(indagine_id)
    cronologia_attiva = db.get_cronologia_attiva(indagine_id)
    stati_sblocco = db.get_stato_nodi_cronologia(cronologia_attiva["id"]) if cronologia_attiva else {}
    scena_corrente_val = _scena_corrente_effettiva(nodi, cronologia_attiva)
    punti_interesse = _punti_interesse_indagine(indagine_id, nodi, stati_sblocco, cronologia_attiva, scena_corrente_val)
    orologio = _orologio_player(indagine_id, nodi, stati_sblocco, cronologia_attiva, scena_corrente_val)
    alba = _alba_player(indagine_id, cronologia_attiva)
    nodi = _redigi_nodi_non_scoperti(_merge_sblocco_in_nodi(nodi, stati_sblocco))
    scoperti_ids = [nid for nid, stato in stati_sblocco.items() if stato.get("scoperto")]
    sipario_aperto = cronologia_attiva.get("sipario_aperto", False) if cronologia_attiva else False
    scene_gifs = _scene_gifs_display(indagine_id)
    scene_gifs_str = {str(k): v for k, v in scene_gifs.items()}
    graph_data = _json_per_script(_spegni_hud_se_solo_gif(indagine_id, scena_corrente_val, {
        "nodi": nodi,
        "collegamenti": collegamenti,
        "scoperti_ids": scoperti_ids,
        "scena_corrente": scena_corrente_val,
        "sipario_aperto": sipario_aperto,
        "scene_gifs": scene_gifs_str,
        "punti_interesse": punti_interesse,
        "orologio": orologio,
        "alba": alba,
        "spunti": _spunti_player(cronologia_attiva, scena_corrente_val),
        "lavagna": _lavagna_player(cronologia_attiva, scoperti_ids),
    }))
    return render_template(
        "indagini_player.html",
        indagine=indagine,
        graph_data=graph_data,
        sipario_aperto=sipario_aperto,
        puo_gestire_lavagna=utente_e_master(),
    )


@bp.route("/<int:indagine_id>/stato-player")
def indagini_stato_player(indagine_id):
    # La risposta dipende da chi guarda (404 per le indagini nascoste)
    chiave = ("player", indagine_id, vista_ristretta())
    return _json_con_etag(_polling_in_cache(chiave, lambda: _stato_player(indagine_id)))


def _json_con_etag(risposta):
    """Risposta JSON con ETag sul contenuto: se non è cambiato niente il
    client riceve un 304 senza corpo (e la pagina non ridisegna nulla)."""
    if isinstance(risposta, tuple):
        return risposta
    if risposta.status_code != 200:
        return risposta
    resp = risposta
    resp.add_etag()
    return resp.make_conditional(request)


def _stato_player(indagine_id):
    """API JSON leggera per il polling della player view.
    Ritorna solo gli ID dei nodi scoperti e la scena corrente."""
    indagine = db.get_indagine(indagine_id)
    if not indagine or _nascosta_alla_giocatrice(indagine):
        return jsonify({"error": "non trovata"}), 404
    cronologia_attiva = db.get_cronologia_attiva(indagine_id)
    if not cronologia_attiva:
        nodi = db.get_nodi_indagine(indagine_id)
        prima_scena = _prima_scena_nodi(nodi)
        return jsonify(_spegni_hud_se_solo_gif(indagine_id, prima_scena, {
            "scoperti_ids": [],
            "scena_corrente": prima_scena,
            "sipario_aperto": False,
            "nodi": [],
            "punti_interesse": _punti_interesse_indagine(indagine_id, nodi, {}, None, prima_scena),
            "orologio": _orologio_player(indagine_id, nodi, {}, None, prima_scena),
            "alba": None,
            "spunti": None,
            "lavagna": _lavagna_player(None, []),
        }))
    nodi, stati_sblocco = db.get_nodi_con_stato(indagine_id, cronologia_attiva["id"])
    scene = db.get_scene_info(indagine_id, con_sfondi=True)
    scoperti_ids = [nodo_id for nodo_id, stato in stati_sblocco.items() if stato.get("scoperto")]
    scene_gifs = _scene_gifs_display(indagine_id, scene)
    scene_gifs_str = {str(k): v for k, v in scene_gifs.items()}
    # La pagina player riceve al primo caricamento solo stub dei nodi non
    # scoperti: qui alleghiamo i dati completi dei nodi ormai scoperti, così
    # il frontend può renderizzare quelli rivelati durante la sessione.
    nodi = _merge_sblocco_in_nodi(nodi, stati_sblocco)
    nodi_scoperti = [n for n in nodi if n.get("scoperto")]
    scena_corrente_val = _scena_corrente_effettiva(nodi, cronologia_attiva)
    return jsonify(_spegni_hud_se_solo_gif(indagine_id, scena_corrente_val, {
        "scoperti_ids": scoperti_ids,
        "scena_corrente": scena_corrente_val,
        "sipario_aperto": cronologia_attiva.get("sipario_aperto", False),
        "nodi": nodi_scoperti,
        "scene_gifs": scene_gifs_str,
        "punti_interesse": _punti_interesse_indagine(
            indagine_id, nodi, stati_sblocco, cronologia_attiva, scena_corrente_val, scene=scene),
        "orologio": _orologio_player(indagine_id, nodi, stati_sblocco, cronologia_attiva, scena_corrente_val,
                                     scene=scene),
        "alba": _alba_player(indagine_id, cronologia_attiva, scene=scene),
        "spunti": _spunti_player(cronologia_attiva, scena_corrente_val),
        "lavagna": _lavagna_player(cronologia_attiva, scoperti_ids),
    }, scene=scene))


@bp.route("/<int:indagine_id>/scene/<int:numero_scena>/punti-extra", methods=["POST"])
@richiedi_master
def indagini_salva_punti_extra(indagine_id, numero_scena):
    db.set_punti_extra_scena(indagine_id, numero_scena, request.form.get("punti_extra", ""))
    return redirect(url_for(".indagini_editor", indagine_id=indagine_id))


@bp.route("/<int:indagine_id>/punti-extra/esaminato", methods=["POST"])
@richiedi_master
def indagini_toggle_punto_extra(indagine_id):
    """Barra (o ripristina) un'esca della scena corrente: non avendo un nodo
    da sbloccare, la segna a mano il master dalla vista live."""
    etichetta = ((request.json or {}).get("etichetta") or "").strip() if request.is_json else ""
    if not etichetta:
        return jsonify({"error": "etichetta vuota"}), 400
    cronologia = db.get_cronologia_attiva(indagine_id)
    if not cronologia:
        nome = f"Cronologia del {datetime.now().strftime('%d/%m/%Y %H:%M')}"
        cronologia = db.crea_cronologia(indagine_id, nome)
    nodi = db.get_nodi_indagine(indagine_id)
    scena = _scena_corrente_effettiva(nodi, cronologia)
    db.toggle_punto_extra_esaminato(cronologia["id"], _chiave_punto_extra(scena, etichetta))
    cronologia = db.get_cronologia_attiva(indagine_id)
    stati_sblocco = db.get_stato_nodi_cronologia(cronologia["id"])
    return jsonify({
        "punti_interesse": _punti_interesse_indagine(
            indagine_id, nodi, stati_sblocco, cronologia, scena, per_master=True),
        "orologio": _orologio(indagine_id, nodi, stati_sblocco, cronologia, scena),
    })


@bp.route("/<int:indagine_id>/orologio", methods=["POST"])
@richiedi_master
def indagini_orologio(indagine_id):
    """Correzione a mano dell'orologio della scena corrente, per il tavolo.
    JSON {"azione": "piu" | "meno" | "reset"}."""
    azione = (request.get_json(silent=True) or {}).get("azione")
    if azione not in ("piu", "meno", "reset"):
        return jsonify({"error": "azione non valida"}), 400
    cronologia = db.get_cronologia_attiva(indagine_id)
    if not cronologia:
        nome = f"Cronologia del {datetime.now().strftime('%d/%m/%Y %H:%M')}"
        cronologia = db.crea_cronologia(indagine_id, nome)
    nodi = db.get_nodi_indagine(indagine_id)
    scena = _scena_corrente_effettiva(nodi, cronologia)
    stati_sblocco = db.get_stato_nodi_cronologia(cronologia["id"])
    stato = _orologio(indagine_id, nodi, stati_sblocco, cronologia, scena)
    if not stato:
        return jsonify({"error": "la scena non ha l'orologio"}), 409
    base = stato["base"]
    if azione == "piu":
        applica = lambda o: max(o, -base) + 1
    elif azione == "meno":
        applica = lambda o: max(o - 1, -base)
    else:
        applica = lambda o: -base
    db.modifica_orologio_offset(cronologia["id"], scena, applica)
    cronologia = db.get_cronologia_attiva(indagine_id)
    return jsonify({"orologio": _orologio(indagine_id, nodi, stati_sblocco, cronologia, scena)})


@bp.route("/<int:indagine_id>/tempo", methods=["GET", "POST"])
@richiedi_master
def indagini_tempo(indagine_id):
    """L'alba dell'indagine, il tempo della partita (bottoni @tempo e
    @tempo-reset del copione, riquadro Alba della vista live).
    GET → stato. POST JSON {"azione": "piu" | "meno" | "reset"}: "piu" la
    accende se è spenta, "reset" la azzera e la spegne (in player view la luce
    sparisce). Un eventuale "scena" nel JSON è ignorato: l'alba non è di una
    scena. Risponde {"alba": stato | null}."""
    if request.method == "POST":
        azione = (request.get_json(silent=True) or {}).get("azione")
        if azione not in ("piu", "meno", "reset"):
            return jsonify({"error": "azione non valida"}), 400
        cronologia = db.get_cronologia_attiva(indagine_id)
        if not cronologia:
            nome = f"Cronologia del {datetime.now().strftime('%d/%m/%Y %H:%M')}"
            cronologia = db.crea_cronologia(indagine_id, nome)
        if azione == "piu":
            applica = lambda attiva, tacche: (True, (tacche if attiva else 0) + 1)
        elif azione == "meno":
            applica = lambda attiva, tacche: (attiva, tacche - 1)
        else:
            applica = lambda attiva, tacche: (False, 0)
        db.modifica_alba(cronologia["id"], applica)
    return jsonify({"alba": _alba(indagine_id, db.get_cronologia_attiva(indagine_id))})


@bp.route("/<int:indagine_id>/lista-esamina", methods=["POST"])
@richiedi_master
def indagini_lista_esamina(indagine_id):
    """Mostra (o nasconde) ai giocatori la lista "Da esaminare" di una scena.
    JSON: {"scena": n (default: scena corrente), "mostra": true/false (default true)}."""
    dati = request.json if request.is_json else {}
    cronologia = db.get_cronologia_attiva(indagine_id)
    if not cronologia:
        nome = f"Cronologia del {datetime.now().strftime('%d/%m/%Y %H:%M')}"
        cronologia = db.crea_cronologia(indagine_id, nome)
    nodi = db.get_nodi_indagine(indagine_id)
    scena_corrente = _scena_corrente_effettiva(nodi, cronologia)
    scena = int(dati["scena"]) if dati.get("scena") is not None else scena_corrente
    db.set_lista_mostrata(cronologia["id"], scena, dati.get("mostra", True) is not False)
    cronologia = db.get_cronologia_attiva(indagine_id)
    stati_sblocco = db.get_stato_nodi_cronologia(cronologia["id"])
    return jsonify({
        "scena": scena,
        "scena_corrente": scena_corrente,
        "lista_mostrata": _lista_mostrata(cronologia, scena_corrente),
        "punti_interesse": _punti_interesse_indagine(
            indagine_id, nodi, stati_sblocco, cronologia, scena_corrente, per_master=True),
    })


def _testo_spunti(v):
    """Stringa ripulita, o None se il valore non è un testo accettabile."""
    if not isinstance(v, str) or len(v) > copioni.SPUNTI_MAX_TESTO:
        return None
    return " ".join(v.split())


def _applica_spunti(stato, dati, scena):
    """Applica un'azione del master agli spunti. Ritorna (stato, errore, status):
    stato None se non c'è nulla da scrivere."""
    azione = dati.get("azione")
    if azione == "chiudi":
        return {**stato, "aperta": None}, None, 200
    nome = _testo_spunti(dati.get("nome"))
    if azione not in ("mostra", "chiesto") or not nome:
        return None, "richiesta non valida", 400
    chiave = _chiave_spunti(scena, nome)
    scheda = stato["schede"].get(chiave)

    if azione == "chiesto":
        voce = _testo_spunti(dati.get("voce"))
        if not voce:
            return None, "richiesta non valida", 400
        trovata = next((v for v in (scheda or {}).get("voci", [])
                        if v["testo"].casefold() == voce.casefold()), None)
        # Segnare una voce mai mostrata la rivelerebbe: si rifiuta
        if trovata is None:
            return None, "Questa voce non è ancora sul biglietto.", 409
        trovata["chiesto"] = dati.get("chiesto", True) is not False
        return stato, None, 200

    voci = dati.get("voci")
    promemoria = _testo_spunti(dati.get("promemoria") or "")
    if not isinstance(voci, list) or len(voci) > copioni.SPUNTI_MAX_VOCI or promemoria is None:
        return None, "richiesta non valida", 400
    voci = [_testo_spunti(v) for v in voci]
    if not all(voci) or not (voci or promemoria):
        return None, "richiesta non valida", 400
    scheda = scheda or {"nome": nome, "promemoria": "", "voci": []}
    scheda["promemoria"] = promemoria or scheda["promemoria"]
    presenti = {v["testo"].casefold() for v in scheda["voci"]}
    for testo in voci:
        if testo.casefold() not in presenti:
            presenti.add(testo.casefold())
            scheda["voci"].append({"testo": testo, "chiesto": False})
    stato["schede"][chiave] = scheda
    stato["aperta"] = chiave
    return stato, None, 200


@bp.route("/<int:indagine_id>/spunti", methods=["GET", "POST"])
@richiedi_master
def indagini_spunti(indagine_id):
    """Spunti di conversazione (@spunti del copione), solo per il master.
    GET: il biglietto che la giocatrice ha davanti. POST JSON:
    {"azione": "mostra", "nome", "promemoria", "voci"} apre il biglietto del
    personaggio, o gli aggiunge voci se c'era già nella scena;
    {"azione": "chiesto", "nome", "voce", "chiesto"} spegne o riaccende una voce;
    {"azione": "chiudi"} lo toglie dallo schermo."""
    if not db.get_indagine(indagine_id):
        return jsonify({"error": "non trovata"}), 404
    cronologia = db.get_cronologia_attiva(indagine_id)
    prima_scena = _prima_scena_nodi(db.get_nodi_indagine(indagine_id))
    scena = (cronologia or {}).get("scena_corrente") or prima_scena
    # In una scena "solo GIF" la giocatrice non vede nessun biglietto
    solo_gif = db.scena_e_solo_gif(indagine_id, scena)
    if request.method == "GET":
        return jsonify({"spunti": None if solo_gif else _spunti_player(cronologia, scena)})

    dati = request.get_json(silent=True)
    if not isinstance(dati, dict):
        return jsonify({"error": "richiesta non valida"}), 400
    # Prova a vuoto: una richiesta sbagliata non deve creare una partita
    _, errore, status = _applica_spunti(db.leggi_spunti(cronologia), dati, scena)
    if errore:
        return jsonify({"error": errore}), status
    if solo_gif and dati["azione"] == "mostra":
        return jsonify({"error": "Scena solo GIF: qui il biglietto non si vede."}), 409
    if not cronologia:
        if dati["azione"] == "chiudi":
            return jsonify({"spunti": None})
        nome = f"Cronologia del {datetime.now().strftime('%d/%m/%Y %H:%M')}"
        cronologia = db.crea_cronologia(indagine_id, nome)

    esito = {}

    def applica(stato, scena_ora):
        # Scena ed esito si decidono qui, a riga bloccata
        scena_vera = scena_ora or prima_scena
        nuovo, esito["errore"], esito["status"] = _applica_spunti(stato, dati, scena_vera)
        esito["spunti"] = _biglietto_aperto(nuovo or stato, scena_vera)
        return nuovo

    db.modifica_spunti(cronologia["id"], applica)
    if esito.get("errore"):
        return jsonify({"error": esito["errore"]}), esito["status"]
    return jsonify({"spunti": None if solo_gif else esito.get("spunti")})


def _lavagna_corrente(indagine_id):
    """(cronologia attiva, id scoperti) per le rotte della lavagna."""
    cronologia = db.get_cronologia_attiva(indagine_id)
    scoperti = []
    if cronologia:
        stati = db.get_stato_nodi_cronologia(cronologia["id"])
        scoperti = [nid for nid, s in stati.items() if s.get("scoperto")]
    return cronologia, scoperti


@bp.route("/<int:indagine_id>/lavagna")
def indagini_lavagna(indagine_id):
    """Stato della lavagna, per l'aggiornamento rapido mentre è aperta.
    Pubblico come stato-player: contiene solo indizi già scoperti."""
    # Interrogata ogni secondo da ogni schermo che ha la lavagna aperta: con
    # la cache del polling il database la vede una volta al secondo in tutto.
    def calcola():
        indagine = db.get_indagine(indagine_id)
        if not indagine or _nascosta_alla_giocatrice(indagine):
            return jsonify({"error": "non trovata"}), 404
        cronologia, scoperti = _lavagna_corrente(indagine_id)
        return jsonify(_lavagna_player(cronologia, scoperti))

    return _polling_in_cache(("lavagna", indagine_id, vista_ristretta()), calcola)


# Spostare le carte e tendere o tagliare i fili è il gioco della lavagna, e lo
# fa anche la giocatrice; togliere o rimettere indizi resta del master.
LAVAGNA_OP_GIOCATRICE = {"sposta", "collega", "taglia"}
LAVAGNA_OP_MASTER = LAVAGNA_OP_GIOCATRICE | {"togli", "rimetti"}


def _id_intero(v):
    return v if isinstance(v, int) and not isinstance(v, bool) else None


def _applica_op_lavagna(stato, dati, scoperti):
    """Applica un'operazione allo stato corrente (già letto sotto lock).
    `posizioni`, facoltativo su ogni operazione, fissa le carte ancora nella
    griglia predefinita: il client la manda prima di cambiare la disposizione."""
    stato = _normalizza_lavagna(stato, scoperti)
    nuove = _normalizza_lavagna({"posizioni": dati.get("posizioni")}, scoperti)["posizioni"]
    stato["posizioni"].update(nuove)

    op = dati["op"]
    if op in ("collega", "taglia"):
        a, b = _id_intero(dati.get("a")), _id_intero(dati.get("b"))
        if a is None or b is None or a == b or a not in scoperti or b not in scoperti:
            return stato
        filo = [min(a, b), max(a, b)]
        if op == "collega" and filo not in stato["fili"] and len(stato["fili"]) < LAVAGNA_MAX_FILI:
            stato["fili"].append(filo)
        elif op == "taglia":
            stato["fili"] = [f for f in stato["fili"] if f != filo]
    elif op in ("togli", "rimetti"):
        nid = _id_intero(dati.get("id"))
        if nid is None or nid not in scoperti:
            return stato
        stato["posizioni"].pop(str(nid), None)
        if op == "togli" and nid not in stato["rimossi"]:
            stato["rimossi"].append(nid)
        elif op == "rimetti":
            stato["rimossi"] = [x for x in stato["rimossi"] if x != nid]
    return stato


@bp.route("/<int:indagine_id>/lavagna", methods=["POST"])
def indagini_modifica_lavagna(indagine_id):
    """Una modifica alla lavagna: {"op": ..., "posizioni"?: {...}, ...}.
    Si modifica solo con
    indizi scoperti nella cronologia attiva."""
    dati = request.get_json(silent=True)
    if not isinstance(dati, dict) or dati.get("op") not in LAVAGNA_OP_MASTER:
        return jsonify({"error": "operazione non valida"}), 400
    if dati["op"] not in LAVAGNA_OP_GIOCATRICE and not utente_e_master():
        return jsonify({"ok": False, "errore": "Autenticazione master richiesta"}), 403
    indagine = db.get_indagine(indagine_id)
    if not indagine or _nascosta_alla_giocatrice(indagine):
        return jsonify({"error": "non trovata"}), 404
    cronologia, scoperti = _lavagna_corrente(indagine_id)
    # Nessun vincolo sulla lavagna aperta per tutti: la giocatrice può
    # aprirla da sé e riordinarla quando vuole.
    if not cronologia:
        return jsonify({"error": "nessuna cronologia attiva"}), 409
    ammessi = set(scoperti)
    # Nella sessione dal PC (sessione_locale.py) la lavagna sta online
    modifica = current_app.extensions.get("sessione_locale", db).modifica_lavagna
    try:
        versione, stato = modifica(
            cronologia["id"], lambda s, altri=(): _applica_op_lavagna(s, dati, ammessi | set(altri)))
    except NonRaggiungibile:
        return jsonify({"error": "lavagna online non raggiungibile"}), 503
    if versione is None:
        return jsonify({"error": "nessuna cronologia attiva"}), 409
    return jsonify({"attiva": bool(cronologia.get("lavagna_aperta")), "cronologia": cronologia["id"],
                    "versione": versione, **stato})


@bp.route("/<int:indagine_id>/lavagna/stato", methods=["POST"])
@richiedi_master
def indagini_stato_lavagna(indagine_id):
    """Passa la player view dalla lavagna agli indizi classici e viceversa,
    in qualunque scena. JSON {"aperta": bool}; senza, inverte lo stato."""
    dati = request.get_json(silent=True) or {}
    cronologia = db.get_cronologia_attiva(indagine_id)
    if not cronologia:
        nome = f"Cronologia del {datetime.now().strftime('%d/%m/%Y %H:%M')}"
        cronologia = db.crea_cronologia(indagine_id, nome)
    db.assicura_colonne_lavagna()
    aperta = dati.get("aperta")
    if not isinstance(aperta, bool):
        aperta = not cronologia.get("lavagna_aperta")
    db.set_lavagna_aperta(cronologia["id"], aperta)
    return jsonify({"lavagna_aperta": aperta})


@bp.route("/<int:indagine_id>/sipario", methods=["POST"])
@richiedi_master
def indagini_sipario(indagine_id):
    cronologia = db.get_cronologia_attiva(indagine_id)
    if not cronologia:
        nome = f"Cronologia del {datetime.now().strftime('%d/%m/%Y %H:%M')}"
        cronologia = db.crea_cronologia(indagine_id, nome)
    nuovo_stato = db.toggle_sipario(indagine_id)
    return jsonify({"success": True, "sipario_aperto": nuovo_stato})
