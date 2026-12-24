"""Conduci la sessione dal PC, senza i ritardi del sito online.

    python3 sessione_locale.py                 copia la campagna e parte
    python3 sessione_locale.py --senza-copia   riparte dalla copia che c'è già

Copione, vista live, musica e immagini girano da questo PC. Gli indizi che
sblocchi arrivano da soli sul sito online, dove la giocatrice ha la sua lavagna
(vedi sincronia.py). Serve il DATABASE_URL del database online nel file .env.
"""
import errno
import os
import signal
import socket
import sqlite3
import sys
import time
from urllib.parse import quote

from dotenv import dotenv_values

QUI = os.path.dirname(os.path.abspath(__file__))
CARTELLA = os.path.join(QUI, "sessione_locale_dati")
COPIA = os.path.join(CARTELLA, "campagna.db")

# Ciò che si può fare durante la sessione. Tutto il resto (copioni, schede,
# tracce, nodi...) si modifica sul sito online: qui andrebbe perso alla copia
# successiva, senza che nessuno se ne accorga.
ROTTE_DI_GIOCO = {
    "sblocca_modalita", "toggle_modalita_giocatrice", "sipario_globale_toggle",
    *(f"indagini.indagini_{n}" for n in (
        "attiva_cronologia", "avanza_scena", "elimina_cronologia", "lista_esamina",
        "modifica_lavagna", "orologio", "reset", "rinomina_cronologia", "sblocca_nodo",
        "sipario", "spunti", "stato_lavagna", "tempo", "toggle_punto_extra")),
}
# Pagine che si aprono in sola lettura anche se il loro indirizzo non salva niente
PAGINE_DI_MODIFICA = {"indagini.indagini_editor"}
AVVISO_SOLA_LETTURA = ("Stai conducendo dal PC: qui questa modifica andrebbe persa. "
                       "Falla sul sito online, vale dalla prossima copia.")


def installa(app, sincronia):
    """Adatta l'app alla sessione dal PC."""
    from auth import richiedi_master, vista_ristretta
    from blueprints import indagini
    from flask import abort, flash, jsonify, redirect, request, Response, url_for
    from urllib.parse import urlparse

    app.extensions["sessione_locale"] = sincronia
    indagini._CACHE_POLLING_TTL_S = 0

    def _sola_lettura():
        regola = request.url_rule
        return bool(regola and request.endpoint not in ROTTE_DI_GIOCO
                    and ("POST" in regola.methods or request.endpoint in PAGINE_DI_MODIFICA))

    @app.before_request
    def _blocca_modifiche():
        if request.method not in ("POST", "PUT", "PATCH", "DELETE") or not _sola_lettura():
            return None
        if request.is_json or request.accept_mimetypes.best == "application/json" \
                or request.headers.get("X-Requested-With"):
            return jsonify({"ok": False, "error": AVVISO_SOLA_LETTURA, "errore": AVVISO_SOLA_LETTURA}), 409
        flash(AVVISO_SOLA_LETTURA)
        return redirect(urlparse(request.referrer or "").path or url_for("home"))

    @app.context_processor
    def _contesto():
        master = not vista_ristretta()
        return {"sessione_locale": master,
                "sola_lettura": master and _sola_lettura() and AVVISO_SOLA_LETTURA,
                "url_registro": (sincronia.url_registro or "").rstrip("/"),
                "poll_player_ms": 400, "poll_live_ms": 700}

    @app.route("/sessione-locale/stato")
    @richiedi_master
    def sessione_locale_stato():
        return jsonify(sincronia.stato())

    @app.route("/sessione-locale/suoni/<path:file>")
    @richiedi_master
    def sessione_locale_suono(file):
        import mimetypes
        conn = sqlite3.connect(sincronia.percorso)
        riga = conn.execute("SELECT file, data FROM _suoni WHERE file = ?", (file,)).fetchone()
        conn.close()
        if not riga or riga[1] is None:
            abort(404)
        mime = mimetypes.guess_type(riga[0])[0] or ""
        risposta = Response(riga[1], mimetype=mime if mime.startswith("audio/") else "application/octet-stream")
        risposta.headers["X-Content-Type-Options"] = "nosniff"
        return risposta.make_conditional(request, accept_ranges=True, complete_length=len(riga[1]))


