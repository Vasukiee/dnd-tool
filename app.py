from flask import Flask, render_template, request, redirect, url_for, flash, session
from urllib.parse import urlparse
from werkzeug.security import check_password_hash
import logging
import os
import time
from itertools import groupby
import db
import copioni
import cronaca
import indagini_partita
import indagini_web
import rete
import indagini_web_scene  # noqa: F401  (aggiunge le sue pagine al blueprint)

app = Flask(__name__)
app.secret_key = "campagna-locale-non-serve-sicurezza-vera"

# Un campo mai compilato è vuoto: nei moduli "None" finirebbe salvato come testo.
# Nei dati più vecchi è già successo, quindi anche il testo "None" si legge vuoto
app.jinja_env.finalize = lambda valore: "" if valore is None or valore == "None" else valore

if not os.environ.get("CAMPAGNA_DB"):
    db.copia_di_sicurezza()     # prima di qualunque conversione

# Aggiunge le tabelle introdotte dagli aggiornamenti; i dati restano intatti
db.applica_schema()

# reset a True a ogni avvio del processo
modalita_giocatrice_attiva = True

@app.context_processor
def inietta_modalita_giocatrice():
    return {"modalita_giocatrice": modalita_giocatrice_attiva}


@app.context_processor
def inietta_palette():
    return {"palette_personalizzata": db.get_palette(), "temi_palette": TEMI}


def _int_or_none(value):
    try:
        return int(value) if value else None
    except ValueError:
        return None


def _kwargs_da_form(form, campi):
    kwargs = {}
    for campo in campi:
        valore = form.get(campo, "").strip()
        if valore:
            kwargs[campo] = valore
    return kwargs

# Il blueprint non può importare app (gira come __main__): legge la modalità da qui
app.config["MODALITA_GIOCATRICE"] = lambda: modalita_giocatrice_attiva
app.register_blueprint(indagini_web.blueprint)

SESSIONE_TEMPLATE_NUMERO = 0

# --- HOME ---

# Il nome che si compila da solo nell'ingresso PRTS: è scena, non una vera utenza
OPERATORE = "Prof. Vxnitas"
# L'ingresso si mostra una volta per ogni avvio dell'app, non a ogni ritorno al sommario
AVVIO = str(int(time.time()))

@app.route("/")
def home():
    stats = db.get_stats_riepilogo(solo_visibili=modalita_giocatrice_attiva)
    quest = [q for q in db.get_all_quest_full() if q["stato"] == "attiva"
             and (q.get("visibile_giocatrice") or not modalita_giocatrice_attiva)]
    # Il nome di un'indagine può essere uno spoiler: solo in vista Master
    partita = None if modalita_giocatrice_attiva else indagini_partita.riepilogo()
    return render_template("home.html", active="home", operatore=OPERATORE, avvio=AVVIO, stats=stats, eventi_recenti=db.get_eventi_recenti(n=3),
                           quest_attive=quest, partita=partita)

# --- COPIONI ---

def _copioni_visibili():
    """I copioni che si possono aprire adesso, con la loro spunta."""
    completate = db.get_sessioni_completate_map()
    elenco = [{**s, "completata": completate.get(s["codice"], False), "is_template": s["codice"] == SESSIONE_TEMPLATE_NUMERO}
              for s in copioni.elenca_sessioni()]
    return [s for s in elenco if s["completata"] or s["is_template"] or not modalita_giocatrice_attiva]


@app.route("/copioni")
def copioni_indice():
    sessioni, episodi = _copioni_visibili(), db.get_all_episodi()
    titoli = {e["numero"]: e["titolo"] for e in episodi}
    gruppi = [{"numero": numero, "titolo": titoli.get(numero, ""), "sessioni": list(sue)}
              for numero, sue in groupby(sessioni, key=lambda s: s["episodio"])]
    # Il prossimo copione, di solito, è la sessione dopo l'ultima dell'episodio in corso
    in_corso = episodi[0]["numero"] if episodi else None
    ultima = max((s["numero"] for s in sessioni if s["episodio"] == in_corso), default=0)
    return render_template("copioni_indice.html", active="copioni", gruppi=gruppi, episodi=episodi,
                           in_corso=in_corso, prossima=min(ultima + 1, copioni.MASSIMO))


def _codice_dal_modulo():
    """Il codice scelto con episodio e numero; il numero sbagliato diventa 0, che non è valido."""
    scritto, episodio = request.form.get("numero", "").strip(), _int_or_none(request.form.get("episodio"))
    if episodio and episodio not in {e["numero"] for e in db.get_all_episodi()}:
        raise copioni.NumeroNonValido("Quell'episodio non esiste più.")
    numero = int(scritto) if scritto.isascii() and scritto.isdigit() and int(scritto) <= copioni.MASSIMO else 0
    return copioni.codice(episodio, numero)


@app.route("/copioni/nuovo", methods=["POST"])
def copioni_nuovo():
    try:
        codice = _codice_dal_modulo()
        copioni.crea_copione(codice, request.form.get("titolo", ""))
    except copioni.NumeroNonValido as errore:
        flash(str(errore))
        return redirect(url_for("copioni_indice"))
    db.set_sessione_completata(codice, False)       # una spunta rimasta da un copione che non c'è più
    return redirect(url_for("copioni_modifica", codice=codice))


@app.route("/copioni/<int:codice>")
def copioni_dettaglio(codice):
    is_template = (codice == SESSIONE_TEMPLATE_NUMERO)
    completata = db.get_sessione_completata(codice)

    if modalita_giocatrice_attiva and not is_template and not completata:
        flash("Questa sessione non è ancora disponibile.")
        return redirect(url_for("copioni_indice"))

    titolo, html, heading_list = copioni.renderizza_sessione(codice)
    if html is None:
        flash("Nessun copione trovato per quella sessione.")
        return redirect(url_for("copioni_indice"))

    sessioni = copioni.elenca_sessioni()
    return render_template(
        "copioni_dettaglio.html",
        active="copioni",
        codice=codice,
        nome=copioni.nome_sessione(codice),
        titolo=titolo,
        contenuto_html=html,
        heading_list=heading_list,
        sessioni=sessioni,
        completata=completata,
        is_template=is_template,
    )


