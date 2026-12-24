import datetime
import hashlib
import hmac
from functools import wraps
import json
import os
import secrets
import time
from urllib.parse import urlparse
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from flask import Flask, render_template, request, redirect, url_for, flash, session, jsonify, make_response, abort, send_from_directory
from werkzeug.exceptions import HTTPException
from werkzeug.security import check_password_hash
from werkzeug.utils import secure_filename

import copioni
import db
from auth import richiedi_master, utente_e_master, vista_ristretta
from blueprints.indagini import bp as indagini_bp
from utils_assets import ottimizza_e_minimizza_assets, ottimizza_sfondo

app = Flask(__name__)
app.config["TEMPLATES_AUTO_RELOAD"] = True
app.config["SEND_FILE_MAX_AGE_DEFAULT"] = 31536000
# {{ valore }} con valore None stamperebbe "None": nei form diventerebbe il
# testo del campo e, al salvataggio, la stringa 'None' nel DB.
app.jinja_env.finalize = lambda valore: "" if valore is None else valore


# Una sola connessione al database per richiesta (vedi db.richiesta_inizia):
# registrato per primo, così vale anche per gli altri hook.
@app.before_request
def _db_inizio_richiesta():
    db.richiesta_inizia()


@app.teardown_request
def _db_fine_richiesta(_errore):
    db.richiesta_finisci()


# Controlli di schema delle indagini una volta all'avvio di ogni worker, fuori
# dalle richieste (vedi db.assicura_schema_indagini). Se il database non
# risponde ora, si rifaranno al primo uso.
try:
    db.assicura_schema_indagini()
except Exception as e:  # noqa: BLE001
    print(f"ATTENZIONE: controllo schema indagini rimandato ({e})")

# Ottimizza e minimizza automaticamente i file statici all'avvio
ottimizza_e_minimizza_assets(app)

# Tetto massimo per il corpo di una richiesta (upload inclusi): rete di sicurezza
# globale contro upload sproporzionati a esaurire memoria/disco.
app.config["MAX_CONTENT_LENGTH"] = 16 * 1024 * 1024

# In produzione l'app gira su Render (che imposta sempre la env RENDER) dietro
# il suo proxy HTTPS: lì request.remote_addr sarebbe l'IP del proxy — uguale per
# tutti — e il rate-limit per IP finirebbe in un unico bucket condiviso.
# ProxyFix recupera il vero client da X-Forwarded-For/-Proto; va attivato SOLO
# dietro un proxy fidato, mai in locale, altrimenti l'header è spoofabile.
_dietro_proxy_render = bool(os.environ.get("RENDER"))
if _dietro_proxy_render:
    from werkzeug.middleware.proxy_fix import ProxyFix
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1)

# Irrobustimento del cookie di sessione: mai leggibile da JavaScript, mai
# inviato su richieste cross-site "mutanti". Secure è automatico su Render
# (sempre HTTPS) e opt-in via variabile d'ambiente altrove, perché in locale
# si gira su http:// e il cookie sparirebbe.
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.config["SESSION_COOKIE_SECURE"] = (
    _dietro_proxy_render
    or os.environ.get("SESSION_COOKIE_SECURE", "").lower() in ("1", "true", "yes")
)

# Estensioni immagine consentite per gli upload e relativo MIME "di fiducia":
# il Content-Type servito NON deve mai derivare dal valore fornito dal client.
_MIME_PER_EXT_IMMAGINE = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".gif": "image/gif",
    ".webp": "image/webp",
}
_MIME_IMMAGINE_CONSENTITI = set(_MIME_PER_EXT_IMMAGINE.values())
_MAX_SFONDO_BYTES = 8 * 1024 * 1024

# Brani caricati per la colonna sonora: stessa regola delle immagini, il MIME
# servito deriva dall'estensione in whitelist, mai dal client.
_MIME_PER_EXT_AUDIO = {
    ".mp3": "audio/mpeg",
    ".ogg": "audio/ogg",
    ".oga": "audio/ogg",
    ".m4a": "audio/mp4",
    ".aac": "audio/aac",
    ".wav": "audio/wav",
    ".flac": "audio/flac",
    ".webm": "audio/webm",
}
_MIME_AUDIO_CONSENTITI = set(_MIME_PER_EXT_AUDIO.values())

# In locale (SQLite, senza DATABASE_URL) il database si crea e si aggiorna da
# solo all'avvio: tabelle e colonne mancanti vengono aggiunte da schema.sql.
if db.is_sqlite():
    db.init_db()

_secret_key = os.environ.get("SECRET_KEY")
if not _secret_key:
    try:
        _secret_key = db.get_o_crea_secret_key()
    except Exception as e:
        # DB non raggiungibile: chiave effimera pur di avviarsi (le sessioni non sopravvivono al riavvio)
        print(f"ATTENZIONE: impossibile leggere la SECRET_KEY dal database ({e}), uso una chiave temporanea.")
        _secret_key = os.urandom(24)
app.secret_key = _secret_key

@app.context_processor
def inietta_modalita_giocatrice():
    # I template ricevono la vista effettiva, non il flag grezzo di sessione:
    # un visitatore anonimo vede l'interfaccia giocatrice, non quella master.
    return {"modalita_giocatrice": vista_ristretta()}


@app.before_request
def _csrf_protezione():
    """CSRF minimale: genera un token per-sessione e lo pretende su ogni
    richiesta mutante (POST/PUT/PATCH/DELETE), da campo form `csrf_token` o
    header `X-CSRFToken`. L'iniezione lato client è centralizzata in base.html."""
    if request.endpoint == "static":
        return
    if "_csrf_token" not in session:
        session["_csrf_token"] = secrets.token_hex(32)
    if request.method in ("POST", "PUT", "PATCH", "DELETE"):
        atteso = session.get("_csrf_token")
        inviato = request.form.get("csrf_token") or request.headers.get("X-CSRFToken")
        if not atteso or not inviato or not hmac.compare_digest(str(atteso), str(inviato)):
            abort(400, description="Token CSRF mancante o non valido.")


if db.TIMING_ATTIVO:
    @app.before_request
    def _timing_inizio():
        request._t0 = time.perf_counter()
        request._cpu0 = time.thread_time()
        db.timing_inizia()

    @app.after_request
    def _timing_fine(response):
        if request.endpoint in ("static", None) or request.path == "/ping" or not hasattr(request, "_t0"):
            return response
        query, db_s, pool_s = db.timing_totali()
        totale = time.perf_counter() - request._t0
        cpu = time.thread_time() - request._cpu0
        print(f"TIMING {request.method} {request.path} {response.status_code} "
              f"totale={totale * 1000:.0f}ms cpu={cpu * 1000:.0f}ms "
              f"query={db_s * 1000:.0f}ms/{query} pool={pool_s * 1000:.0f}ms", flush=True)
        return response


@app.context_processor
def _inietta_csrf_token():
    return {"csrf_token": session.get("_csrf_token", "")}


@app.after_request
def _cache_statici(response):
    if request.endpoint == "static":
        response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        response.headers.pop("Set-Cookie", None)
        response.headers.pop("Vary", None)
    return response


@app.after_request
def _header_di_sicurezza(response):
    """Header difensivi su ogni risposta: niente MIME sniffing, niente pagina
    incorniciata da altri siti (clickjacking), referrer ridotto verso l'esterno
    (gli URL del Registro non finiscono nei log di YouTube o dei font)."""
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    return response


_TITOLI_ERRORE = {
    400: "Richiesta non valida",
    403: "Accesso negato",
    404: "Pagina non trovata",
    405: "Azione non consentita",
    413: "File troppo grande",
    429: "Troppi tentativi",
    500: "Qualcosa si è rotto",
}
_SPIEGAZIONI_ERRORE = {
    400: "La richiesta non è arrivata integra. Se avevi la pagina aperta da molto, ricaricala e riprova.",
    403: "Questa azione è riservata al master.",
    404: "Nel Registro non c'è nulla a questo indirizzo.",
    405: "Questa pagina non accetta l'azione richiesta.",
    413: "Il file supera il limite di 16 MB.",
    429: "Aspetta qualche minuto prima di riprovare.",
    500: "L'errore è stato annotato nel log del server. I dati già salvati non sono stati toccati.",
}


def _vuole_json():
    return request.is_json or request.accept_mimetypes.best == "application/json"


@app.errorhandler(HTTPException)
def _pagina_errore_http(errore):
    codice = errore.code or 500
    if _vuole_json():
        return jsonify({"ok": False, "errore": errore.description or errore.name}), codice
    try:
        return render_template(
            "errore.html", active=None, codice=codice,
            titolo=_TITOLI_ERRORE.get(codice, errore.name),
            spiegazione=_SPIEGAZIONI_ERRORE.get(codice, errore.description),
        ), codice
    except Exception:  # noqa: BLE001 - la pagina d'errore non deve mai fallire a sua volta
        return errore.get_response()


@app.errorhandler(Exception)
def _pagina_errore_interno(errore):
    if app.debug:
        raise errore  # in debug resta il traceback interattivo di Werkzeug
    app.logger.exception("Errore non gestito su %s %s", request.method, request.path)
    if _vuole_json():
        return jsonify({"ok": False, "errore": "Errore interno"}), 500
    try:
        return render_template("errore.html", active=None, codice=500,
                               titolo=_TITOLI_ERRORE[500],
                               spiegazione=_SPIEGAZIONI_ERRORE[500]), 500
    except Exception:  # noqa: BLE001
        return "Errore interno", 500


_versioni_statici = {}