def suoni(percorso):
    """La soundboard, nel formato di /audio/bucket-files."""
    conn = sqlite3.connect(percorso)
    righe = conn.execute("SELECT nome, file, url, data IS NOT NULL FROM _suoni ORDER BY nome").fetchall()
    conn.close()
    # L'indirizzo usa il nome del file: la soundboard lo ricorda nel browser, e
    # deve portare allo stesso suono anche dopo una nuova copia
    return [{"name": nome, "file": file,
             "url": f"/sessione-locale/suoni/{quote(file)}" if scaricato else url}
            for nome, file, url, scaricato in righe]


def _motivo(e):
    if getattr(e, "errno", None) == errno.ENOSPC or "disk is full" in str(e):
        return "il disco del PC è pieno"
    return f"{type(e).__name__}: {str(e).strip()}"


def _avviso_sito(conf):
    if (conf.get("REGISTRO_URL") or "").strip():
        return None
    return ("ATTENZIONE: nel file .env manca l'indirizzo del sito online. Mentre giocate dal PC il sito può\n"
            "addormentarsi, e la giocatrice aspetterebbe circa un minuto per aprire la lavagna. Manca anche\n"
            "il collegamento «Apri online». Aggiungi questa riga, con il tuo indirizzo:\n"
            "REGISTRO_URL=https://...")


def _conserva_copia(s):
    tenuta = os.path.join(CARTELLA, f"non-inviata-{time.strftime('%Y%m%d-%H%M%S')}.db")
    da, a = s.apri_copia(COPIA), None
    try:
        a = sqlite3.connect(tenuta)
        da.backup(a)
        a.close()
    except Exception:
        if a is not None:
            a.close()
        s._togli_file(tenuta)  # a metà sembrerebbe buona
        raise
    finally:
        da.close()
    print(f"Ho conservato la partita del PC in {tenuta}")


def _prepara_copia(sincronia, senza_copia, conf):
    """Prima manda ciò che era rimasto indietro, poi rifà la copia. Se qualcosa
    non riesce si gioca con la copia che c'è: finché non è tutto online, o
    messo da parte, non va sostituita."""
    import sincronia as s
    with open(os.path.join(QUI, "schema.sql"), encoding="utf-8") as f:
        schema = f.read()
    esiste = os.path.exists(COPIA)
    if esiste:
        try:
            s.allinea_copia(COPIA, schema)
            sincronia.invia(finale=True)
        except s.NonRaggiungibile as e:
            print(f"Il database online non risponde ({e}).")
            print("Parto dalla copia già sul PC: ciò che sblocchi partirà appena torna.")
            return
        except Exception as e:  # noqa: BLE001 - un errore qui non deve impedire di giocare
            print(f"Non riesco a mandare online ciò che era rimasto sul PC ({_motivo(e)}).")
            print("Parto dalla copia già sul PC, senza rifarla: non si perde niente, ma le modifiche fatte\n"
                  "online dopo quella copia qui non ci sono.")
            return
        if senza_copia:
            return
        # La copia nuova sostituisce questa: ciò che online non è entrato si conserva
        try:
            if sincronia.da_conservare():
                _conserva_copia(s)
        except Exception as e:  # noqa: BLE001
            print(f"Non riesco a mettere da parte la partita del PC ({_motivo(e)}).")
            print("Parto dalla copia già sul PC, senza rifarla.")
            return
    elif senza_copia:
        sys.exit("Non c'è ancora nessuna copia: avvia senza --senza-copia.")
    print("Copio la campagna sul PC…", flush=True)
    online = None
    try:
        online = sincronia.connetti()
        if hasattr(online, "set_session"):
            # Un'unica fotografia coerente, in sola lettura
            online.set_session(isolation_level="REPEATABLE READ", readonly=True)
        s.copia_campagna(online, COPIA, schema)
        sincronia.dimentica()
        # Da qui la copia nuova è già al suo posto
        try:
            online.rollback()
            n = s.copia_suoni(online, COPIA, conf.get("SUPABASE_URL"), conf.get("SUPABASE_BUCKET") or "SFX")
            print(f"Copia pronta ({os.path.getsize(COPIA) / 1048576:.0f} MB, {n} effetti sonori).")
            if not conf.get("SUPABASE_URL"):
                print("Senza SUPABASE_URL nel file .env la soundboard resta vuota.")
        except Exception as e:  # noqa: BLE001 - la soundboard non deve impedire di giocare
            print(f"Copia pronta, ma senza effetti della soundboard ({e}).")
    except Exception as e:  # noqa: BLE001 - se una copia c'è, si gioca con quella
        if not esiste:
            sys.exit(f"Copia non riuscita, e non c'è ancora una copia precedente sul PC: {_motivo(e)}")
        print(f"Copia non riuscita ({_motivo(e)}).")
        print("Parto dalla copia già sul PC: le modifiche fatte online dopo quella copia qui non ci sono.")
    finally:
        if online is not None:
            online.close()