@app.route("/copioni/<int:codice>/modifica", methods=["GET", "POST"])
def copioni_modifica(codice):
    percorso = copioni.get_file_path_sessione(codice)
    if percorso is None:
        flash("File copione non trovato o sessione non esistente.")
        return redirect(url_for("copioni_dettaglio", codice=codice))
    if request.method == "POST":
        if request.is_json:
            testo = request.get_json(force=True).get("contenuto", "")
            with open(percorso, "w", encoding="utf-8") as fh:
                fh.write(testo)
            return {"ok": True}
        testo = request.form.get("contenuto", "")
        with open(percorso, "w", encoding="utf-8") as fh:
            fh.write(testo)
        flash("Copione salvato.")
        return redirect(url_for("copioni_dettaglio", codice=codice))
    with open(percorso, "r", encoding="utf-8") as fh:
        testo = fh.read()
    titolo = copioni.estrai_titolo(testo) or copioni.nome_sessione(codice)
    return render_template(
        "copioni_modifica.html",
        active="copioni",
        codice=codice,
        titolo=titolo,
        contenuto=testo,
        nome_file=os.path.basename(percorso),
    )


@app.route("/copioni/<int:codice>/toggle-completata", methods=["POST"])
def copioni_toggle_completata(codice):
    nuovo_stato = not db.get_sessione_completata(codice)
    db.set_sessione_completata(codice, nuovo_stato)
    return redirect(url_for("copioni_dettaglio", codice=codice))


@app.route("/copioni/<int:codice>/numero", methods=["POST"])
def copioni_numero(codice):
    if codice != SESSIONE_TEMPLATE_NUMERO:
        try:
            nuovo = _codice_dal_modulo()
            copioni.rinumera(codice, nuovo)
        except copioni.NumeroNonValido as errore:
            flash(str(errore))
        else:
            if nuovo != codice:
                db.rinumera_sessione_copione(codice, nuovo)
                flash(f"{copioni.nome_sessione(codice)}: ora è {copioni.nome_sessione(nuovo).lower()}.")
    return redirect(url_for("copioni_indice"))


# --- NPC ---

@app.route("/npc")
def lista_npc():
    npc_list = db.get_all_npc_full()
    if modalita_giocatrice_attiva:
        npc_list = [n for n in npc_list if n.get("visibile_giocatrice")]
    return render_template("npc_lista.html", active="npc", npc_list=npc_list)


@app.route("/npc/<int:npc_id>")
def dettaglio_npc(npc_id):
    npc = db.get_npc_full(npc_id)
    if not npc:
        flash("Personaggio non trovato.")
        return redirect(url_for("lista_npc"))
    if modalita_giocatrice_attiva and not npc.get("visibile_giocatrice"):
        flash("Questo personaggio non è ancora disponibile.")
        return redirect(url_for("lista_npc"))
    tutti = [n for n in db.get_all_npc_full() if n.get("visibile_giocatrice") or not modalita_giocatrice_attiva]
    legami = rete.disegna(npc, tutti, db.get_incarichi_per_npc(solo_visibili=modalita_giocatrice_attiva))
    return render_template("npc_dettaglio.html", active="npc", npc=npc, legami=legami,
                           elenco=[(n["id"], n["nome"], n["ruolo"]) for n in tutti])


@app.route("/npc/nuovo", methods=["GET", "POST"])
def nuovo_npc():
    if request.method == "POST":
        kwargs = _kwargs_da_form(request.form, [
            "ruolo", "stato", "relazione_pg", "descrizione_breve", "note_caratteriali", "note"
        ])
        if request.form.get("fazione_id"):
            kwargs["fazione_id"] = int(request.form["fazione_id"])
        if request.form.get("location_attuale_id"):
            kwargs["location_attuale_id"] = int(request.form["location_attuale_id"])
        if request.form.get("livello_contaminazione"):
            kwargs["livello_contaminazione"] = int(request.form["livello_contaminazione"])
        if request.form.get("ultima_apparizione_sessione"):
            kwargs["ultima_apparizione_sessione"] = int(request.form["ultima_apparizione_sessione"])
        npc_id = db.upsert_npc(request.form["nome"], **kwargs)
        flash(f"Personaggio '{request.form['nome']}' salvato.")
        return redirect(url_for("dettaglio_npc", npc_id=npc_id))

    fazioni = db.get_all_fazioni_full()
    locations = db.get_all_locations()
    return render_template("npc_form.html", active="npc", npc=None, fazioni=fazioni, locations=locations)


@app.route("/npc/<int:npc_id>/edita", methods=["GET", "POST"])
def edita_npc(npc_id):
    npc = db.get_npc_full(npc_id)
    if not npc:
        flash("Personaggio non trovato.")
        return redirect(url_for("lista_npc"))

    if request.method == "POST":
        kwargs = _kwargs_da_form(request.form, [
            "ruolo", "stato", "relazione_pg", "descrizione_breve", "note_caratteriali", "note"
        ])
        kwargs["fazione_id"] = _int_or_none(request.form.get("fazione_id"))
        kwargs["location_attuale_id"] = _int_or_none(request.form.get("location_attuale_id"))
        kwargs["livello_contaminazione"] = int(request.form.get("livello_contaminazione") or 0)
        kwargs["ultima_apparizione_sessione"] = _int_or_none(request.form.get("ultima_apparizione_sessione"))
        db.upsert_npc(request.form["nome"], **kwargs)
        flash(f"Personaggio '{request.form['nome']}' aggiornato.")
        return redirect(url_for("dettaglio_npc", npc_id=npc_id))

    fazioni = db.get_all_fazioni_full()
    locations = db.get_all_locations()
    return render_template("npc_form.html", active="npc", npc=npc, fazioni=fazioni, locations=locations)