def _versione_statico(filename):
    """Impronta del contenuto di un file statico. Con la cache "immutable" di
    un anno qui sopra, un URL che non cambia mai farebbe usare al browser la
    versione vecchia anche dopo un deploy (e anche dopo un F5): l'impronta
    nell'URL cambia solo quando cambia il file. Calcolata una volta per
    processo, dopo la minimizzazione fatta all'avvio."""
    versione = None if app.debug else _versioni_statici.get(filename)
    if versione is None:
        try:
            with open(os.path.join(app.static_folder, filename), "rb") as f:
                versione = hashlib.md5(f.read()).hexdigest()[:10]
        except OSError:
            versione = ""
        _versioni_statici[filename] = versione
    return versione


@app.url_defaults
def _versiona_statici(endpoint, values):
    if endpoint == "static" and "filename" in values and "v" not in values:
        versione = _versione_statico(values["filename"])
        if versione:
            values["v"] = versione


app.register_blueprint(indagini_bp)

# `solo_master` ora richiede l'autenticazione master (session["sbloccato"]),
# non più il semplice "non è attiva la modalità giocatrice": il default anonimo
# è sola lettura. È un alias di richiedi_master, condiviso con i blueprint.
solo_master = richiedi_master


def _int_or_none(value):
    """Intero da un campo di form; vuoto o non numerico diventa None (un
    valore scritto male non deve far cadere la pagina con un errore 500)."""
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return None


def _int_o(value, default=0):
    numero = _int_or_none(value)
    return default if numero is None else numero


def _url_interno(url):
    """Destinazione di un redirect presa dalla richiesta: solo percorsi di
    questo sito. "//altro.sito" e "/\\altro.sito" iniziano con "/" ma il
    browser li legge come un altro host (open redirect)."""
    if not url or not url.startswith("/") or url.startswith("//") or "\\" in url:
        return "/"
    return url


def _solo_visibili(voci):
    return [v for v in voci or [] if v.get("visibile_giocatrice")]


def _risposta_toggle_visibile(visibile, lista):
    """Dopo un cambio di visibilità: JSON se la richiesta arriva da script
    (la scheda si aggiorna sul posto), altrimenti si torna alla lista."""
    if _vuole_json():
        return jsonify({"ok": True, "visibile": bool(visibile)})
    return redirect(url_for(lista))


def _kwargs_da_form(form, campi, svuota=False):
    """Campi testuali di un form, normalizzati: vuoto o 'None' diventano NULL.
    In creazione i campi vuoti si omettono (valgono i default dello schema);
    con svuota=True (modifica) si passano come None, così un campo svuotato
    nel form si svuota anche nel DB."""
    kwargs = {}
    for campo in campi:
        valore = db.testo_o_null(form.get(campo))
        if valore is not None or svuota:
            kwargs[campo] = valore
    return kwargs

SESSIONE_TEMPLATE_NUMERO = 0

# --- HOME ---

@app.route("/")
def home():
    solo_visibili = vista_ristretta()
    home_data = db.get_home_dashboard_data(solo_visibili=solo_visibili)

    return render_template(
        "home.html",
        active="home",
        stats=home_data["stats"],
        eventi_recenti=home_data["eventi_recenti"],
        dashboard=home_data["dashboard"],
    )


@app.route("/sessione-live")
def sessione_live():
    return redirect(url_for("home"))


@app.route("/mappa-relazioni")
def mappa_relazioni():
    return render_template("mappa_relazioni.html", active="mappa")


@app.route("/mappa-relazioni.json")
def mappa_relazioni_json():
    solo_visibili = vista_ristretta()
    npc_list = db.get_all_npc_full()
    quest_list = db.get_all_quest_full()
    locations = db.get_all_locations_full()
    fazioni = db.get_all_fazioni_full()

    legami_luoghi, legami_npc = db.get_legami_quest()

    if solo_visibili:
        npc_list = _solo_visibili(npc_list)
        quest_list = _solo_visibili(quest_list)
        locations = _solo_visibili(locations)

    npc_ids = {n["id"] for n in npc_list}
    quest_ids = {q["id"] for q in quest_list}
    location_ids = {l["id"] for l in locations}
    fazione_ids = {f["id"] for f in fazioni}

    nodes = []
    links = []

    def add_node(kind, raw_id, label, url, subtitle=""):
        nodes.append({
            "id": f"{kind}:{raw_id}",
            "kind": kind,
            "label": label or "Senza nome",
            "subtitle": subtitle or "",
            "url": url,
        })

    def add_link(source, target, kind, label=""):
        if source and target:
            links.append({"source": source, "target": target, "kind": kind, "label": label})

    for f in fazioni:
        add_node("fazione", f["id"], f.get("nome"), url_for("dettaglio_fazione", fazione_id=f["id"]),
                 f.get("relazione_pg") or "")

    for l in locations:
        add_node("luogo", l["id"], l.get("nome"), url_for("dettaglio_location", location_id=l["id"]),
                 l.get("tipo") or l.get("stato_attuale") or "")
        if l.get("fazione_controllante_id") in fazione_ids:
            add_link(f"luogo:{l['id']}", f"fazione:{l['fazione_controllante_id']}", "controllo", "controllato da")
        if l.get("location_padre_id") in location_ids:
            add_link(f"luogo:{l['id']}", f"luogo:{l['location_padre_id']}", "gerarchia", "dentro")

    for n in npc_list:
        add_node("npc", n["id"], n.get("nome"), url_for("dettaglio_npc", npc_id=n["id"]),
                 n.get("ruolo") or n.get("stato") or "")
        if n.get("fazione_id") in fazione_ids:
            add_link(f"npc:{n['id']}", f"fazione:{n['fazione_id']}", "appartenenza", "fazione")
        if n.get("location_attuale_id") in location_ids:
            add_link(f"npc:{n['id']}", f"luogo:{n['location_attuale_id']}", "presenza", "si trova a")

    for q in quest_list:
        add_node("quest", q["id"], q.get("nome"), url_for("dettaglio_quest", quest_id=q["id"]),
                 q.get("stato") or q.get("tipo") or "")

    for legame in legami_luoghi:
        if legame["quest_id"] in quest_ids and legame["location_id"] in location_ids:
            add_link(f"quest:{legame['quest_id']}", f"luogo:{legame['location_id']}", "scenario", "luogo")
    for legame in legami_npc:
        if legame["quest_id"] in quest_ids and legame["npc_id"] in npc_ids:
            add_link(f"quest:{legame['quest_id']}", f"npc:{legame['npc_id']}", "coinvolge",
                     legame.get("ruolo_nella_quest") or "coinvolge")

    return jsonify({"nodes": nodes, "links": links})

# --- COPIONI ---

@app.route("/copioni")
def copioni_indice():
    sessioni = copioni.elenca_sessioni()
    completate_map = db.get_sessioni_completate_map()

    if vista_ristretta():
        sessioni = [
            s for s in sessioni
            if s["numero"] == SESSIONE_TEMPLATE_NUMERO
               or completate_map.get(s["numero"], False)
        ]

    for s in sessioni:
        s["completata"] = completate_map.get(s["numero"], False)
        s["is_template"] = (s["numero"] == SESSIONE_TEMPLATE_NUMERO)

    # Numero proposto per il prossimo copione: quello dopo l'ultimo esistente.
    prossima_sessione = max([s["numero"] for s in sessioni], default=0) + 1
    return render_template("copioni_indice.html", active="copioni", sessioni=sessioni,
                           prossima_sessione=prossima_sessione)


@app.route("/copioni/<int:numero_sessione>")
def copioni_dettaglio(numero_sessione):
    is_template = (numero_sessione == SESSIONE_TEMPLATE_NUMERO)
    completata = db.get_sessione_completata(numero_sessione)

    if vista_ristretta() and not is_template and not completata:
        flash("Questa sessione non è ancora disponibile.")
        return redirect(url_for("copioni_indice"))

    sessioni = copioni.elenca_sessioni()
    titolo, html, heading_list = copioni.renderizza_sessione(numero_sessione, sessioni,
                                                             per_master=not vista_ristretta())
    if html is None:
        flash(f"Nessun copione trovato per la sessione {numero_sessione}.")
        return redirect(url_for("copioni_indice"))

    return render_template(
        "copioni_dettaglio.html",
        active="copioni",
        numero_sessione=numero_sessione,
        titolo=titolo,
        contenuto_html=html,
        heading_list=heading_list,
        sessioni=sessioni,
        completata=completata,
        is_template=is_template,
    )


@app.route("/copioni/nuovo", methods=["POST"])
@solo_master
def nuovo_copione():
    numero_sessione = _int_or_none(request.form.get("numero_sessione"))
    if numero_sessione is None or numero_sessione < 0:
        flash("Indica il numero della sessione.")
        return redirect(url_for("copioni_indice"))
    esistente = copioni.get_testo_sessione(numero_sessione)
    if not esistente:
        titolo = f"Sessione {numero_sessione}: Nuovo Capitolo"
        testo_base = f"# {titolo}\n\n(Master) Inizia a scrivere qui il nuovo copione..."
        copioni.salva_testo_sessione(numero_sessione, testo_base)
    return redirect(url_for("copioni_modifica", numero_sessione=numero_sessione))