def main(argomenti=None, porta=5000):
    argomenti = sys.argv[1:] if argomenti is None else argomenti
    if set(argomenti) - {"--senza-copia"}:
        sys.exit(__doc__)
    conf = {**dotenv_values(os.path.join(QUI, ".env")), **os.environ}
    url_online = conf.get("DATABASE_URL")
    if not url_online:
        sys.exit("Manca DATABASE_URL nel file .env: è il collegamento al database online.")

    # Prima la porta: un secondo avvio per sbaglio non deve toccare la copia in uso
    presa = socket.socket()
    presa.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        presa.bind(("127.0.0.1", porta))
    except OSError:
        sys.exit(f"La porta {porta} è occupata: il Registro è già aperto in un altro terminale?")
    presa.listen(64)

    # Da qui in poi l'app vede solo la copia (db legge le variabili all'import)
    os.environ.update(DATABASE_URL="", SQLITE_PATH=COPIA, STORAGE_MODE="db")
    os.environ.pop("RENDER", None)
    os.makedirs(CARTELLA, mode=0o700, exist_ok=True)  # contiene l'intera campagna

    import logging
    import sincronia as s
    sincronia = s.Sincronia(COPIA, lambda: s.connetti_postgres(url_online), conf.get("REGISTRO_URL"))
    _prepara_copia(sincronia, "--senza-copia" in argomenti, conf)

    import app as registro
    from werkzeug.serving import make_server
    installa(registro.app, sincronia)
    logging.getLogger("werkzeug").setLevel(logging.ERROR)
    server = make_server("127.0.0.1", porta, registro.app, threaded=True, fd=presa.fileno())

    segnali = [getattr(signal, n) for n in ("SIGINT", "SIGTERM", "SIGHUP") if hasattr(signal, n)]

    def _basta(*_):
        # Chiudendo il terminale ne arrivano due: il secondo non deve
        # interrompere l'invio finale (che ha comunque un tempo massimo)
        for segnale in segnali:
            signal.signal(segnale, signal.SIG_IGN)
        raise KeyboardInterrupt

    for segnale in segnali:
        signal.signal(segnale, _basta)
    sincronia.avvia()
    print(f"\nSessione dal PC: http://127.0.0.1:{porta}\n"
          "Gli indizi che sblocchi arrivano da soli sulla lavagna online.\n"
          "A fine sessione premi Ctrl+C e aspetta il messaggio di chiusura.\n", flush=True)
    avviso = _avviso_sito(conf)
    if avviso:
        print(avviso + "\n", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    server.server_close()
    s.di("\nMando online quello che resta…")
    try:
        sincronia.chiudi()
        s.di("Finito, tranne ciò che è segnalato qui sopra." if sincronia.non_inviate
             else "Tutto online. Puoi chiudere.")
    except s.NonRaggiungibile:
        s.di("Il database online non risponde. Non hai perso niente: è tutto nella copia sul PC,\n"
              "e partirà da solo al prossimo avvio di sessione_locale.py.")
    except Exception as e:  # noqa: BLE001
        s.di(f"L'ultimo invio non è riuscito ({_motivo(e)}). Non hai perso niente: è tutto nella copia\n"
             "sul PC, e si riprova al prossimo avvio di sessione_locale.py.")


if __name__ == "__main__":
    main()