@app.route("/npc/<int:npc_id>/elimina", methods=["POST"])
def elimina_npc(npc_id):
    try:
        db.delete_record("npc", npc_id)
        flash("Personaggio eliminato dal registro.")
    except db.EliminazioneBloccata as e:
        flash(str(e))
    return redirect(url_for("lista_npc"))


@app.route("/npc/<int:npc_id>/toggle-visibile", methods=["POST"])
def npc_toggle_visibile(npc_id):
    db.set_npc_visibile(npc_id, not db.get_npc_visibile(npc_id))
    return redirect(url_for("lista_npc"))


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
    return render_template("fazioni_dettaglio.html", active="fazioni", fazione=fazione,
                           elenco=[(f["id"], f["nome"], f["relazione_pg"]) for f in db.get_all_fazioni_full()])


@app.route("/fazioni/nuova", methods=["GET", "POST"])
def nuova_fazione():
    if request.method == "POST":
        kwargs = _kwargs_da_form(request.form, ["nome_popolare", "ideologia", "territorio", "stato_attuale", "note"])
        kwargs["relazione_pg"] = request.form.get("relazione_pg", "neutrale")
        kwargs["attiva"] = int(request.form.get("attiva", 1))
        db.upsert_fazione(request.form["nome"], **kwargs)
        flash(f"Fazione '{request.form['nome']}' salvata.")
        return redirect(url_for("lista_fazioni"))
    return render_template("fazioni_form.html", active="fazioni", fazione=None)


@app.route("/fazioni/<int:fazione_id>/edita", methods=["GET", "POST"])
def edita_fazione(fazione_id):
    fazione = db.get_fazione_full(fazione_id)
    if not fazione:
        flash("Fazione non trovata.")
        return redirect(url_for("lista_fazioni"))

    if request.method == "POST":
        kwargs = _kwargs_da_form(request.form, ["nome_popolare", "ideologia", "territorio", "stato_attuale", "note"])
        kwargs["relazione_pg"] = request.form.get("relazione_pg", "neutrale")
        kwargs["attiva"] = int(request.form.get("attiva", 1))
        db.upsert_fazione(request.form["nome"], **kwargs)
        flash(f"Fazione '{request.form['nome']}' aggiornata.")
        return redirect(url_for("dettaglio_fazione", fazione_id=fazione_id))

    return render_template("fazioni_form.html", active="fazioni", fazione=fazione)


@app.route("/fazioni/<int:fazione_id>/elimina", methods=["POST"])
def elimina_fazione(fazione_id):
    try:
        db.delete_record("fazioni", fazione_id)
        flash("Fazione eliminata dal registro.")
    except db.EliminazioneBloccata as e:
        flash(str(e))
    return redirect(url_for("lista_fazioni"))


# --- LOCATIONS ---

@app.route("/locations")
def lista_locations():
    locations_list = db.get_all_locations_full()
    if modalita_giocatrice_attiva:
        locations_list = [l for l in locations_list if l.get("visibile_giocatrice")]
    return render_template("locations_lista.html", active="locations", locations_list=locations_list)


@app.route("/locations/<int:location_id>")
def dettaglio_location(location_id):
    location = db.get_location_full(location_id)
    if not location:
        flash("Luogo non trovato.")
        return redirect(url_for("lista_locations"))
    if modalita_giocatrice_attiva and not location.get("visibile_giocatrice"):
        flash("Questo luogo non è ancora disponibile.")
        return redirect(url_for("lista_locations"))
    return render_template("locations_dettaglio.html", active="locations", location=location,
                           elenco=[(l["id"], l["nome"], l["tipo"]) for l in db.get_all_locations_full()
                                   if l.get("visibile_giocatrice") or not modalita_giocatrice_attiva])


@app.route("/locations/nuova", methods=["GET", "POST"])
def nuova_location():
    if request.method == "POST":
        kwargs = _kwargs_da_form(request.form, ["tipo", "descrizione_breve", "stato_attuale", "note"])
        if request.form.get("fazione_controllante_id"):
            kwargs["fazione_controllante_id"] = int(request.form["fazione_controllante_id"])
        db.upsert_location(request.form["nome"], **kwargs)
        flash(f"Luogo '{request.form['nome']}' salvato.")
        return redirect(url_for("lista_locations"))

    fazioni = db.get_all_fazioni_full()
    return render_template("locations_form.html", active="locations", location=None, fazioni=fazioni)


@app.route("/locations/<int:location_id>/edita", methods=["GET", "POST"])
def edita_location(location_id):
    location = db.get_location_full(location_id)
    if not location:
        flash("Luogo non trovato.")
        return redirect(url_for("lista_locations"))

    if request.method == "POST":
        kwargs = _kwargs_da_form(request.form, ["tipo", "descrizione_breve", "stato_attuale", "note"])
        kwargs["fazione_controllante_id"] = _int_or_none(request.form.get("fazione_controllante_id"))
        db.upsert_location(request.form["nome"], **kwargs)
        flash(f"Luogo '{request.form['nome']}' aggiornato.")
        return redirect(url_for("dettaglio_location", location_id=location_id))

    fazioni = db.get_all_fazioni_full()
    return render_template("locations_form.html", active="locations", location=location, fazioni=fazioni)


@app.route("/locations/<int:location_id>/elimina", methods=["POST"])
def elimina_location(location_id):
    try:
        db.delete_record("locations", location_id)
        flash("Luogo eliminato dal registro.")
    except db.EliminazioneBloccata as e:
        flash(str(e))
    return redirect(url_for("lista_locations"))