@app.route("/copioni/<int:numero_sessione>/modifica", methods=["GET", "POST"])
@solo_master
def copioni_modifica(numero_sessione):
    if request.method == "POST":
        if request.is_json:
            dati = request.get_json(force=True)
            testo = dati.get("contenuto", "")
            if dati.get("impronta"):
                attuale = copioni.get_testo_sessione(numero_sessione)
                impronta = copioni.impronta(attuale)
                if testo == attuale:
                    return {"ok": True, "impronta": impronta}
                if impronta != dati["impronta"]:
                    # Il 409 da solo non basta: lo usa già sessione_locale.py
                    # per dire che dal PC il copione non si modifica
                    return jsonify({"ok": False, "conflitto": True, "impronta": impronta, "contenuto": attuale,
                                    "errore": "Il copione è stato cambiato altrove."}), 409
            copioni.salva_testo_sessione(numero_sessione, testo)
            if db.get_storage_mode() != "db":
                # Su disco cambia: i ritorni a capo, i copioni divisi in più file
                testo = copioni.get_testo_sessione(numero_sessione)
            return {"ok": True, "impronta": copioni.impronta(testo)}
        testo = request.form.get("contenuto", "")
        copioni.salva_testo_sessione(numero_sessione, testo)
        flash("Copione salvato.")
        return redirect(url_for("copioni_dettaglio", numero_sessione=numero_sessione))

    testo = copioni.get_testo_sessione(numero_sessione)
    if not testo.strip():
        flash("File copione non trovato o sessione non esistente.")
        return redirect(url_for("copioni_indice"))

    titolo = copioni.estrai_titolo(testo) or f"Sessione {numero_sessione}"
    tracce = db.get_all_tracce_audio()
    nome_file_label = f"sessione_{numero_sessione}.md ({'DB' if db.get_storage_mode() == 'db' else 'Disk'})"
    
    indagini_db = db.get_all_indagini()
    indagini_con_nodi = []
    for ind in indagini_db:
        nodi = db.get_nodi_indagine(ind["id"])
        # estrai le scene (es. nodo 12 -> scena 1)
        scene = sorted(list(set(n["numero_nodo"] // 10 for n in nodi)))
        # Aggiungiamo sempre la scena 0 ("intro") all'inizio
        if 0 not in scene:
            scene.insert(0, 0)
        indagini_con_nodi.append({
            "indagine": ind,
            "nodi": nodi,
            "scene": scene
        })

    risposta = make_response(render_template(
        "copioni_modifica.html",
        active="copioni",
        numero_sessione=numero_sessione,
        nome_file=nome_file_label,
        titolo=titolo,
        contenuto=testo,
        impronta=copioni.impronta(testo),
        tracce=tracce,
        indagini_con_nodi=indagini_con_nodi
    ))
    # Senza, col tasto Indietro il browser ripropone il testo di prima del salvataggio
    risposta.headers["Cache-Control"] = "no-store"
    return risposta


@app.route("/copioni/<int:numero_sessione>/toggle-completata", methods=["POST"])
@solo_master
def copioni_toggle_completata(numero_sessione):
    nuovo_stato = not db.get_sessione_completata(numero_sessione)
    db.set_sessione_completata(numero_sessione, nuovo_stato)
    return redirect(url_for("copioni_dettaglio", numero_sessione=numero_sessione))


# --- NPC ---

def _nome_da_form():
    """Nome della scheda, senza spazi ai bordi; se manca, 400 invece di un 500."""
    nome = (request.form.get("nome") or "").strip()
    if not nome:
        abort(400, description="Il nome è obbligatorio.")
    return nome


def _contaminazione(valore):
    """Livello di Auris Cancer, sempre dentro la scala 0-5."""
    return max(0, min(5, _int_o(valore, 0)))


def _messaggio_salvataggio(tipo, nome, esisteva, salvato="salvato"):
    if esisteva:
        return (f"{tipo} '{nome}' esisteva già: la scheda è stata aggiornata "
                f"con i dati inseriti, senza creare un doppione.")
    return f"{tipo} '{nome}' {salvato}."


@app.route("/npc")
def lista_npc():
    npc_list = db.get_all_npc_full()
    if vista_ristretta():
        npc_list = _solo_visibili(npc_list)
        for n in npc_list:
            if not n.get("location_visibile"):
                n["location_nome"] = None
    return render_template("npc_lista.html", active="npc", npc_list=npc_list)


@app.route("/npc/<int:npc_id>")
def dettaglio_npc(npc_id):
    npc = db.get_npc_full(npc_id)
    if not npc:
        flash("Personaggio non trovato.")
        return redirect(url_for("lista_npc"))
    if vista_ristretta() and not npc.get("visibile_giocatrice"):
        flash("Questo personaggio non è ancora disponibile.")
        return redirect(url_for("lista_npc"))
    if vista_ristretta():
        # Niente nomi di incarichi o luoghi che la giocatrice non conosce ancora.
        npc["quest_collegate"] = _solo_visibili(npc["quest_collegate"])
        if not npc.get("location_visibile"):
            npc["location_nome"] = None
    return render_template("npc_dettaglio.html", active="npc", npc=npc)


@app.route("/npc/nuovo", methods=["GET", "POST"])
@solo_master
def nuovo_npc():
    if request.method == "POST":
        kwargs = _kwargs_da_form(request.form, [
            "ruolo", "stato", "relazione_pg", "descrizione_breve", "note_caratteriali", "note"
        ])
        if request.form.get("fazione_id"):
            kwargs["fazione_id"] = _int_or_none(request.form["fazione_id"])
        if request.form.get("location_attuale_id"):
            kwargs["location_attuale_id"] = _int_or_none(request.form["location_attuale_id"])
        if request.form.get("livello_contaminazione"):
            kwargs["livello_contaminazione"] = _contaminazione(request.form["livello_contaminazione"])
        if request.form.get("ultima_apparizione_sessione"):
            kwargs["ultima_apparizione_sessione"] = _int_or_none(request.form["ultima_apparizione_sessione"])
        nome = _nome_da_form()
        esisteva = db.esiste_nome("npc", nome)
        npc_id = db.upsert_npc(nome, **kwargs)
        flash(_messaggio_salvataggio("Personaggio", nome, esisteva))
        return redirect(url_for("dettaglio_npc", npc_id=npc_id))

    fazioni = db.get_all_fazioni_full()
    locations = db.get_all_locations()
    return render_template("npc_form.html", active="npc", npc=None, fazioni=fazioni, locations=locations)


@app.route("/npc/<int:npc_id>/edita", methods=["GET", "POST"])
@solo_master
def edita_npc(npc_id):
    npc = db.get_npc_full(npc_id)
    if not npc:
        flash("Personaggio non trovato.")
        return redirect(url_for("lista_npc"))

    if request.method == "POST":
        kwargs = _kwargs_da_form(request.form, [
            "ruolo", "stato", "relazione_pg", "descrizione_breve", "note_caratteriali", "note"
        ], svuota=True)
        kwargs["fazione_id"] = _int_or_none(request.form.get("fazione_id"))
        kwargs["location_attuale_id"] = _int_or_none(request.form.get("location_attuale_id"))
        kwargs["livello_contaminazione"] = _contaminazione(request.form.get("livello_contaminazione"))
        kwargs["ultima_apparizione_sessione"] = _int_or_none(request.form.get("ultima_apparizione_sessione"))
        nome = _nome_da_form()
        try:
            db.update_npc(npc_id, nome, **kwargs)
        except db.NomeDuplicato:
            flash(f"Esiste già un altro personaggio di nome '{nome}': scegli un nome diverso.")
            return redirect(url_for("edita_npc", npc_id=npc_id))
        flash(f"Personaggio '{nome}' aggiornato.")
        return redirect(url_for("dettaglio_npc", npc_id=npc_id))

    fazioni = db.get_all_fazioni_full()
    locations = db.get_all_locations()
    return render_template("npc_form.html", active="npc", npc=npc, fazioni=fazioni, locations=locations)


@app.route("/npc/<int:npc_id>/elimina", methods=["POST"])
@solo_master
def elimina_npc(npc_id):
    db.delete_record("npc", npc_id)
    flash("Personaggio eliminato dal registro.")
    return redirect(url_for("lista_npc"))


@app.route("/npc/<int:npc_id>/toggle-visibile", methods=["POST"])
@solo_master
def npc_toggle_visibile(npc_id):
    visibile = not db.get_npc_visibile(npc_id)
    db.set_npc_visibile(npc_id, visibile)
    return _risposta_toggle_visibile(visibile, "lista_npc")


# --- FAZIONI ---

@app.route("/fazioni")
def lista_fazioni():
    fazioni_list = db.get_all_fazioni_full()
    return render_template("fazioni_lista.html", active="fazioni", fazioni_list=fazioni_list)


@app.route("/fazioni/<int:fazione_id>")
def dettaglio_fazione(fazione_id):
    fazione = db.get_fazione_full(fazione_id)
    if not fazione:
        flash("Fazione non trovata.")
        return redirect(url_for("lista_fazioni"))
    if vista_ristretta():
        fazione["membri"] = _solo_visibili(fazione["membri"])
        fazione["territori"] = _solo_visibili(fazione["territori"])
    return render_template("fazioni_dettaglio.html", active="fazioni", fazione=fazione)


@app.route("/fazioni/nuova", methods=["GET", "POST"])
@solo_master
def nuova_fazione():
    if request.method == "POST":
        kwargs = _kwargs_da_form(request.form, ["nome_popolare", "ideologia", "territorio", "stato_attuale", "note"])
        kwargs["relazione_pg"] = request.form.get("relazione_pg", "neutrale")
        kwargs["attiva"] = _int_o(request.form.get("attiva"), 1)
        nome = _nome_da_form()
        esisteva = db.esiste_nome("fazioni", nome)
        db.upsert_fazione(nome, **kwargs)
        flash(_messaggio_salvataggio("Fazione", nome, esisteva, salvato="salvata"))
        return redirect(url_for("lista_fazioni"))
    return render_template("fazioni_form.html", active="fazioni", fazione=None)


@app.route("/fazioni/<int:fazione_id>/edita", methods=["GET", "POST"])
@solo_master
def edita_fazione(fazione_id):
    fazione = db.get_fazione_full(fazione_id)
    if not fazione:
        flash("Fazione non trovata.")
        return redirect(url_for("lista_fazioni"))

    if request.method == "POST":
        kwargs = _kwargs_da_form(request.form, ["nome_popolare", "ideologia", "territorio", "stato_attuale", "note"], svuota=True)
        kwargs["relazione_pg"] = request.form.get("relazione_pg", "neutrale")
        kwargs["attiva"] = _int_o(request.form.get("attiva"), 1)
        nome = _nome_da_form()
        try:
            db.update_fazione(fazione_id, nome, **kwargs)
        except db.NomeDuplicato:
            flash(f"Esiste già un'altra fazione di nome '{nome}': scegli un nome diverso.")
            return redirect(url_for("edita_fazione", fazione_id=fazione_id))
        flash(f"Fazione '{nome}' aggiornata.")
        return redirect(url_for("dettaglio_fazione", fazione_id=fazione_id))

    return render_template("fazioni_form.html", active="fazioni", fazione=fazione)


@app.route("/fazioni/<int:fazione_id>/elimina", methods=["POST"])
@solo_master
def elimina_fazione(fazione_id):
    db.delete_record("fazioni", fazione_id)
    flash("Fazione eliminata dal registro.")
    return redirect(url_for("lista_fazioni"))


# --- LOCATIONS ---

@app.route("/locations")
def lista_locations():
    locations_list = db.get_all_locations_full()
    if vista_ristretta():
        locations_list = [l for l in locations_list if l.get("visibile_giocatrice")]
    return render_template("locations_lista.html", active="locations", locations_list=locations_list)


@app.route("/locations/<int:location_id>")
def dettaglio_location(location_id):
    location = db.get_location_full(location_id)
    if not location:
        flash("Luogo non trovato.")
        return redirect(url_for("lista_locations"))
    if vista_ristretta() and not location.get("visibile_giocatrice"):
        flash("Questo luogo non è ancora disponibile.")
        return redirect(url_for("lista_locations"))
    if vista_ristretta():
        location["npc_presenti"] = _solo_visibili(location["npc_presenti"])
        location["quest_collegate"] = _solo_visibili(location["quest_collegate"])
    return render_template("locations_dettaglio.html", active="locations", location=location)


@app.route("/locations/nuova", methods=["GET", "POST"])
@solo_master
def nuova_location():
    if request.method == "POST":
        kwargs = _kwargs_da_form(request.form, ["tipo", "descrizione_breve", "stato_attuale", "note"])
        if request.form.get("fazione_controllante_id"):
            kwargs["fazione_controllante_id"] = _int_or_none(request.form["fazione_controllante_id"])
        nome = _nome_da_form()
        esisteva = db.esiste_nome("locations", nome)
        db.upsert_location(nome, **kwargs)
        flash(_messaggio_salvataggio("Luogo", nome, esisteva))
        return redirect(url_for("lista_locations"))

    fazioni = db.get_all_fazioni_full()
    return render_template("locations_form.html", active="locations", location=None, fazioni=fazioni)


@app.route("/locations/<int:location_id>/edita", methods=["GET", "POST"])
@solo_master
def edita_location(location_id):
    location = db.get_location_full(location_id)
    if not location:
        flash("Luogo non trovato.")
        return redirect(url_for("lista_locations"))

    if request.method == "POST":
        kwargs = _kwargs_da_form(request.form, ["tipo", "descrizione_breve", "stato_attuale", "note"], svuota=True)
        kwargs["fazione_controllante_id"] = _int_or_none(request.form.get("fazione_controllante_id"))
        nome = _nome_da_form()
        try:
            db.update_location(location_id, nome, **kwargs)
        except db.NomeDuplicato:
            flash(f"Esiste già un altro luogo di nome '{nome}': scegli un nome diverso.")
            return redirect(url_for("edita_location", location_id=location_id))
        errore_sfondo = _salva_sfondo_location_da_form(location_id)
        if errore_sfondo:
            flash(f"Luogo '{nome}' aggiornato, ma lo sfondo non è stato salvato: {errore_sfondo}")
            return redirect(url_for("edita_location", location_id=location_id))
        flash(f"Luogo '{nome}' aggiornato.")
        return redirect(url_for("dettaglio_location", location_id=location_id))

    fazioni = db.get_all_fazioni_full()
    sfondo = db.get_sfondo_location_info(location_id)
    sfondo_anteprima = None
    if sfondo and sfondo["has_file"]:
        versione = int(sfondo["aggiornato"].timestamp()) if hasattr(sfondo["aggiornato"], "timestamp") else sfondo["aggiornato"]
        sfondo_anteprima = url_for("indagini.sfondo_location", location_id=location_id, v=versione)
    elif sfondo:
        sfondo_anteprima = sfondo["url"]
    return render_template("locations_form.html", active="locations", location=location, fazioni=fazioni,
                           sfondo=sfondo, sfondo_anteprima=sfondo_anteprima)


def _salva_sfondo_location_da_form(location_id):
    """Sfondo usato dalle scene d'indagine ambientate nel luogo. Ritorna un
    messaggio d'errore, o None se è andato tutto bene (o non c'era nulla da fare)."""
    if request.form.get("rimuovi_sfondo") == "1":
        db.delete_sfondo_location(location_id)
        return None
    file = request.files.get("sfondo_file")
    if file and file.filename:
        ext = os.path.splitext(file.filename)[1].lower()
        mime = _MIME_PER_EXT_IMMAGINE.get(ext)
        if not mime:
            return "formato non supportato (usa JPG, PNG, GIF o WEBP)."
        data = file.read()
        if len(data) > _MAX_SFONDO_BYTES:
            return "immagine troppo grande (max 8 MB)."
        data, mime = ottimizza_sfondo(data, mime)
        ext = ".webp" if mime == "image/webp" else ext
        if db.get_storage_mode() == "disk":
            cartella = os.path.join(app.root_path, "static", "sfondi_luoghi")
            os.makedirs(cartella, exist_ok=True)
            nome_file = secure_filename(f"luogo_{location_id}{ext}")
            with open(os.path.join(cartella, nome_file), "wb") as f:
                f.write(data)
            db.save_sfondo_location(location_id, url=f"/static/sfondi_luoghi/{nome_file}")
        else:
            db.save_sfondo_location(location_id, data=data, mime=mime)
        return None
    url = request.form.get("sfondo_url", "").strip()
    attuale = db.get_sfondo_location_info(location_id)
    if url and url != (attuale or {}).get("url"):
        db.save_sfondo_location(location_id, url=url)
    return None


@app.route("/locations/<int:location_id>/elimina", methods=["POST"])
@solo_master
def elimina_location(location_id):
    db.delete_record("locations", location_id)
    flash("Luogo eliminato dal registro.")
    return redirect(url_for("lista_locations"))


@app.route("/locations/<int:location_id>/toggle-visibile", methods=["POST"])
@solo_master
def location_toggle_visibile(location_id):
    visibile = not db.get_location_visibile(location_id)
    db.set_location_visibile(location_id, visibile)
    return _risposta_toggle_visibile(visibile, "lista_locations")


# --- QUEST ---

@app.route("/quest")
def lista_quest():
    quest_list = db.get_all_quest_full(solo_luoghi_visibili=vista_ristretta())
    if vista_ristretta():
        quest_list = _solo_visibili(quest_list)
    return render_template("quest_lista.html", active="quest", quest_list=quest_list)


@app.route("/quest/<int:quest_id>")
def dettaglio_quest(quest_id):
    quest = db.get_quest_full(quest_id)
    if not quest:
        flash("Incarico non trovato.")
        return redirect(url_for("lista_quest"))
    if vista_ristretta() and not quest.get("visibile_giocatrice"):
        flash("Questo incarico non è ancora disponibile.")
        return redirect(url_for("lista_quest"))
    if vista_ristretta():
        quest["npc_coinvolti"] = _solo_visibili(quest["npc_coinvolti"])
        quest["locations_collegate"] = _solo_visibili(quest["locations_collegate"])
    return render_template("quest_dettaglio.html", active="quest", quest=quest)


@app.route("/quest/nuova", methods=["GET", "POST"])
@solo_master
def nuova_quest():
    if request.method == "POST":
        kwargs = _kwargs_da_form(request.form, ["riassunto", "obiettivo_attuale", "note"])
        kwargs["tipo"] = request.form.get("tipo", "side")
        kwargs["stato"] = request.form.get("stato", "attiva")
        location_ids = request.form.getlist("location_ids")
        if not location_ids and request.form.get("location_id"):
            location_ids = [request.form["location_id"]]
        location_ids = [i for i in map(_int_or_none, location_ids) if i is not None]
        if location_ids:
            kwargs["location_id"] = location_ids[0]
        if request.form.get("sessione_inizio"):
            kwargs["sessione_inizio"] = _int_or_none(request.form["sessione_inizio"])
        if request.form.get("sessione_fine"):
            kwargs["sessione_fine"] = _int_or_none(request.form["sessione_fine"])
        nome = _nome_da_form()
        esisteva = db.esiste_nome("quest", nome)
        quest_id = db.upsert_quest(nome, **kwargs)
        db.set_locations_per_quest(quest_id, location_ids)
        flash(_messaggio_salvataggio("Incarico", nome, esisteva))
        return redirect(url_for("dettaglio_quest", quest_id=quest_id))

    locations = db.get_all_locations()
    return render_template("quest_form.html", active="quest", quest=None, locations=locations)


@app.route("/quest/<int:quest_id>/edita", methods=["GET", "POST"])
@solo_master
def edita_quest(quest_id):
    quest = db.get_quest_full(quest_id)
    if not quest:
        flash("Incarico non trovato.")
        return redirect(url_for("lista_quest"))

    if request.method == "POST":
        kwargs = _kwargs_da_form(request.form, ["riassunto", "obiettivo_attuale", "note"], svuota=True)
        kwargs["tipo"] = request.form.get("tipo", "side")
        kwargs["stato"] = request.form.get("stato", "attiva")
        location_ids = request.form.getlist("location_ids")
        if not location_ids and request.form.get("location_id"):
            location_ids = [request.form["location_id"]]
        location_ids = [i for i in map(_int_or_none, location_ids) if i is not None]
        kwargs["location_id"] = location_ids[0] if location_ids else None
        kwargs["sessione_inizio"] = _int_or_none(request.form.get("sessione_inizio"))
        kwargs["sessione_fine"] = _int_or_none(request.form.get("sessione_fine"))
        nome = _nome_da_form()
        try:
            db.update_quest(quest_id, nome, **kwargs)
        except db.NomeDuplicato:
            flash(f"Esiste già un altro incarico di nome '{nome}': scegli un nome diverso.")
            return redirect(url_for("edita_quest", quest_id=quest_id))
        db.set_locations_per_quest(quest_id, location_ids)
        flash(f"Incarico '{nome}' aggiornato.")
        return redirect(url_for("dettaglio_quest", quest_id=quest_id))

    locations = db.get_all_locations()
    return render_template("quest_form.html", active="quest", quest=quest, locations=locations)


@app.route("/quest/<int:quest_id>/elimina", methods=["POST"])
@solo_master
def elimina_quest(quest_id):
    db.delete_record("quest", quest_id)
    flash("Incarico eliminato dal registro.")
    return redirect(url_for("lista_quest"))


@app.route("/quest/<int:quest_id>/toggle-visibile", methods=["POST"])
@solo_master
def quest_toggle_visibile(quest_id):
    visibile = not db.get_quest_visibile(quest_id)
    db.set_quest_visibile(quest_id, visibile)
    return _risposta_toggle_visibile(visibile, "lista_quest")


@app.route("/quest/<int:quest_id>/collega-npc", methods=["GET", "POST"])
@solo_master
def collega_npc_quest(quest_id):
    quest = db.get_quest_full(quest_id)
    if not quest:
        flash("Incarico non trovato.")
        return redirect(url_for("lista_quest"))

    if request.method == "POST":
        npc_id = _int_or_none(request.form.get("npc_id"))
        if npc_id is None:
            flash("Scegli un personaggio da collegare.")
            return redirect(url_for("collega_npc_quest", quest_id=quest_id))
        ruolo = db.testo_o_null(request.form.get("ruolo_nella_quest"))
        db.link_npc_quest(quest_id, npc_id, ruolo_nella_quest=ruolo)
        flash("Personaggio collegato all'incarico.")
        return redirect(url_for("dettaglio_quest", quest_id=quest_id))

    npc_list = db.get_all_npc_full()
    return render_template("quest_collega_npc.html", active="quest", quest=quest, npc_list=npc_list)


# --- EVENTI ---

def _evento_da_form():
    """(sessione, riassunto) di un evento; (None, None) con un avviso se manca qualcosa."""
    sessione = _int_or_none(request.form.get("sessione"))
    riassunto = (request.form.get("riassunto") or "").strip()
    if sessione is None or not riassunto:
        flash("Servono il numero della sessione e un riassunto.")
        return None, None
    return sessione, riassunto


@app.route("/eventi")
def lista_eventi():
    eventi_list = db.get_all_eventi()
    return render_template("eventi_lista.html", active="eventi", eventi_list=eventi_list)


@app.route("/eventi/nuovo", methods=["GET", "POST"])
@solo_master
def nuovo_evento():
    if request.method == "POST":
        location_id = _int_or_none(request.form.get("location_id"))
        sessione, riassunto = _evento_da_form()
        if sessione is None:
            return redirect(url_for("nuovo_evento"))
        db.add_evento(
            sessione=sessione,
            riassunto=riassunto,
            conseguenze_attive=db.testo_o_null(request.form.get("conseguenze_attive")),
            location_id=location_id,
        )
        flash("Evento registrato nella cronaca.")
        return redirect(url_for("lista_eventi"))

    locations = db.get_all_locations()
    return render_template("eventi_form.html", active="eventi", locations=locations)


@app.route("/eventi/<int:evento_id>/edita", methods=["GET", "POST"])
@solo_master
def edita_evento(evento_id):
    evento = db.get_evento(evento_id)
    if not evento:
        flash("Evento non trovato.")
        return redirect(url_for("lista_eventi"))

    if request.method == "POST":
        sessione, riassunto = _evento_da_form()
        if sessione is None:
            return redirect(url_for("edita_evento", evento_id=evento_id))
        db.update_evento(
            evento_id,
            sessione=sessione,
            riassunto=riassunto,
            conseguenze_attive=db.testo_o_null(request.form.get("conseguenze_attive")),
            location_id=_int_or_none(request.form.get("location_id")),
        )
        flash("Evento aggiornato.")
        return redirect(url_for("lista_eventi", _anchor=f"evento-{evento_id}"))

    locations = db.get_all_locations()
    return render_template("eventi_form.html", active="eventi", locations=locations, evento=evento)


@app.route("/eventi/<int:evento_id>/elimina", methods=["POST"])
@solo_master
def elimina_evento(evento_id):
    db.delete_record("eventi", evento_id)
    flash("Evento eliminato dalla cronaca.")
    return redirect(url_for("lista_eventi"))


# --- NOTE DEL MASTER ---

def _solo_master_o_404(view):
    """Come solo_master, ma per chi non è master la pagina non esiste (404):
    il redirect allo sblocco ne rivelerebbe l'esistenza alla giocatrice."""
    @wraps(view)
    def wrapped(*args, **kwargs):
        if vista_ristretta():
            abort(404)
        return view(*args, **kwargs)
    return wrapped


@app.route("/master/note", methods=["GET", "POST"])
@_solo_master_o_404
def note_master():
    if request.method == "POST":
        sessione = _int_or_none(request.form.get("sessione"))
        if sessione is None:
            flash("Indica il numero della sessione.")
            return redirect(url_for("note_master"))
        db.upsert_note_master(
            sessione,
            ramo_giocato=db.testo_o_null(request.form.get("ramo_giocato")),
            note=db.testo_o_null(request.form.get("note")),
        )
        flash(f"Note della sessione {sessione} salvate.")
        return redirect(url_for("note_master", _anchor=f"sessione-{sessione}"))

    sessioni = db.get_note_master_per_sessione()
    for s in sessioni:
        # Il server (Render) è in UTC: l'orario di aggiornamento si mostra in ora italiana
        if s["nota"] and isinstance(s["nota"]["aggiornato"], datetime.datetime):
            try:
                s["nota"]["aggiornato"] = s["nota"]["aggiornato"].astimezone(ZoneInfo("Europe/Rome"))
            except (ZoneInfoNotFoundError, ValueError):
                pass
    return render_template("master_note.html", active="note_master", sessioni=sessioni)


# --- FATTI ACCERTATI ---

@app.route("/fatti")
def lista_fatti():
    fatti_list = db.get_all_fatti()
    return render_template("fatti_lista.html", active="fatti", fatti_list=fatti_list)


@app.route("/fatti/nuovo", methods=["GET", "POST"])
@solo_master
def nuovo_fatto():
    if request.method == "POST":
        sessione = _int_or_none(request.form.get("sessione"))
        descrizione = (request.form.get("descrizione") or "").strip()
        if not descrizione:
            flash("Scrivi la verità da registrare.")
            return redirect(url_for("nuovo_fatto"))
        db.add_fatto_accertato(
            descrizione=descrizione,
            sessione=sessione,
            rilevanza=request.form.get("rilevanza", "media"),
        )
        flash("Verità accertata registrata.")
        return redirect(url_for("lista_fatti"))
    return render_template("fatti_form.html", active="fatti")


@app.route("/fatti/<int:fatto_id>/elimina", methods=["POST"])
@solo_master
def elimina_fatto(fatto_id):
    db.delete_record("fatti_accertati", fatto_id)
    flash("Verità eliminata dal registro.")
    return redirect(url_for("lista_fatti"))


# --- INDAGINI: vedi blueprints/indagini.py ---

@app.route("/impostazioni/sipario_globale_toggle", methods=["POST"])
@solo_master
def sipario_globale_toggle():
    nuovo_stato = db.toggle_sipario_globale()
    return jsonify({"success": True, "sipario_aperto": nuovo_stato})

@app.route("/impostazioni/sfondo_default", methods=["GET", "POST"])
def sfondo_default():
    if request.method == "POST":
        if not utente_e_master():
            return "Accesso negato", 403
        file = request.files.get("file")
        if file and file.filename:
            # Il MIME è derivato dall'estensione (whitelist), MAI dal client:
            # evita che un file HTML dichiarato text/html venga poi servito
            # come tale (XSS persistente same-origin).
            ext = os.path.splitext(file.filename)[1].lower()
            mime = _MIME_PER_EXT_IMMAGINE.get(ext)
            if not mime:
                flash("Formato non supportato. Usa JPG, PNG, GIF o WEBP.")
                return redirect(url_for('indagini.lista_indagini'))
            data = file.read()
            if len(data) > _MAX_SFONDO_BYTES:
                flash("Immagine troppo grande (max 8 MB).")
                return redirect(url_for('indagini.lista_indagini'))
            data, mime = ottimizza_sfondo(data, mime)
            db.set_impostazione_bytea("sfondo_default", data, mime)
            flash("Sfondo di default aggiornato con successo.")
        return redirect(url_for('indagini.lista_indagini'))

    else:
        # GET return the image
        img = db.get_impostazione("sfondo_default")
        if img and img.get("valore_bytea"):
            response = make_response(bytes(img["valore_bytea"]))
            # Non fidarsi del mime salvato (righe legacy potrebbero contenere un
            # tipo arbitrario): si serve solo se è un tipo immagine noto.
            mime = img.get("valore_mime")
            if mime not in _MIME_IMMAGINE_CONSENTITI:
                mime = "application/octet-stream"
            response.headers.set("Content-Type", mime)
            response.headers.set("X-Content-Type-Options", "nosniff")
            # Cache headers
            response.headers.set("Cache-Control", "public, max-age=86400, must-revalidate")
            response.add_etag()
            return response.make_conditional(request)
        else:
            return redirect(url_for('static', filename='sfondo_default.jpg'))



# --- RICERCA GLOBALE ---

def _snippet(testo_campo, ricerca, contesto=70):
    """Estratto del campo attorno alla prima occorrenza della ricerca, o None."""
    if not testo_campo:
        return None
    pos = testo_campo.lower().find(ricerca.lower())
    if pos < 0:
        return None
    inizio = max(0, pos - contesto)
    fine = min(len(testo_campo), pos + len(ricerca) + contesto)
    frammento = " ".join(testo_campo[inizio:fine].split())
    prefisso = "…" if inizio > 0 else ""
    suffisso = "…" if fine < len(testo_campo) else ""
    return f"{prefisso}{frammento}{suffisso}"


@app.route("/cerca")
def cerca():
    testo = request.args.get("q", "").strip()
    player = vista_ristretta()

    categorie = {
        "npc": ("Personaggi", lambda r: (r["nome"], url_for("dettaglio_npc", npc_id=r["id"]))),
        "fazioni": ("Fazioni", lambda r: (r["nome"], url_for("dettaglio_fazione", fazione_id=r["id"]))),
        "locations": ("Luoghi", lambda r: (r["nome"], url_for("dettaglio_location", location_id=r["id"]))),
        "quest": ("Incarichi", lambda r: (r["nome"], url_for("dettaglio_quest", quest_id=r["id"]))),
        "eventi": ("Cronaca", lambda r: (f"Evento — Sessione {r['sessione']}", url_for("lista_eventi"))),
        "fatti_accertati": ("Verità accertate", lambda r: (r["descrizione"][:80], url_for("lista_fatti"))),
        "indagini": ("Indagini", lambda r: (r["titolo"], url_for("indagini.lista_indagini"))),
        "tracce_audio": ("Audio", lambda r: (r["nome"], url_for("audio_lista"))),
    }

    gruppi = []
    if len(testo) >= 2:
        risultati = db.ricerca_globale(testo, solo_visibili=player)
        for tabella, (etichetta, presenta) in categorie.items():
            if player and tabella == "tracce_audio":
                continue
            voci = []
            for r in risultati.get(tabella, []):
                titolo_voce, url = presenta(r)
                # come snippet usiamo il primo campo testuale (diverso dal titolo) che contiene la ricerca
                snippet = None
                for valore in r.values():
                    if isinstance(valore, str) and valore != titolo_voce:
                        snippet = _snippet(valore, testo)
                        if snippet:
                            break
                voci.append({"titolo": titolo_voce, "url": url, "snippet": snippet})
            if voci:
                gruppi.append({"etichetta": etichetta, "voci": voci})

        completate_map = db.get_sessioni_completate_map()
        voci_copioni = []
        for s in copioni.elenca_sessioni():
            if player and not (s["numero"] == SESSIONE_TEMPLATE_NUMERO or completate_map.get(s["numero"])):
                continue
            testo_copione = copioni.get_testo_sessione(s["numero"])
            # Gli spunti anticipano di cosa si parlerà: mai negli estratti pubblici
            snippet = _snippet(copioni.togli_spunti(testo_copione) if player else testo_copione, testo)
            if snippet:
                voci_copioni.append({
                    "titolo": s.get("titolo") or f"Sessione {s['numero']}",
                    "url": url_for("copioni_dettaglio", numero_sessione=s["numero"]),
                    "snippet": snippet,
                })
        if voci_copioni:
            gruppi.append({"etichetta": "Copioni", "voci": voci_copioni})

    return render_template("cerca.html", active="cerca", q=testo, gruppi=gruppi)


# --- BACKUP ---

@app.route("/esporta-backup")
@solo_master
def esporta_backup():
    dump = db.export_tutto()
    if db.get_storage_mode() == "disk":
        # su disco i copioni sono file .md fuori dal database: li includiamo a parte
        dump["_copioni_markdown"] = {
            s["numero"]: copioni.get_testo_sessione(s["numero"])
            for s in copioni.elenca_sessioni()
        }
    payload = json.dumps(dump, ensure_ascii=False, indent=1, default=str)
    nome_file = f"backup_campagna_{datetime.date.today().isoformat()}.json"
    response = make_response(payload)
    response.headers.set("Content-Type", "application/json; charset=utf-8")
    response.headers.set("Content-Disposition", f"attachment; filename={nome_file}")
    return response


# --- STATO DEL PG ---

@app.route("/soggetto", methods=["GET", "POST"])
def pg_stato_page():
    if request.method == "POST":
        if not utente_e_master():
            flash("Sblocca la modalità master per eseguire questa azione.")
            return redirect(url_for("pg_stato_page"))
        kwargs = _kwargs_da_form(request.form, [
            "nome", "condizione_fisica", "ferite_attive", "equipaggiamento", "risorse", "abilita_acquisite", "note"
        ], svuota=True)
        kwargs["sessione_corrente"] = _int_o(request.form.get("sessione_corrente"), 0)
        kwargs["location_attuale_id"] = _int_or_none(request.form.get("location_attuale_id"))
        db.set_pg_stato(**kwargs)
        flash("Stato del personaggio aggiornato.")
        return redirect(url_for("pg_stato_page"))

    pg = db.get_pg_stato()
    locations = db.get_all_locations()
    return render_template("pg_stato.html", active="pg", pg=pg, locations=locations)


# --- MODALITÀ GIOCATRICE ---

@app.route("/toggle-modalita-giocatrice", methods=["POST"])
def toggle_modalita_giocatrice():
    if session.get("modalita_giocatrice"):
        # per disattivare serve sia il flag di sessione che quello di sessionStorage
        if session.get("sbloccato") and request.form.get("sbloccato_tab") == "1":
            session.pop("modalita_giocatrice", None)
        else:
            ritorna = urlparse(request.referrer or "/").path or "/"
            return redirect(url_for("sblocca_modalita", next=ritorna))
    else:
        session["modalita_giocatrice"] = True
        session.pop("sbloccato", None)
    provenienza = urlparse(request.referrer or "")
    ritorno = provenienza.path + (f"?{provenienza.query}" if provenienza.query else "")
    return redirect(_url_interno(ritorno))


# Anti-forza-bruta sulla password master: massimo N tentativi falliti per IP
# in una finestra temporale, poi lockout fino allo scadere della finestra.
# In memoria di processo: azzerato al riavvio, sufficiente per un tool locale.
_MAX_TENTATIVI_SBLOCCO = 5
_FINESTRA_SBLOCCO_SEC = 15 * 60
_tentativi_sblocco = {}  # ip -> [timestamp dei fallimenti recenti]


def _sblocco_in_lockout(ip):
    adesso = time.time()
    recenti = [t for t in _tentativi_sblocco.get(ip, []) if adesso - t < _FINESTRA_SBLOCCO_SEC]
    if recenti:
        _tentativi_sblocco[ip] = recenti
    else:
        _tentativi_sblocco.pop(ip, None)
    return len(recenti) >= _MAX_TENTATIVI_SBLOCCO


@app.route("/sblocca-modalita", methods=["GET", "POST"])
def sblocca_modalita():
    next_url = _url_interno(request.args.get("next"))

    if request.method == "POST":
        next_url = _url_interno(request.form.get("next"))
        ip = request.remote_addr or "?"
        if _sblocco_in_lockout(ip):
            flash("Troppi tentativi falliti. Riprova tra qualche minuto.")
            return render_template("sblocca_modalita.html", next_url=next_url), 429
        password = request.form.get("password", "")
        hash_salvato = db.get_password_master()
        if not hash_salvato:
            flash("Nessuna password impostata. Usa imposta_password.py per configurarla.")
            return render_template("sblocca_modalita.html", next_url=next_url)
        if check_password_hash(hash_salvato, password):
            _tentativi_sblocco.pop(ip, None)
            session.pop("modalita_giocatrice", None)
            session["sbloccato"] = True
            return render_template("sblocca_redirect.html", next_url=next_url)
        _tentativi_sblocco.setdefault(ip, []).append(time.time())
        flash("Password non corretta.")
        return render_template("sblocca_modalita.html", next_url=next_url)

    return render_template("sblocca_modalita.html", next_url=next_url)



# --- AUDIO ---

def _salva_tag_da_form(traccia_id, stringa_tag):
    """Parsa la stringa tag (separati da virgola), crea tag mancanti, aggiorna associazioni."""
    nomi = [t.strip() for t in stringa_tag.split(",") if t.strip()]
    ids = [db.get_o_crea_tag(n) for n in nomi]
    ids = [i for i in ids if i is not None]
    db.set_tag_traccia(traccia_id, ids)


def _url_file_audio(traccia, versione_caricato=None):
    """URL del file di una traccia 'file', con ?v= che cambia a ogni nuovo
    caricamento (o cambio di file in static/audio/): la cache del browser resta valida."""
    return url_for("audio_file", traccia_id=traccia["id"],
                   v=versione_caricato or traccia.get("file_path") or "")


def _leggi_audio_caricato():
    """Legge il file del campo 'file_audio' del form.
    Ritorna (data, mime, nome) se c'è un file valido, None se il campo è vuoto;
    solleva ValueError con un messaggio leggibile se il file non va bene."""
    file = request.files.get("file_audio")
    if not file or not file.filename:
        return None
    ext = os.path.splitext(file.filename)[1].lower()
    mime = _MIME_PER_EXT_AUDIO.get(ext)
    if not mime:
        raise ValueError("Formato audio non supportato. Usa MP3, OGG, M4A, WAV o FLAC.")
    data = file.read()
    if not data:
        raise ValueError("Il file audio è vuoto.")
    nome = secure_filename(file.filename) or f"brano{ext}"
    return data, mime, nome


def _sorgente_file_da_form(traccia=None):
    """Decide la sorgente di una traccia di tipo 'file' a partire dal form.
    Ritorna (file_path, caricato) dove caricato è (data, mime) da salvare o None.
    Ordine: file appena caricato > file scelto da static/audio/ > file già
    caricato in precedenza (resta com'è). ValueError se non c'è nessuna sorgente."""
    nuovo = _leggi_audio_caricato()
    if nuovo:
        data, mime, nome = nuovo
        return nome, (data, mime)
    file_path = request.form.get("file_path", "").strip()
    if file_path:
        if file_path not in db.get_file_audio_disponibili():
            raise ValueError("File non valido o non trovato in static/audio/.")
        return file_path, None
    if traccia and db.get_audio_caricato(traccia["id"], con_dati=False):
        return traccia["file_path"], None
    raise ValueError("Carica un file audio oppure scegline uno da static/audio/.")


@app.errorhandler(413)
def _richiesta_troppo_grande(_errore):
    """Upload oltre MAX_CONTENT_LENGTH: messaggio leggibile invece della pagina 413."""
    if _vuole_json():
        return jsonify({"ok": False, "errore": "File troppo grande."}), 413
    if request.path.startswith("/audio/"):
        mb = app.config["MAX_CONTENT_LENGTH"] // (1024 * 1024)
        flash(f"File troppo grande (massimo {mb} MB). Prova un MP3 o un OGG.")
        return redirect(request.path)
    return _pagina_errore_http(_errore)


@app.route("/audio")
@solo_master
def audio_lista():
    tag_filtro = request.args.get("tag")
    tracce = db.get_all_tracce_audio(tag=tag_filtro)
    tag_disponibili = db.get_tutti_tag_audio()
    caricati = db.get_versioni_audio_caricati()
    for t in tracce:
        t["caricato"] = t["id"] in caricati
        t["n_marcatori"] = len(db.get_marcatori(t))
        if t.get("tipo_sorgente") == "file":
            t["url_file"] = _url_file_audio(t, caricati.get(t["id"]))
    return render_template(
        "audio_lista.html",
        active="audio",
        tracce=tracce,
        tag_disponibili=tag_disponibili,
        tag_attivo=tag_filtro,
    )


@app.route("/audio/nuova", methods=["GET", "POST"])
@solo_master
def audio_nuova():
    if request.method == "POST":
        tipo_sorgente = request.form.get("tipo_sorgente", "youtube")
        if tipo_sorgente == "file":
            try:
                file_path, caricato = _sorgente_file_da_form()
            except ValueError as e:
                flash(str(e))
                return redirect(url_for("audio_nuova"))
            traccia_id = db.add_traccia_audio(
                nome=request.form["nome"],
                categoria="",
                tipo_sorgente="file",
                file_path=file_path,
                youtube_id=None,
                timestamp_inizio=0,
                note=db.testo_o_null(request.form.get("note")),
                location_id=request.form.get("location_id") or None,
                quest_id=request.form.get("quest_id") or None,
            )
            if caricato:
                db.salva_audio_caricato(traccia_id, *caricato)
                _salva_tag_da_form(traccia_id, request.form.get("tag", ""))
                flash("Brano caricato. Ora puoi segnare i marcatori.")
                return redirect(url_for("audio_marcatori", traccia_id=traccia_id))
        else:
            traccia_id = db.add_traccia_audio(
                nome=request.form["nome"],
                categoria="",
                tipo_sorgente="youtube",
                youtube_id=request.form["youtube_id"],
                timestamp_inizio=_int_o(request.form.get("timestamp_inizio"), 0),
                note=db.testo_o_null(request.form.get("note")),
                location_id=request.form.get("location_id") or None,
                quest_id=request.form.get("quest_id") or None,
            )
        _salva_tag_da_form(traccia_id, request.form.get("tag", ""))
        return redirect(url_for("audio_lista"))

    tag_disponibili = db.get_tutti_tag_audio()
    locations = db.get_all_locations()
    quest = db.get_all_quest()
    file_audio_disponibili = db.get_file_audio_disponibili()
    return render_template(
        "audio_form.html",
        tag_disponibili=tag_disponibili,
        locations=locations,
        quest=quest,
        traccia=None,
        tag_attuali="",
        file_audio_disponibili=file_audio_disponibili,
        caricato=None,
        max_upload_mb=app.config["MAX_CONTENT_LENGTH"] // (1024 * 1024),
    )


@app.route("/audio/<int:traccia_id>/modifica", methods=["GET", "POST"])
@solo_master
def audio_modifica(traccia_id):
    traccia = db.get_traccia_audio(traccia_id)
    if not traccia:
        flash("Traccia non trovata.")
        return redirect(url_for("audio_lista"))

    if request.method == "POST":
        tipo_sorgente = request.form.get("tipo_sorgente", "youtube")
        campi = dict(
            nome=request.form["nome"],
            tipo_sorgente=tipo_sorgente,
            note=db.testo_o_null(request.form.get("note")),
            location_id=_int_or_none(request.form.get("location_id")),
            quest_id=_int_or_none(request.form.get("quest_id")),
        )
        caricato = None
        scelto_da_static = False
        if tipo_sorgente == "file":
            try:
                file_path, caricato = _sorgente_file_da_form(traccia)
            except ValueError as e:
                flash(str(e))
                return redirect(url_for("audio_modifica", traccia_id=traccia_id))
            scelto_da_static = not caricato and bool(request.form.get("file_path", "").strip())
            campi["file_path"] = file_path
            campi["youtube_id"] = None
            campi["timestamp_inizio"] = 0
        else:
            campi["youtube_id"] = request.form["youtube_id"]
            campi["timestamp_inizio"] = _int_o(request.form.get("timestamp_inizio"), 0)
            campi["file_path"] = None
        db.update_traccia_audio(traccia_id, **campi)
        if caricato:
            db.salva_audio_caricato(traccia_id, *caricato)
        elif scelto_da_static or tipo_sorgente != "file":
            # La traccia non usa più il file caricato: si libera spazio nel DB.
            db.elimina_audio_caricato(traccia_id)
        _salva_tag_da_form(traccia_id, request.form.get("tag", ""))
        brano_cambiato = (tipo_sorgente != traccia.get("tipo_sorgente") or caricato
                          or any((campi[c] or "") != (traccia.get(c) or "") for c in ("youtube_id", "file_path")))
        if brano_cambiato and db.get_marcatori(traccia):
            # Non si cancellano da soli: possono essere stati messi a mano
            flash("Il brano è cambiato ma i marcatori sono ancora quelli di prima: controllali dall'editor.")
            return redirect(url_for("audio_marcatori", traccia_id=traccia_id))
        return redirect(url_for("audio_lista"))

    tag_disponibili = db.get_tutti_tag_audio()
    tag_attuali = ", ".join(db.get_tag_di_traccia(traccia_id))
    locations = db.get_all_locations()
    quest = db.get_all_quest()
    file_audio_disponibili = db.get_file_audio_disponibili()
    return render_template(
        "audio_form.html",
        tag_disponibili=tag_disponibili,
        locations=locations,
        quest=quest,
        traccia=traccia,
        tag_attuali=tag_attuali,
        file_audio_disponibili=file_audio_disponibili,
        caricato=db.get_audio_caricato(traccia_id, con_dati=False),
        max_upload_mb=app.config["MAX_CONTENT_LENGTH"] // (1024 * 1024),
    )


@app.route("/audio/<int:traccia_id>/elimina", methods=["POST"])
@solo_master
def audio_elimina(traccia_id):
    db.delete_traccia_audio(traccia_id)
    return redirect(url_for("audio_lista"))


@app.route("/audio/<int:traccia_id>/file")
@solo_master
def audio_file(traccia_id):
    """I byte di una traccia di tipo file, per il player del copione e l'editor
    dei marcatori: dal DB se caricata dall'app, altrimenti da static/audio/.
    Il browser la scarica una volta intera (niente Range): l'URL porta ?v=<versione>,
    quindi può restare in cache a lungo."""
    traccia = db.get_traccia_audio(traccia_id)
    if not traccia or traccia.get("tipo_sorgente") != "file":
        abort(404)
    caricato = db.get_audio_caricato(traccia_id)
    if caricato:
        mime = caricato["mime"] if caricato["mime"] in _MIME_AUDIO_CONSENTITI else "application/octet-stream"
        response = make_response(bytes(caricato["data"]))
        response.headers.set("Content-Type", mime)
        response.set_etag(f"audio-{traccia_id}-{caricato['versione']}-{caricato['dimensione']}")
        # Range: i lettori <audio> della lista tracce ne hanno bisogno per il seek
        response = response.make_conditional(request, accept_ranges=True,
                                              complete_length=caricato["dimensione"])
    else:
        file_path = traccia.get("file_path")
        if not file_path or file_path not in db.get_file_audio_disponibili():
            abort(404)
        # conditional=True gestisce già ETag e Range
        response = send_from_directory(os.path.join(app.static_folder, "audio"), file_path, conditional=True)
    response.headers.set("X-Content-Type-Options", "nosniff")
    # private: solo il browser del master, mai cache condivise
    response.headers.set("Cache-Control", "private, max-age=31536000")
    return response


def _valida_marcatori(grezzi):
    """Valida la lista dei marcatori inviata dall'editor. Ritorna la lista pulita
    o solleva ValueError. Ogni marcatore: nome (unico, è quello che @cue richiama),
    tempo in secondi, loop_da facoltativo (inizio del pezzo da ripetere in attesa)."""
    if not isinstance(grezzi, list) or len(grezzi) > 100:
        raise ValueError("Lista marcatori non valida.")
    puliti, nomi = [], set()
    for m in grezzi:
        if not isinstance(m, dict):
            raise ValueError("Marcatore non valido.")
        # encode/decode: toglie i surrogati Unicode isolati, che il DB rifiuterebbe
        nome = str(m.get("nome") or "").encode("utf-8", "ignore").decode("utf-8").strip()[:60]
        if not nome:
            raise ValueError("Ogni marcatore ha bisogno di un nome.")
        if nome.lower() in nomi:
            raise ValueError(f"Il nome '{nome}' è usato due volte: @cue non saprebbe quale scegliere.")
        nomi.add(nome.lower())
        try:
            tempo = round(float(m.get("tempo")), 3)
            loop_da = m.get("loop_da")
            loop_da = None if loop_da in (None, "") else round(float(loop_da), 3)
        except (TypeError, ValueError, OverflowError):
            raise ValueError(f"Tempi non validi per '{nome}'.")
        if not (0 <= tempo <= 6 * 3600):
            raise ValueError(f"Tempo fuori dal brano per '{nome}'.")
        if loop_da is not None and not (0 <= loop_da <= tempo - 0.1):
            raise ValueError(f"Per '{nome}' l'inizio del loop deve stare prima del marcatore.")
        puliti.append({"nome": nome, "tempo": tempo, "loop_da": loop_da})
    return sorted(puliti, key=lambda m: m["tempo"])


@app.route("/audio/<int:traccia_id>/marcatori", methods=["GET", "POST"])
@solo_master
def audio_marcatori(traccia_id):
    traccia = db.get_traccia_audio(traccia_id)
    if not traccia:
        if request.method == "POST":
            return jsonify({"errore": "Traccia non trovata."}), 404
        flash("Traccia non trovata.")
        return redirect(url_for("audio_lista"))
    if request.method == "POST":
        try:
            marcatori = _valida_marcatori((request.get_json(silent=True) or {}).get("marcatori"))
        except ValueError as e:
            return jsonify({"errore": str(e)}), 400
        db.set_marcatori(traccia_id, marcatori)
        return jsonify({"marcatori": marcatori})
    url_file = ""
    if traccia.get("tipo_sorgente") == "file":
        caricato = db.get_audio_caricato(traccia_id, con_dati=False)
        url_file = _url_file_audio(traccia, caricato["versione"] if caricato else None)
    try:
        # Le proposte passano dalla stessa validazione del salvataggio: se non
        # la superano, il pulsante non compare invece di fallire al clic.
        proposte = _valida_marcatori(db.get_proposte_marcatori(traccia))
    except ValueError:
        proposte = []
    return render_template(
        "audio_marcatori.html",
        active="audio",
        traccia=traccia,
        marcatori=db.get_marcatori(traccia),
        proposte=proposte,
        youtube=traccia.get("tipo_sorgente") == "youtube",
        url_file=url_file,
    )


_MAX_FILE_MARCATORI = 1024 * 1024


def _marcatori_da_file(contenuto, traccia):
    """Marcatori da un file prodotto in locale (analisi_audio/esporta.py), già
    validati. Accetta anche il JSON di batch.py e una semplice lista di marcatori.
    ValueError con un messaggio leggibile se il file non va bene per la traccia."""
    if len(contenuto) > _MAX_FILE_MARCATORI:
        raise ValueError("File troppo grande per essere un file di marcatori.")
    try:
        dati = json.loads(contenuto.decode("utf-8-sig"))
    except (ValueError, RecursionError):
        raise ValueError("Il file non è un JSON di marcatori valido.")
    if isinstance(dati, dict):
        video = dati.get("youtube_id")
        if video and video != traccia.get("youtube_id"):
            raise ValueError(f"Il file è di un altro video ({dati.get('traccia') or video}): i tempi non tornerebbero.")
        lista = dati.get("marcatori")
        if lista is None:
            lista = db.get_proposte_marcatori({"marcatori_auto": dati})
    else:
        lista = dati
    marcatori = _valida_marcatori(lista)
    if not marcatori:
        raise ValueError("Il file non contiene marcatori.")
    return marcatori


@app.route("/audio/<int:traccia_id>/marcatori/importa", methods=["POST"])
@solo_master
def audio_marcatori_importa(traccia_id):
    """Sostituisce i marcatori di una traccia YouTube con quelli di un file: il video
    si analizza in locale, sul server arrivano solo nomi e tempi."""
    traccia = db.get_traccia_audio(traccia_id)
    if not traccia:
        return jsonify({"errore": "Traccia non trovata."}), 404
    if traccia.get("tipo_sorgente") != "youtube":
        return jsonify({"errore": "L'importazione da file è per le tracce YouTube."}), 400
    file = request.files.get("file")
    if not file:
        return jsonify({"errore": "Nessun file ricevuto."}), 400
    try:
        marcatori = _marcatori_da_file(file.read(_MAX_FILE_MARCATORI + 1), traccia)
    except ValueError as e:
        return jsonify({"errore": str(e)}), 400
    db.set_marcatori(traccia_id, marcatori)
    return jsonify({"marcatori": marcatori})


@app.route("/audio/tag")
@solo_master
def audio_tag_lista():
    tag = db.get_tag_con_conteggio_uso()
    return render_template("audio_tag_lista.html", active="audio", tag=tag)


@app.route("/audio/tag/<int:tag_id>/elimina", methods=["POST"])
@solo_master
def audio_tag_elimina(tag_id):
    db.delete_tag(tag_id)
    return redirect(url_for("audio_tag_lista"))


@app.route("/audio/bucket-files")
@solo_master
def audio_bucket_files():
    """
    Lista i file nel bucket Supabase SFX leggendo da storage.objects via Postgres.
    La LIST API di Supabase Storage è bloccata da RLS, quindi usiamo il DB già connesso.
    """
    if "sessione_locale" in app.extensions:
        import sessione_locale
        return jsonify(sessione_locale.suoni(db.percorso_sqlite()))

    supabase_url = os.environ.get("SUPABASE_URL", "").rstrip("/")
    bucket = os.environ.get("SUPABASE_BUCKET", "SFX")

    if not supabase_url:
        return jsonify({"error": "SUPABASE_URL non configurata nel .env"}), 500

    audio_ext = {".mp3", ".ogg", ".wav", ".flac", ".m4a", ".webm"}

    try:
        conn = db.get_connection()
        cur = conn.cursor()
        cur.execute(
            """
            SELECT name
            FROM storage.objects
            WHERE bucket_id = %s
            ORDER BY name
            """,
            (bucket,),
        )
        rows = cur.fetchall()
        cur.close()
        conn.close()
    except Exception as e:
        return jsonify({"error": f"Errore query storage.objects: {e}"}), 500

    files = []
    for (name,) in rows:
        if any(name.lower().endswith(ext) for ext in audio_ext):
            public_url = f"{supabase_url}/storage/v1/object/public/{bucket}/{name}"
            display_name = name.rsplit(".", 1)[0].replace("-", " ").replace("_", " ").title()
            files.append({"name": display_name, "file": name, "url": public_url})

    return jsonify(sorted(files, key=lambda x: x["name"]))


@app.route("/audio/json")
@solo_master
def audio_json():
    """Endpoint leggero per la soundboard: restituisce tutte le tracce come JSON."""
    tracce = db.get_all_tracce_audio()
    result = []
    for t in tracce:
        result.append({
            "id": t["id"],
            "nome": t["nome"],
            "tipo_sorgente": t.get("tipo_sorgente", "youtube"),
            "youtube_id": t.get("youtube_id"),
            "file_path": t.get("file_path"),
            "timestamp_inizio": t.get("timestamp_inizio", 0),
            "tags": t.get("tags", []),
        })
    return jsonify(result)


@app.route("/ping")
def ping():
    return '', 204


@app.route("/salute")
def salute():
    """Controllo di salute che passa dal database, al contrario di /ping.

    Serve a due cose: tenere attivo il progetto Supabase (il piano gratuito lo
    mette in pausa dopo una settimana senza attività sul database) e misurare
    quanto dista il database dal server: `db_ms` è il tempo di una query
    minima, cioè il costo fisso che ogni query dell'app paga in rete."""
    try:
        conn = db.get_connection()
        cur = conn.cursor()
        cur.execute("SELECT 1")  # la prima può includere l'apertura della connessione
        cur.fetchone()
        t0 = time.perf_counter()
        cur.execute("SELECT 1")
        cur.fetchone()
        db_ms = round((time.perf_counter() - t0) * 1000, 1)
        cur.close()
        conn.close()
    except Exception:  # noqa: BLE001 - qualunque guasto del database è "non in salute"
        app.logger.exception("Controllo di salute fallito")
        return jsonify({"ok": False}), 503
    risposta = jsonify({"ok": True, "db_ms": db_ms})
    risposta.headers["Cache-Control"] = "no-store"
    return risposta


if __name__ == "__main__":
    # Il debugger interattivo di Werkzeug espone una console che può leggere
    # app.config (SECRET_KEY inclusa): attivo solo su richiesta esplicita.
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1", port=5000)