@app.route("/locations/<int:location_id>/toggle-visibile", methods=["POST"])
def location_toggle_visibile(location_id):
    db.set_location_visibile(location_id, not db.get_location_visibile(location_id))
    return redirect(url_for("lista_locations"))


# --- QUEST ---

@app.route("/quest")
def lista_quest():
    quest_list = db.get_all_quest_full()
    if modalita_giocatrice_attiva:
        quest_list = [q for q in quest_list if q.get("visibile_giocatrice")]
    return render_template("quest_lista.html", active="quest", quest_list=quest_list)


@app.route("/quest/<int:quest_id>")
def dettaglio_quest(quest_id):
    quest = db.get_quest_full(quest_id)
    if not quest:
        flash("Incarico non trovato.")
        return redirect(url_for("lista_quest"))
    if modalita_giocatrice_attiva and not quest.get("visibile_giocatrice"):
        flash("Questo incarico non è ancora disponibile.")
        return redirect(url_for("lista_quest"))
    return render_template("quest_dettaglio.html", active="quest", quest=quest,
                           elenco=[(q["id"], q["nome"], q["stato"]) for q in db.get_all_quest_full()
                                   if q.get("visibile_giocatrice") or not modalita_giocatrice_attiva])


@app.route("/quest/nuova", methods=["GET", "POST"])
def nuova_quest():
    if request.method == "POST":
        kwargs = _kwargs_da_form(request.form, ["riassunto", "obiettivo_attuale", "note"])
        kwargs["tipo"] = request.form.get("tipo", "side")
        kwargs["stato"] = request.form.get("stato", "attiva")
        if request.form.get("location_id"):
            kwargs["location_id"] = int(request.form["location_id"])
        if request.form.get("sessione_inizio"):
            kwargs["sessione_inizio"] = int(request.form["sessione_inizio"])
        if request.form.get("sessione_fine"):
            kwargs["sessione_fine"] = int(request.form["sessione_fine"])
        quest_id = db.upsert_quest(request.form["nome"], **kwargs)
        flash(f"Incarico '{request.form['nome']}' salvato.")
        return redirect(url_for("dettaglio_quest", quest_id=quest_id))

    locations = db.get_all_locations()
    return render_template("quest_form.html", active="quest", quest=None, locations=locations)

@app.route("/quest/<int:quest_id>/edita", methods=["GET", "POST"])
def edita_quest(quest_id):
    quest = db.get_quest_full(quest_id)
    if not quest:
        flash("Incarico non trovato.")
        return redirect(url_for("lista_quest"))

    if request.method == "POST":
        kwargs = _kwargs_da_form(request.form, ["riassunto", "obiettivo_attuale", "note"])
        kwargs["tipo"] = request.form.get("tipo", "side")
        kwargs["stato"] = request.form.get("stato", "attiva")
        kwargs["location_id"] = _int_or_none(request.form.get("location_id"))
        kwargs["sessione_inizio"] = _int_or_none(request.form.get("sessione_inizio"))
        kwargs["sessione_fine"] = _int_or_none(request.form.get("sessione_fine"))
        db.aggiorna_quest(quest_id, request.form["nome"], **kwargs)
        flash(f"Incarico '{request.form['nome']}' aggiornato.")
        return redirect(url_for("dettaglio_quest", quest_id=quest_id))

    locations = db.get_all_locations()
    return render_template("quest_form.html", active="quest", quest=quest, locations=locations)


@app.route("/quest/<int:quest_id>/elimina", methods=["POST"])
def elimina_quest(quest_id):
    try:
        db.delete_record("quest", quest_id)
        flash("Incarico eliminato dal registro.")
    except db.EliminazioneBloccata as e:
        flash(str(e))
    return redirect(url_for("lista_quest"))


@app.route("/quest/<int:quest_id>/toggle-visibile", methods=["POST"])
def quest_toggle_visibile(quest_id):
    db.set_quest_visibile(quest_id, not db.get_quest_visibile(quest_id))
    return redirect(url_for("lista_quest"))


@app.route("/quest/<int:quest_id>/collega-npc", methods=["GET", "POST"])
def collega_npc_quest(quest_id):
    quest = db.get_quest_full(quest_id)
    if not quest:
        flash("Incarico non trovato.")
        return redirect(url_for("lista_quest"))

    if request.method == "POST":
        npc_id = int(request.form["npc_id"])
        ruolo = request.form.get("ruolo_nella_quest", "").strip() or None
        db.link_npc_quest(quest_id, npc_id, ruolo_nella_quest=ruolo)
        flash("Personaggio collegato all'incarico.")
        return redirect(url_for("dettaglio_quest", quest_id=quest_id))

    npc_list = db.get_all_npc_full()
    return render_template("quest_collega_npc.html", active="quest", quest=quest, npc_list=npc_list)


@app.route("/quest/<int:quest_id>/scollega-npc/<int:npc_id>", methods=["POST"])
def scollega_npc_da_quest(quest_id, npc_id):
    db.unlink_npc_quest(quest_id, npc_id)
    flash("Collegamento rimosso.")
    return redirect(url_for("dettaglio_quest", quest_id=quest_id))


@app.route("/npc/<int:npc_id>/scollega-quest/<int:quest_id>", methods=["POST"])
def scollega_quest_da_npc(npc_id, quest_id):
    db.unlink_npc_quest(quest_id, npc_id)
    flash("Collegamento rimosso.")
    return redirect(url_for("dettaglio_npc", npc_id=npc_id))


# --- EVENTI ---

_VISTE_CRONACA = ("episodi", "sessioni")


def _numero(valore):
    """Un numero di sessione o di episodio, o None se non è valido."""
    numero = _int_or_none(valore)
    return numero if numero and 1 <= numero <= 9999 else None


def _episodio_scelto(valore):
    """L'id di un episodio che esiste, o None."""
    episodio_id = _int_or_none(valore)
    return episodio_id if episodio_id in {e["id"] for e in db.get_all_episodi()} else None


def _torna_in_cronaca(episodio_id=None):
    """Riapre l'episodio su cui si stava lavorando (0: gli eventi senza episodio)."""
    return redirect(url_for("lista_eventi", aperto=episodio_id or 0))


@app.route("/eventi")
def lista_eventi():
    eventi, episodi = db.get_all_eventi(), db.get_all_episodi()
    if request.args.get("vista") in _VISTE_CRONACA:
        session["cronaca"] = request.args["vista"]
    vista = session.get("cronaca", "episodi") if episodi else "sessioni"
    archivio = cronaca.per_episodi(eventi, episodi)
    scelto = None
    if vista == "episodi":      # quello su cui si lavorava, o il più recente
        aperto = _int_or_none(request.args.get("aperto"))
        scelto = next((g for g in archivio if (g["id"] or 0) == aperto), archivio[0])
        eventi = [e for e in eventi if e["episodio_id"] == scelto["id"]]
    sessioni = cronaca.per_sessioni(eventi)
    sigle = cronaca.sigle(sessioni)
    return render_template("eventi_lista.html", active="eventi", archivio=archivio, scelto=scelto, episodi=episodi,
                           sessioni=sessioni, sigle=sigle,
                           ritrovamenti=[r for r in db.get_all_ritrovamenti() if r["evento_id"] in sigle], quanti=len(eventi),
                           ultima=max((e["data_inserimento"] or "" for e in eventi), default=""),
                           prossimo=episodi[0]["numero"] + 1 if episodi else 1, data_breve=cronaca.data_breve,
                           copioni_aperti={s["codice"] for s in _copioni_visibili()}, codice=copioni.codice)


def _salva_evento(salva, messaggio):
    """Legge il modulo e chiama salva(**campi); restituisce la risposta, o None se manca qualcosa."""
    sessione, riassunto = _numero(request.form.get("sessione")), request.form.get("riassunto", "").strip()
    if sessione is None or not riassunto:
        flash("Servono un riassunto e un numero di sessione da 1 in su.")
        return None
    episodio_id = _episodio_scelto(request.form.get("episodio_id"))
    salva(
        sessione=sessione,
        riassunto=riassunto,
        conseguenze_attive=request.form.get("conseguenze_attive", "").strip() or None,
        location_id=_int_or_none(request.form.get("location_id")),
        episodio_id=episodio_id,
    )
    flash(messaggio)
    return _torna_in_cronaca(episodio_id)


def _modulo_evento(evento, nuovo):
    return render_template("eventi_form.html", active="eventi", evento=evento, nuovo=nuovo,
                           locations=db.get_all_locations(), episodi=db.get_all_episodi())


def _evento_dal_modulo():
    """Se qualcosa non va, quello che era già scritto non si perde."""
    return {**request.form, "location_id": _int_or_none(request.form.get("location_id")),
            "episodio_id": _int_or_none(request.form.get("episodio_id"))}


@app.route("/eventi/nuovo", methods=["GET", "POST"])
def nuovo_evento():
    if request.method == "POST":
        return (_salva_evento(db.add_evento, "Evento registrato nella cronaca.")
                or _modulo_evento(_evento_dal_modulo(), nuovo=True))
    # Di solito si scrive dell'ultima sessione, o di quella da cui si arriva
    ultimo = next(iter(db.get_eventi_recenti(n=1)), None) or {}
    if "episodio_id" in request.args:
        proposta = {"episodio_id": _int_or_none(request.args["episodio_id"]),
                    "sessione": _numero(request.args.get("sessione"))}
    else:
        proposta = {"episodio_id": ultimo.get("episodio_id"), "sessione": ultimo.get("sessione")}
    return _modulo_evento(proposta, nuovo=True)


@app.route("/eventi/<int:evento_id>/modifica", methods=["GET", "POST"])
def modifica_evento(evento_id):
    evento = db.get_evento(evento_id)
    if evento is None:
        flash("Evento non trovato.")
        return redirect(url_for("lista_eventi"))
    if request.method == "POST":
        return (_salva_evento(lambda **campi: db.aggiorna_evento(evento_id, **campi), "Evento aggiornato.")
                or _modulo_evento(_evento_dal_modulo(), nuovo=False))
    return _modulo_evento(evento, nuovo=False)


@app.route("/eventi/sposta", methods=["POST"])
def sposta_sessione():
    da_sessione, sessione = _int_or_none(request.form.get("da_sessione")), _numero(request.form.get("sessione"))
    scelto = request.form.get("episodio_id") or None
    episodio_id = _episodio_scelto(scelto)
    if da_sessione is None or sessione is None:
        flash("Il numero della sessione deve essere da 1 in su.")
    elif scelto and episodio_id is None:
        flash("Quell'episodio non esiste più.")
    elif db.sposta_sessione(_int_or_none(request.form.get("da_episodio")), da_sessione, episodio_id, sessione):
        flash("Sessione spostata.")
        return _torna_in_cronaca(episodio_id)
    return redirect(url_for("lista_eventi"))


def _salva_episodio(salva, messaggio, episodio_id=None):
    """salva(numero, titolo) restituisce l'id di un episodio nuovo; per uno che c'è già serve episodio_id."""
    numero = _numero(request.form.get("numero"))
    if numero is None:
        flash("Il numero dell'episodio deve essere da 1 in su.")
    else:
        try:
            episodio_id = salva(numero, request.form.get("titolo", "").strip()) or episodio_id
            flash(messaggio)
        except db.NumeroOccupato:
            flash(f"C'è già un episodio {numero}.")
        except copioni.NumeroNonValido as errore:
            flash(f"L'episodio non ha cambiato numero. {errore}")
    return redirect(url_for("lista_eventi", aperto=episodio_id))


@app.route("/episodi/nuovo", methods=["POST"])
def nuovo_episodio():
    session["cronaca"] = "episodi"      # altrimenti non lo si vedrebbe comparire
    return _salva_episodio(db.add_episodio, "Episodio aggiunto.")


@app.route("/episodi/<int:episodio_id>/modifica", methods=["POST"])
def modifica_episodio(episodio_id):
    def salva(numero, titolo):
        prima = next((e["numero"] for e in db.get_all_episodi() if e["id"] == episodio_id), None)
        db.aggiorna_episodio(episodio_id, numero, titolo)
        if prima is None or prima == numero:
            return
        try:
            spostati = copioni.rinumera_episodio(prima, numero)
        except copioni.NumeroNonValido:
            db.aggiorna_episodio(episodio_id, prima, titolo)        # episodio e copioni restano insieme
            raise
        for vecchio, nuovo in spostati.items():
            db.rinumera_sessione_copione(vecchio, nuovo)
    return _salva_episodio(salva, "Episodio aggiornato.", episodio_id)


@app.route("/episodi/<int:episodio_id>/elimina", methods=["POST"])
def elimina_episodio(episodio_id):
    db.elimina_episodio(episodio_id)
    flash("Episodio eliminato. I suoi eventi sono rimasti in cronaca, senza episodio.")
    return redirect(url_for("lista_eventi"))


@app.route("/eventi/<int:evento_id>/elimina", methods=["POST"])
def elimina_evento(evento_id):
    evento = db.get_evento(evento_id) or {}
    try:
        db.delete_record("eventi", evento_id)
        flash("Evento eliminato dalla cronaca.")
    except db.EliminazioneBloccata as e:
        flash(str(e))
    return _torna_in_cronaca(evento.get("episodio_id"))


def _salva_ritrovamento(salva, messaggio):
    """Legge il modulo e chiama salva(nome, evento_id)."""
    nome = request.form.get("nome", "").strip()
    evento = db.get_evento(_int_or_none(request.form.get("evento_id")))
    if not nome or evento is None:
        flash("Servono il nome dell'oggetto e l'evento in cui è stato trovato.")
        return redirect(url_for("lista_eventi"))
    salva(nome, evento["id"])
    flash(messaggio)
    return _torna_in_cronaca(evento["episodio_id"])


@app.route("/ritrovamenti/nuovo", methods=["POST"])
def nuovo_ritrovamento():
    return _salva_ritrovamento(db.add_ritrovamento, "Ritrovamento aggiunto.")


@app.route("/ritrovamenti/<int:ritrovamento_id>/modifica", methods=["POST"])
def modifica_ritrovamento(ritrovamento_id):
    return _salva_ritrovamento(lambda *campi: db.aggiorna_ritrovamento(ritrovamento_id, *campi),
                               "Ritrovamento aggiornato.")


@app.route("/ritrovamenti/<int:ritrovamento_id>/elimina", methods=["POST"])
def elimina_ritrovamento(ritrovamento_id):
    trovato = next((r for r in db.get_all_ritrovamenti() if r["id"] == ritrovamento_id), {})
    db.elimina_ritrovamento(ritrovamento_id)
    flash("Ritrovamento eliminato.")
    return _torna_in_cronaca(trovato.get("episodio_id"))


# --- FATTI ACCERTATI ---

@app.route("/fatti")
def lista_fatti():
    fatti_list = db.get_all_fatti()
    return render_template("fatti_lista.html", active="fatti", fatti_list=fatti_list)


@app.route("/fatti/nuovo", methods=["GET", "POST"])
def nuovo_fatto():
    if request.method == "POST":
        sessione = _int_or_none(request.form.get("sessione"))
        db.add_fatto_accertato(
            descrizione=request.form["descrizione"],
            sessione=sessione,
            rilevanza=request.form.get("rilevanza", "media"),
        )
        flash("Verità accertata registrata.")
        return redirect(url_for("lista_fatti"))
    return render_template("fatti_form.html", active="fatti")


@app.route("/fatti/<int:fatto_id>/elimina", methods=["POST"])
def elimina_fatto(fatto_id):
    try:
        db.delete_record("fatti_accertati", fatto_id)
        flash("Verità eliminata dal registro.")
    except db.EliminazioneBloccata as e:
        flash(str(e))
    return redirect(url_for("lista_fatti"))


# --- SOGGETTI ---

@app.route("/soggetti")
def pg_lista_page():
    pgs = db.get_all_pg()
    return render_template("pg_lista.html", active="pg", pgs=pgs)


@app.route("/soggetti/nuovo", methods=["GET", "POST"])
def nuovo_pg():
    if request.method == "POST":
        kwargs = _kwargs_da_form(request.form, [
            "nome", "classe", "razza", "condizione_fisica", "ferite_attive",
            "equipaggiamento", "risorse", "note", "background",
            "oripatia_agente", "oripatia_vettore", "oripatia_progressione",
            "oripatia_risposta_arti", "oripatia_prognosi", "oripatia_note", "stato",
        ])
        kwargs["sessione_corrente"] = int(request.form.get("sessione_corrente") or 0)
        kwargs["location_attuale_id"] = _int_or_none(request.form.get("location_attuale_id"))
        kwargs["hp_correnti"] = _int_or_none(request.form.get("hp_correnti"))
        kwargs["hp_massimi"] = _int_or_none(request.form.get("hp_massimi"))
        kwargs["stadio_oripatia"] = max(0, min(4, int(request.form.get("stadio_oripatia") or 0)))
        pg_id = db.crea_pg(**kwargs)
        flash("Personaggio creato.")
        return redirect(url_for("pg_dettaglio", pg_id=pg_id))
    locations = db.get_all_locations()
    return render_template("pg_form.html", active="pg", pg=None, locations=locations, statistiche=[], abilita=[])


@app.route("/soggetti/<int:pg_id>", methods=["GET", "POST"])
def pg_dettaglio(pg_id):
    pg = db.get_pg_by_id(pg_id)
    if pg is None:
        flash("Personaggio non trovato.")
        return redirect(url_for("pg_lista_page"))
    if request.method == "POST":
        kwargs = _kwargs_da_form(request.form, [
            "nome", "classe", "razza", "condizione_fisica", "ferite_attive",
            "equipaggiamento", "risorse", "note", "background",
            "oripatia_agente", "oripatia_vettore", "oripatia_progressione",
            "oripatia_risposta_arti", "oripatia_prognosi", "oripatia_note", "stato",
        ])
        kwargs["sessione_corrente"] = int(request.form.get("sessione_corrente") or 0)
        kwargs["location_attuale_id"] = _int_or_none(request.form.get("location_attuale_id"))
        kwargs["hp_correnti"] = _int_or_none(request.form.get("hp_correnti"))
        kwargs["hp_massimi"] = _int_or_none(request.form.get("hp_massimi"))
        kwargs["stadio_oripatia"] = max(0, min(4, int(request.form.get("stadio_oripatia") or 0)))
        db.aggiorna_pg(pg_id, **kwargs)
        for key, val in request.form.items():
            if key.startswith("stat_") and val.isdigit():
                stat_id = int(key[5:])
                db.aggiorna_statistica_pg(stat_id, max(0, min(10, int(val))))
        flash("Personaggio aggiornato.")
        return redirect(url_for("pg_dettaglio", pg_id=pg_id))
    locations = db.get_all_locations()
    statistiche = db.get_statistiche_pg(pg_id)
    abilita = db.get_abilita_pg(pg_id)
    return render_template("pg_form.html", active="pg", pg=pg, locations=locations, statistiche=statistiche, abilita=abilita)


@app.route("/soggetti/<int:pg_id>/elimina", methods=["POST"])
def elimina_pg(pg_id):
    db.delete_pg(pg_id)
    flash("Personaggio eliminato.")
    return redirect(url_for("pg_lista_page"))




@app.route("/soggetti/<int:pg_id>/statistiche/aggiungi", methods=["POST"])
def pg_aggiungi_statistica(pg_id):
    pg = db.get_pg_by_id(pg_id)
    if pg is None:
        flash("Personaggio non trovato.")
        return redirect(url_for("pg_lista_page"))
    nome = request.form.get("nome_statistica", "").strip()
    valore = max(0, min(10, int(request.form.get("valore_statistica") or 5)))
    if nome:
        db.aggiungi_statistica_pg(pg_id, nome, valore)
        flash(f"Statistica '{nome}' aggiunta.")
    return redirect(url_for("pg_dettaglio", pg_id=pg_id))


@app.route("/soggetti/<int:pg_id>/statistiche/<int:stat_id>/elimina", methods=["POST"])
def pg_elimina_statistica(pg_id, stat_id):
    db.delete_statistica_pg(stat_id)
    flash("Statistica rimossa.")
    return redirect(url_for("pg_dettaglio", pg_id=pg_id))


@app.route("/soggetti/<int:pg_id>/background", methods=["POST"])
def pg_salva_background(pg_id):
    background = request.form.get("background", "").strip()
    db.aggiorna_pg(pg_id, background=background)
    flash("Background salvato.")
    return redirect(url_for("pg_dettaglio", pg_id=pg_id))


@app.route("/soggetti/<int:pg_id>/statistiche/riordina", methods=["POST"])
def pg_riordina_statistiche(pg_id):
    ordine = request.get_json(silent=True) or {}
    for i, stat_id in enumerate(ordine.get("ids", [])):
        db.aggiorna_posizione_statistica(int(stat_id), i)
    return {"ok": True}


@app.route("/soggetti/<int:pg_id>/abilita/aggiungi", methods=["POST"])
def pg_aggiungi_abilita(pg_id):
    pg = db.get_pg_by_id(pg_id)
    if pg is None:
        flash("Personaggio non trovato.")
        return redirect(url_for("pg_lista_page"))
    nome = request.form.get("nome", "").strip()
    descrizione = request.form.get("descrizione", "").strip()
    if nome:
        db.aggiungi_abilita_pg(pg_id, nome, descrizione)
        flash(f"Abilità '{nome}' aggiunta.")
    return redirect(url_for("pg_dettaglio", pg_id=pg_id))


@app.route("/soggetti/<int:pg_id>/abilita/<int:abilita_id>/modifica", methods=["POST"])
def pg_modifica_abilita(pg_id, abilita_id):
    nome = request.form.get("nome", "").strip()
    descrizione = request.form.get("descrizione", "").strip()
    if nome:
        db.aggiorna_abilita_pg(abilita_id, nome, descrizione)
        flash(f"Abilità aggiornata.")
    return redirect(url_for("pg_dettaglio", pg_id=pg_id))


@app.route("/soggetti/<int:pg_id>/abilita/<int:abilita_id>/elimina", methods=["POST"])
def pg_elimina_abilita(pg_id, abilita_id):
    db.delete_abilita_pg(abilita_id)
    flash("Abilità rimossa.")
    return redirect(url_for("pg_dettaglio", pg_id=pg_id))


# --- MODALITÀ GIOCATRICE ---

@app.route("/toggle-modalita-giocatrice", methods=["POST"])
def toggle_modalita_giocatrice():
    global modalita_giocatrice_attiva
    if modalita_giocatrice_attiva:
        # per disattivare serve sia il flag di sessione che quello di sessionStorage
        if session.get("sbloccato") and request.form.get("sbloccato_tab") == "1":
            modalita_giocatrice_attiva = False
        else:
            ritorna = urlparse(request.referrer or "/").path or "/"
            return redirect(url_for("sblocca_modalita", next=ritorna))
    else:
        modalita_giocatrice_attiva = True
        session.pop("sbloccato", None)
    return redirect(request.referrer or url_for("home"))


@app.route("/sblocca-modalita", methods=["GET", "POST"])
def sblocca_modalita():
    global modalita_giocatrice_attiva
    destinazione = request.values.get("next") or "/"
    if not destinazione.startswith("/") or destinazione[1:2] in ("/", "\\"):     # solo pagine di qui
        destinazione = "/"

    esito, tentativi = "chiedi", 0
    if request.method == "POST":
        hash_salvato = db.get_password_master()
        if not hash_salvato:
            esito = "senza_password"
        elif check_password_hash(hash_salvato, request.form.get("password", "")):
            esito = "consentito"
            modalita_giocatrice_attiva = False
            session["sbloccato"] = True
            session.pop("tentativi", None)
        else:
            esito = "negato"
            tentativi = session["tentativi"] = session.get("tentativi", 0) + 1
    return render_template("sblocca_modalita.html", next_url=destinazione, esito=esito, tentativi=tentativi,
                           stats=db.get_stats_riepilogo() if esito == "consentito" else None)


# --- AUDIO ---

@app.route("/audio")
def audio_lista():
    categoria_filtro = request.args.get("categoria")
    tracce = db.get_all_tracce_audio(categoria=categoria_filtro)
    categorie = db.get_categorie_audio_esistenti()
    return render_template(
        "audio_lista.html",
        active="audio",
        tracce=tracce,
        categorie=categorie,
        categoria_attiva=categoria_filtro,
    )


@app.route("/audio/nuova", methods=["GET", "POST"])
def audio_nuova():
    if request.method == "POST":
        db.add_traccia_audio(
            nome=request.form["nome"],
            categoria=request.form["categoria"],
            youtube_id=request.form["youtube_id"],
            timestamp_inizio=int(request.form.get("timestamp_inizio") or 0),
            note=request.form.get("note") or None,
            location_id=request.form.get("location_id") or None,
            quest_id=request.form.get("quest_id") or None,
        )
        return redirect(url_for("audio_lista"))

    categorie = db.get_categorie_audio_esistenti()
    locations = db.get_all_locations()
    quest = db.get_all_quest()
    return render_template(
        "audio_form.html",
        categorie=categorie,
        locations=locations,
        quest=quest,
        traccia=None,
    )


@app.route("/audio/<int:traccia_id>/elimina", methods=["POST"])
def audio_elimina(traccia_id):
    db.delete_traccia_audio(traccia_id)
    return redirect(url_for("audio_lista"))


_VARIABILI_PALETTE = {
    "--ink", "--ink-raised", "--ink-line",
    "--bone", "--bone-dim",
    "--gold", "--gold-bright",
    "--rust", "--rust-bright",
    "--verdigris", "--verdigris-bright",
    "--carta", "--inchiostro", "--segnale",
}


def _tema(chiave, nome, campione, **colori):
    return {"chiave": chiave, "nome": nome, "campione": campione,
            "colori": {"--" + c.replace("_", "-"): v for c, v in colori.items()}}


# "terminale" è quello di style.css: sceglierlo vuol dire togliere ogni personalizzazione
TEMI = [
    _tema("terminale", "Terminale", ("#0e1214", "#eef3f5", "#27b4e6")),
    _tema("abisso", "Abisso", ("#061a26", "#e4f4f2", "#5fdcca"),
          ink="#061a26", ink_raised="#0b2937", ink_line="#27505f", bone="#e6f6f4", bone_dim="#96bdc2",
          gold="#5fdcca", gold_bright="#a5f3e4", rust="#7d3a30", rust_bright="#ff8a6b",
          verdigris="#2f7d86", verdigris_bright="#7cc7f0", carta="#e4f4f2", inchiostro="#06222e", segnale="#ff8a6b"),
    _tema("originium", "Originium", ("#101112", "#f4f3ef", "#ffc61a"),
          ink="#101112", ink_raised="#1a1b1d", ink_line="#3c3e43", bone="#f4f3ef", bone_dim="#aaa9a2",
          gold="#ffc61a", gold_bright="#ffdb70", rust="#7a2a20", rust_bright="#ff5f49",
          verdigris="#3f7a5a", verdigris_bright="#7ed6a2", carta="#f4f3ef", inchiostro="#101112", segnale="#ff5a36"),
]


@app.route("/palette/tema", methods=["POST"])
def scegli_tema():
    dati = request.get_json(silent=True)
    tema = next((t for t in TEMI if isinstance(dati, dict) and t["chiave"] == dati.get("tema")), None)
    if tema is None:
        return {"ok": False}, 400
    db.sostituisci_palette(tema["colori"])
    return {"ok": True}


@app.route("/palette", methods=["POST"])
def salva_palette():
    data = request.get_json()
    if not data:
        return {"ok": False}, 400
    variabile = data.get("variabile", "").strip()
    valore = data.get("valore", "").strip()
    if variabile not in _VARIABILI_PALETTE:
        return {"ok": False}, 400
    db.set_palette_colore(variabile, valore)
    return {"ok": True}


class _SenzaLetture(logging.Filter):
    """Regia e live rileggono lo stato di continuo: nel terminale coprirebbero tutto."""

    def filter(self, record):
        messaggio = record.getMessage()
        return not ("/stato HTTP" in messaggio and '" 200' in messaggio)


if __name__ == "__main__":
    logging.getLogger("werkzeug").addFilter(_SenzaLetture())
    app.run(debug=True, port=5000)
