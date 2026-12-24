"""Collegamento tra la copia della campagna sul PC e il database online.

Lo usa solo `sessione_locale.py`: il master conduce dal PC, senza ritardi, su
una copia SQLite; la giocatrice guarda lo stream e tiene aperta la sua lavagna
sul sito online. Tra i due passa il minimo:

- PC -> online, subito: indizi scoperti, partita attiva e scena.
- PC -> online, a fine sessione: orologio, alba, spunti, liste.
- online -> PC: la lavagna. Comanda sempre quella online: anche le modifiche
  del master passano prima da lì, così non serve fondere due versioni.

La sua lavagna deve restare sempre usabile, quindi online non arrivano mai il
sipario chiuso (coprirebbe la pagina) né una scena "solo GIF" (la spegne). La
scena dietro a un sipario chiuso aspetta che il sipario si apra.

L'invio confronta tre cose: lo stato del PC, l'ultimo confermato (salvato nella
copia stessa) e quello che c'è online adesso. Se cade la rete o si chiude il
programma non si perde niente; se un valore è cambiato da entrambe le parti
resta quello online, con un avviso. Qui non si cambia mai lo schema del
database online e non se ne cancella mai una riga.
"""
import datetime
import json
import os
import select
import shutil
import sqlite3
import threading
import time
import urllib.parse
import urllib.request
from contextlib import contextmanager

import psycopg2
import psycopg2.extensions

# In ordine di dipendenza; le tabelle che online non esistono si saltano
TABELLE = [
    "fazioni", "locations", "npc", "quest", "quest_locations", "quest_npc", "eventi",
    "note_master", "pg_stato", "fatti_accertati", "tracce_audio", "tag_audio",
    "traccia_audio_tag", "audio_caricati", "sessioni_copioni", "impostazioni_globali",
    "impostazioni_sicurezza", "palette_personalizzata", "indagini", "nodi_indagine",
    "collegamenti_nodi", "cronologie_indagine", "stato_nodi_cronologia",
    "scene_indagine", "sfondi_location",
]

CAMPI_FINALI = ("punti_extra_esaminati", "liste_mostrate", "lavagna_aperta",
                "orologio_offset", "alba_attiva", "alba_tacche", "spunti")
_NOMI = {"scena_corrente": "la scena", "orologio_offset": "l'orologio", "alba_tacche": "il conto dell'alba"}
_BOOLEANI = {"attiva", "sipario_aperto", "lavagna_aperta", "alba_attiva"}

_SCHEMA_SINCRONIA = """
CREATE TABLE IF NOT EXISTS _sincronia (
    locale_id INTEGER PRIMARY KEY,
    online_id INTEGER NOT NULL,
    confermato TEXT NOT NULL,       -- JSON: vedi _confermato()
    in_volo TEXT NOT NULL,          -- JSON: valori partiti e non ancora confermati
    lavagna_vista INTEGER NOT NULL  -- versione online della lavagna già ripresa
);
CREATE TABLE IF NOT EXISTS _attive (
    indagine_id INTEGER PRIMARY KEY,
    locale_id INTEGER,              -- partita attiva sul PC già tenuta in conto
    online_id INTEGER,              -- partita attiva online, per quel che sappiamo
    in_volo TEXT
);
CREATE TABLE IF NOT EXISTS _suoni (file TEXT PRIMARY KEY, nome TEXT, url TEXT, data BLOB);
"""


class NonRaggiungibile(Exception):
    """Il database online non risponde."""


def di(testo):
    try:
        print(testo, flush=True)
    except OSError:
        pass  # terminale già chiuso: l'invio va fatto lo stesso


# --- Connessione online ------------------------------------------------------

_attesa_max_s = 6.0


def _attendi(conn):
    """Attesa di psycopg2 con un limite: senza, un server che smette di
    rispondere a connessione aperta terrebbe fermo il chiamante per minuti."""
    while True:
        stato = conn.poll()
        if stato == psycopg2.extensions.POLL_OK:
            return
        fd = [conn.fileno()]
        if stato == psycopg2.extensions.POLL_READ:
            pronti = select.select(fd, [], [], _attesa_max_s)[0]
        else:
            pronti = select.select([], fd, [], _attesa_max_s)[1]
        if not pronti:
            raise psycopg2.OperationalError("il database online non risponde")


def connetti_postgres(url):
    psycopg2.extensions.set_wait_callback(_attendi)
    try:
        return psycopg2.connect(url, connect_timeout=5, keepalives=1, keepalives_idle=5,
                                keepalives_interval=2, keepalives_count=3)
    except psycopg2.Error as e:
        # Con un indirizzo scritto male il messaggio può contenere la password
        if isinstance(e, psycopg2.ProgrammingError) or "@" in str(e) or "://" in str(e):
            raise psycopg2.OperationalError(
                "DATABASE_URL non è scritto bene: i caratteri speciali della password vanno"
                " codificati, per esempio @ diventa %40") from None
        raise


# --- Copia della campagna ----------------------------------------------------

def apri_copia(percorso):
    """Connessione alla copia senza conversioni di tipo (il resto dell'app usa
    db.get_connection)."""
    conn = sqlite3.connect(percorso, timeout=10)
    conn.row_factory = sqlite3.Row
    return conn


def allinea_copia(percorso, schema):
    """Aggiunge alla copia fatta con una versione precedente dell'app le colonne
    nuove. Le tabelle della sincronia non si toccano: ricrearle vuote farebbe
    sembrare nuova ogni partita."""
    import db  # legge le variabili d'ambiente all'import: a questo punto ci sono
    conn = apri_copia(percorso)
    try:
        db._allinea_colonne_sqlite(conn, schema)
    finally:
        conn.close()


def _per_sqlite(v):
    if isinstance(v, memoryview):
        return bytes(v)
    if isinstance(v, (dict, list)):
        return json.dumps(v, ensure_ascii=False)
    if isinstance(v, datetime.datetime):
        return v.isoformat(sep=" ")
    if isinstance(v, bool):
        return int(v)
    return v


def _leggi_tabella(online, tabella):
    """(colonne, righe), o None se la tabella online non c'è."""
    cur = online.cursor()
    try:
        cur.execute("SELECT 1 FROM information_schema.tables"
                    " WHERE table_schema = 'public' AND table_name = %s", (tabella,))
        if not cur.fetchone():
            return None
        cur.execute(f"SELECT * FROM {tabella}")
        return [d[0] for d in cur.description], cur.fetchall()
    finally:
        cur.close()


def copia_campagna(online, destinazione, schema, leggi_tabella=_leggi_tabella):
    """Copia tutte le tabelle in un file nuovo e lo mette al posto di
    `destinazione` solo se è completo. Online legge soltanto."""
    global _attesa_max_s
    nuovo = destinazione + ".nuovo"
    _togli_file(nuovo)
    prima, colonne_partite = _stato_non_replicato(destinazione), set()
    locale = apri_copia(nuovo)
    attesa, _attesa_max_s = _attesa_max_s, 60.0  # le immagini sono qualche MB per volta
    try:
        locale.executescript(schema)
        locale.executescript(_SCHEMA_SINCRONIA)
        for tabella in TABELLE:
            letta = leggi_tabella(online, tabella)
            if not letta:
                continue
            colonne, righe = letta
            if tabella == "cronologie_indagine":
                colonne_partite = set(colonne)
            note = {r["name"] for r in locale.execute(f"PRAGMA table_info({tabella})")}
            indici = [i for i, c in enumerate(colonne) if c in note]
            locale.executemany(
                f"INSERT INTO {tabella} ({', '.join(colonne[i] for i in indici)})"
                f" VALUES ({', '.join('?' * len(indici))})",
                [[_per_sqlite(r[i]) for i in indici] for r in righe])
        rotti = locale.execute("PRAGMA foreign_key_check").fetchall()
        if rotti:
            print(f"Nota: {len(rotti)} collegamenti a schede che non esistono più, già così online.")
        esistono = {r["id"] for r in locale.execute("SELECT id FROM nodi_indagine")}
        for c in _cronologie(locale):
            conf = _confermato(c)
            vecchio = prima.get(c["id"])
            if vecchio:
                # Scena e sipario veri, che online non arrivano sempre: valgono
                # ancora solo se nel frattempo non si è giocato online
                if (not vecchio["estranea"] and vecchio["scena_online"] == c["scena_corrente"]
                        and set(vecchio["nodi"]) & esistono == set(c["nodi"])):
                    conf["foto"]["scena"] = vecchio["scena"]
                    conf["foto"]["sipario"] = c["sipario_aperto"] and vecchio["sipario"]
                    locale.execute(
                        "UPDATE cronologie_indagine SET scena_corrente = ?, sipario_aperto = ? WHERE id = ?",
                        (vecchio["scena"], int(conf["foto"]["sipario"]), c["id"]))
                # Ciò che il sito online non sa ancora salvare resta sul PC
                for campo in set(CAMPI_FINALI) - colonne_partite:
                    locale.execute(f"UPDATE cronologie_indagine SET {campo} = ? WHERE id = ?",
                                   (vecchio["finali"][campo], c["id"]))
            locale.execute("INSERT INTO _sincronia VALUES (?, ?, ?, '{}', ?)",
                           (c["id"], c["id"], json.dumps(conf), c["lavagna_versione"]))
            if c["attiva"]:
                locale.execute("INSERT OR REPLACE INTO _attive VALUES (?, ?, ?, NULL)",
                               (c["indagine_id"], c["id"], c["id"]))
        locale.commit()
        locale.execute("PRAGMA journal_mode = WAL")
        locale.close()
        if os.path.exists(destinazione):
            # Chiude per bene il file vecchio (con il suo -wal) e lo tiene da parte
            vecchia = apri_copia(destinazione)
            vecchia.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            vecchia.close()
            shutil.copy2(destinazione, destinazione + ".precedente")
        for coda in ("-wal", "-shm"):
            _togli_file(destinazione + coda, soltanto=True)
        os.replace(nuovo, destinazione)
    finally:
        _attesa_max_s = attesa
        locale.close()
        _togli_file(nuovo)


def _togli_file(percorso, soltanto=False):
    for p in [percorso] if soltanto else [percorso + c for c in ("", "-wal", "-shm", "-journal")]:
        if os.path.exists(p):
            os.remove(p)


def _stato_non_replicato(percorso):
    """Dalla copia precedente, ciò che online non c'è: {online_id: {...}}."""
    if not os.path.exists(percorso):
        return {}
    conn = apri_copia(percorso)
    try:
        mappa = {r["locale_id"]: r for r in conn.execute("SELECT * FROM _sincronia")}
        out = {}
        for c in _cronologie(conn):
            if c["id"] in mappa:
                conf = json.loads(mappa[c["id"]]["confermato"])
                out[mappa[c["id"]]["online_id"]] = {
                    "scena": c["scena_corrente"], "sipario": c["sipario_aperto"], "nodi": c["nodi"],
                    "scena_online": conf["base"]["scena_corrente"], "estranea": conf["estranea"],
                    "finali": {k: c[k] for k in CAMPI_FINALI}}
        return out
    except sqlite3.Error:
        return {}
    finally:
        conn.close()


def copia_suoni(online, percorso, supabase_url, bucket):
    """Mette nella copia gli effetti della soundboard. Se non riesce restano
    gli indirizzi online: la soundboard funziona lo stesso."""
    if not supabase_url:
        return 0
    cur = online.cursor()
    cur.execute("SELECT name FROM storage.objects WHERE bucket_id = %s ORDER BY name", (bucket,))
    nomi = [r[0] for r in cur.fetchall()]
    cur.close()
    online.rollback()
    conn = apri_copia(percorso)
    n = 0
    for nome in nomi:
        if os.path.splitext(nome)[1].lower() not in {".mp3", ".ogg", ".wav", ".flac", ".m4a", ".webm"}:
            continue
        url = (f"{supabase_url.rstrip('/')}/storage/v1/object/public/"
               f"{urllib.parse.quote(bucket)}/{urllib.parse.quote(nome)}")
        try:
            with urllib.request.urlopen(url, timeout=15) as risposta:
                data = risposta.read(32 * 1024 * 1024)
        except OSError:
            data = None
        titolo = nome.rsplit(".", 1)[0].replace("-", " ").replace("_", " ").title()
        conn.execute("INSERT OR REPLACE INTO _suoni (nome, file, url, data) VALUES (?, ?, ?, ?)",
                     (titolo, nome, url, data))
        n += data is not None
    conn.commit()
    conn.close()
    return n


# --- Stato delle partite -----------------------------------------------------

def _cronologie(conn):
    """Le partite della copia, ognuna con i suoi indizi scoperti."""
    scoperti = {}
    for r in conn.execute("SELECT cronologia_id, nodo_id FROM stato_nodi_cronologia"
                          " WHERE scoperto = 1 ORDER BY nodo_id"):
        scoperti.setdefault(r["cronologia_id"], []).append(r["nodo_id"])
    out = []
    for r in conn.execute("SELECT * FROM cronologie_indagine ORDER BY id"):
        c = dict(r)
        for campo in _BOOLEANI:
            c[campo] = bool(c[campo])
        c["nodi"] = scoperti.get(c["id"], [])
        out.append(c)
    return out


def _foto(c):
    return {"nome": c["nome"], "attiva": c["attiva"], "nodi": c["nodi"],
            "scena": c["scena_corrente"], "sipario": c["sipario_aperto"]}


def _valori(c):
    return {k: c.get(k) for k in ("nome", "scena_corrente", *CAMPI_FINALI)}


def _confermato(c):
    """Lo stato salvato in _sincronia per una partita:
    - foto: com'era sul PC all'ultimo invio (per sapere se c'è da mandare);
    - visto: i valori del PC già tenuti in conto, campo per campo;
    - base: i valori online che conosciamo (se cambiano, è stato qualcun altro);
    - estranea: la scena online l'ha cambiata qualcun altro;
    - sparita: la partita online non c'è più."""
    return {"foto": _foto(c), "visto": _valori(c), "base": _valori(c),
            "estranea": False, "sparita": False}


class _Scene:
    """Quali scene si possono mostrare online senza spegnere la lavagna."""

    def __init__(self, conn):
        self.di_nodo, self.prima = {}, {}
        for r in conn.execute("SELECT id, indagine_id, numero_nodo FROM nodi_indagine"):
            scena = r["numero_nodo"] // 10
            self.di_nodo[r["id"]] = scena
            self.prima[r["indagine_id"]] = min(scena, self.prima.get(r["indagine_id"], scena))
        self.solo_gif = {(r["indagine_id"], r["numero_scena"]) for r in conn.execute(
            "SELECT indagine_id, numero_scena FROM scene_indagine WHERE solo_gif = 1")}

    def spenta(self, indagine_id, scena):
        # Scena 0 = partita appena nata: l'app mostra la prima
        effettiva = scena if scena and scena > 0 else self.prima.get(indagine_id, 0)
        return (indagine_id, effettiva) in self.solo_gif

    def mostrabile(self, c):
        """La scena del PC può arrivare online: è già sotto gli occhi di tutti
        (dietro al sipario chiuso sarebbe un'anticipazione)."""
        return c["sipario_aperto"] and not self.spenta(c["indagine_id"], c["scena_corrente"])

    def correzioni(self, c, scena_online, sipario_online):
        """Cosa cambiare online perché la lavagna di lei resti usabile."""
        if not c["attiva"]:
            return {}
        gia_viste = [s for s in (self.di_nodo.get(n) for n in c["nodi"])
                     if s is not None and not self.spenta(c["indagine_id"], s)]
        sicura = max(gia_viste, default=None)
        out, scena = {}, scena_online
        apre = not sipario_online and (self.mostrabile(c) or sicura is not None)
        if apre:
            out["sipario_aperto"] = True
        if sicura is not None and (self.spenta(c["indagine_id"], scena_online)
                                   or (apre and not self.mostrabile(c))):
            scena = sicura
        if scena != scena_online:
            out["scena_corrente"] = scena
        return out


def _di_rete(e):
    """Vero se l'errore è di collegamento, e quindi ha senso riprovare."""
    return isinstance(e, (psycopg2.OperationalError, psycopg2.InterfaceError,
                          sqlite3.OperationalError, OSError))


class Sincronia:
    """Tiene allineati la copia (`percorso`) e il database online. `connetti()`
    apre una connessione online. Un solo lucchetto per tutto ciò che parla con
    l'online o riscrive la lavagna: i click del master non lo toccano mai."""

    def __init__(self, percorso, connetti, url_registro=None):
        self.percorso = percorso
        self.connetti = connetti
        self.url_registro = url_registro
        self._lucchetto = threading.RLock()
        self._conn = None
        self._colonne = None
        self._ferma = threading.Event()
        self._thread = None
        self._da_sistemare = set()   # partite da rimandare anche se sul PC non è cambiato niente
        self._rifiutate = {}         # partita -> quando riprovare
        self._giocate = set()        # indagini usate in questa sessione
        self._condizioni = []        # avvisi che valgono finché dura il problema
        self.raggiungibile = None
        self.non_inviate = False     # qualcosa è rimasto (o resterà) solo sul PC
        self.avvisi = []

    def dimentica(self):
        """Dopo una copia nuova le partite hanno altri numeri: si riparte puliti."""
        self._da_sistemare, self._rifiutate, self._giocate = set(), {}, set()
        self._condizioni, self.avvisi, self.non_inviate = [], [], False

    # --- Transazione online ---
    @contextmanager
    def _online(self):
        try:
            if self._conn is None:
                self._conn = self.connetti()
            cur = self._conn.cursor()
            if isinstance(self._conn, psycopg2.extensions.connection):
                cur.execute("SET LOCAL statement_timeout = 5000; SET LOCAL lock_timeout = 3000")
            else:
                cur.execute("BEGIN")
            yield cur
            self._conn.commit()
            cur.close()
            self.raggiungibile = True
        except (psycopg2.Error, sqlite3.Error, OSError) as e:
            self._chiudi_online()
            self.raggiungibile = False
            raise NonRaggiungibile(str(e).strip()) from e
        except BaseException:
            self._chiudi_online()
            raise

    def _chiudi_online(self):
        conn, self._conn = self._conn, None
        if conn is not None:
            try:
                conn.close()
            except Exception:  # noqa: BLE001 - connessione già rotta
                pass

    def _isolata(self, cur, nome, fai):
        """Esegue `fai()` per una partita sola: se il database la rifiuta le
        altre partono lo stesso. Ritorna None se rifiutata."""
        cur.execute("SAVEPOINT partita")
        try:
            esito = fai()
        except (psycopg2.Error, sqlite3.Error) as e:
            if _di_rete(e):
                raise
            cur.execute("ROLLBACK TO SAVEPOINT partita")
            self.non_inviate = True
            self._avvisa(f"«{nome}» non è stata accettata dal sito online ({str(e).strip().splitlines()[0]}).")
            return None
        cur.execute("RELEASE SAVEPOINT partita")
        return esito

    def _colonne_online(self, cur):
        """Il sito online può avere una versione dell'app più vecchia: si
        scrivono solo le colonne che ha già."""
        if self._colonne is None:
            cur.execute("SELECT * FROM cronologie_indagine WHERE 1 = 0")
            self._colonne = {d[0] for d in cur.description}
        return self._colonne

    # --- PC -> online ---
    @staticmethod
    def _leggi_mappa(conn):
        mappa = {r["locale_id"]: dict(r, confermato=json.loads(r["confermato"]), in_volo=json.loads(r["in_volo"]))
                 for r in conn.execute("SELECT * FROM _sincronia")}
        # Una copia di una versione precedente non conosce i campi nuovi della
        # partita: partono dal valore di adesso. Va scritto subito, una volta
        # sola: ricalcolato a ogni lettura, il campo sembrerebbe sempre già
        # inviato e le modifiche fatte in sessione non partirebbero mai.
        campi = ("nome", "scena_corrente", *CAMPI_FINALI)
        incomplete = {i for i, r in mappa.items()
                      if any(k not in r["confermato"][parte] for parte in ("visto", "base") for k in campi)}
        if incomplete:
            for c in _cronologie(conn):
                if c["id"] not in incomplete:
                    continue
                conf, adesso = mappa[c["id"]]["confermato"], {k: c[k] for k in campi if k in c}
                for parte in ("visto", "base"):
                    conf[parte] = {**adesso, **conf[parte]}
                conn.execute("UPDATE _sincronia SET confermato = ? WHERE locale_id = ?",
                             (json.dumps(conf), c["id"]))
            conn.commit()
        return mappa

    def _da_mandare(self, conn, mappa, finale):
        adesso, out = time.monotonic(), []
        for c in _cronologie(conn):
            riga = mappa.get(c["id"])
            if riga:
                conf = riga["confermato"]
                if conf["sparita"]:
                    continue
                if (conf["foto"] == _foto(c) and not riga["in_volo"] and c["id"] not in self._da_sistemare
                        and not (finale and any(conf["visto"][k] != c[k] for k in CAMPI_FINALI))):
                    continue
            if finale or self._rifiutate.get(c["id"], 0) <= adesso:
                out.append(c)
        return out

    @staticmethod
    def _attive_da_mandare(conn):
        """{indagine: (partita attiva sul PC, riga di _attive)} dove differiscono."""
        ora = {r["indagine_id"]: r["id"] for r in conn.execute(
            "SELECT id, indagine_id FROM cronologie_indagine WHERE attiva = 1 ORDER BY id")}
        note = {r["indagine_id"]: dict(r) for r in conn.execute("SELECT * FROM _attive")}
        vuota = {"locale_id": None, "online_id": None, "in_volo": None}
        return {i: (ora.get(i), note.get(i, vuota)) for i in {*ora, *note}
                if ora.get(i) != note.get(i, vuota)["locale_id"] or note.get(i, vuota)["in_volo"]}

    def invia(self, finale=False):
        """Manda online ciò che è cambiato, in una transazione sola. Ritorna
        True se c'era qualcosa. Solleva NonRaggiungibile."""
        with self._lucchetto:
            conn = apri_copia(self.percorso)
            try:
                mappa = self._leggi_mappa(conn)
                cambiate = self._da_mandare(conn, mappa, finale)
                attive = self._attive_da_mandare(conn)
                vive = {r["id"] for r in conn.execute("SELECT id FROM cronologie_indagine")}
                tolte = [i for i in mappa if i not in vive]
                if not cambiate and not attive and not tolte:
                    return False
                scene = _Scene(conn)
                partite, accese = [], []
                with self._online() as cur:
                    for c in cambiate:
                        esito = self._isolata(cur, c["nome"], lambda c=c: self._manda(
                            cur, c, mappa.get(c["id"]), scene, finale))
                        if esito is None:
                            self._rifiutate[c["id"]] = time.monotonic() + 60
                            continue
                        partite.append(esito)
                        mappa[c["id"]] = esito[1]
                        if c["attiva"]:
                            self._giocate.add(c["indagine_id"])
                    for indagine_id, (locale_id, nota) in attive.items():
                        riga = mappa.get(locale_id)
                        if locale_id is not None and not riga:
                            continue  # rifiutata: non c'è niente da accendere
                        esito = self._isolata(cur, "la partita attiva", lambda i=indagine_id, r=riga, n=nota:
                                              self._accendi(cur, i, r, n))
                        if esito:
                            accese.append(esito)
                    # Prima della conferma online si annota cosa sta per
                    # partire: se la risposta si perde, al prossimo giro questi
                    # valori si riconoscono come nostri.
                    self._annota(conn, [p[0] for p in partite], [a[0] for a in accese])
                self._annota(conn, [p[1] for p in partite], [a[1] for a in accese], tolte)
                self._da_sistemare -= {c["id"] for c in cambiate}
                return True
            finally:
                conn.close()

    def da_conservare(self):
        """Vero se la copia contiene qualcosa che online non arriverà. Le partite
        eliminate online possono essere state scoperte in un avvio precedente:
        `non_inviate` da solo non lo ricorda."""
        if self.non_inviate:
            return True
        conn = apri_copia(self.percorso)
        try:
            mappa = self._leggi_mappa(conn)
            return any(c["id"] in mappa and mappa[c["id"]]["confermato"]["sparita"] for c in _cronologie(conn))
        finally:
            conn.close()

    @staticmethod
    def _annota(conn, partite, accese, tolte=()):
        conn.executemany("DELETE FROM _sincronia WHERE locale_id = ?", [(i,) for i in tolte])
        for p in partite:
            conn.execute(
                "INSERT INTO _sincronia VALUES (?, ?, ?, ?, ?) ON CONFLICT (locale_id) DO UPDATE"
                " SET online_id = excluded.online_id, confermato = excluded.confermato,"
                " in_volo = excluded.in_volo, lavagna_vista = excluded.lavagna_vista",
                (p["locale_id"], p["online_id"], json.dumps(p["confermato"]), json.dumps(p["in_volo"]),
                 p["lavagna_vista"]))
        conn.executemany("INSERT OR REPLACE INTO _attive VALUES (?, ?, ?, ?)", accese)
        conn.commit()

    def _manda(self, cur, c, riga, scene, finale):
        """Allinea una partita online. Ritorna la riga di _sincronia da salvare
        prima della conferma e quella da salvare dopo."""
        volo = riga["in_volo"] if riga else {}
        attuale = self._riga_online(cur, riga["online_id"]) if riga else None
        creata = False
        if attuale is None:
            manca = "la partita" if riga and not volo.get("creata") else None
            if not manca:
                cur.execute("SELECT 1 FROM indagini WHERE id = %s", (c["indagine_id"],))
                manca = None if cur.fetchone() else "l'indagine"
            if manca:
                self.non_inviate = True
                self._avvisa(f"«{c['nome']}»: {manca} è stata eliminata sul sito online, quindi questi indizi"
                             " non arrivano sulla sua lavagna.")
                sparita = {"locale_id": c["id"], "online_id": 0, "in_volo": {}, "lavagna_vista": 0,
                           "confermato": {**_confermato(c), "sparita": True}}
                return sparita, sparita
            attuale, creata, volo = self._crea_online(cur, c), True, {}
            riga = {"online_id": attuale["id"], "lavagna_vista": -1,
                    "confermato": {**_confermato(attuale | {"nodi": []}), "foto": None}}
        conf, online_id = riga["confermato"], riga["online_id"]

        # Gli indizi si aggiungono e basta. Un nodo eliminato online dopo la
        # copia si salta, invece di bloccare tutti gli altri.
        for nodo_id in sorted(set(c["nodi"]) - set((conf["foto"] or {}).get("nodi", []))):
            cur.execute(
                """INSERT INTO stato_nodi_cronologia (cronologia_id, nodo_id, scoperto, sbloccato_manualmente)
                   SELECT %s, id, TRUE, TRUE FROM nodi_indagine WHERE id = %s
                   ON CONFLICT (cronologia_id, nodo_id) DO UPDATE SET scoperto = TRUE""",
                (online_id, nodo_id))

        colonne = self._colonne_online(cur)
        visto, base, nuovi, estranea = dict(conf["visto"]), dict(conf["base"]), {}, conf["estranea"]
        # Se la conferma si perde, un valore cambiato da altri deve sembrarlo
        # ancora al prossimo giro: qui la base avanza solo per i nostri.
        base_prima = dict(conf["base"])
        for campo in ("nome", "scena_corrente", *(CAMPI_FINALI if finale else ())):
            if campo not in colonne:
                continue
            ora, nostro = attuale[campo], campo in volo and attuale[campo] == volo[campo]
            estraneo = ora != base[campo] and not nostro
            base[campo] = ora
            if not estraneo:
                base_prima[campo] = ora
            if campo == "scena_corrente":
                estranea = estranea or estraneo
                if not scene.mostrabile(c):
                    continue  # partirà quando il PC la mostra
            if c[campo] != ora and (c[campo] != visto[campo] or nostro):
                if estraneo:
                    self._avvisa(f"«{c['nome']}»: {_NOMI.get(campo, campo)} è stato cambiato anche online,"
                                 " resta quello online.")
                else:
                    nuovi[campo] = c[campo]
                    estranea = estranea and campo != "scena_corrente"
            visto[campo] = c[campo]
        corrette = scene.correzioni(c, nuovi.get("scena_corrente", attuale["scena_corrente"]),
                                    attuale["sipario_aperto"])
        if "scena_corrente" in corrette:
            visto["scena_corrente"] = None  # la prossima scena mostrata sul PC parte comunque
        nuovi.update(corrette)
        if nuovi:
            cur.execute(f"UPDATE cronologie_indagine SET {', '.join(k + ' = %s' for k in nuovi)} WHERE id = %s",
                        (*nuovi.values(), online_id))

        comune = {"locale_id": c["id"], "online_id": online_id, "lavagna_vista": riga["lavagna_vista"]}
        prima = {**comune, "in_volo": {**nuovi, "creata": creata}, "confermato": {**conf, "base": base_prima}}
        dopo = {**comune, "in_volo": {}, "confermato": {
            "foto": _foto(c), "visto": visto, "estranea": estranea, "sparita": False,
            "base": {**base, **{k: v for k, v in nuovi.items() if k in base}}}}
        return prima, dopo

    def _accendi(self, cur, indagine_id, riga, nota):
        """Rende attiva online la partita attiva sul PC (`riga`, None se non ce
        n'è), a meno che nel frattempo online non se ne sia scelta un'altra.
        Ritorna le righe di _attive da salvare prima e dopo la conferma."""
        locale_id = riga["locale_id"] if riga else None
        cur.execute("SELECT id FROM cronologie_indagine WHERE indagine_id = %s AND attiva = TRUE"
                    " ORDER BY id DESC", (indagine_id,))
        trovata = cur.fetchone()
        ora = trovata[0] if trovata else None
        volo = json.loads(nota["in_volo"])["id"] if nota["in_volo"] else nota["online_id"]
        dopo = (indagine_id, locale_id, ora, None)
        if riga and riga["confermato"]["sparita"]:
            return dopo, dopo
        voluta = riga["online_id"] if riga else None
        if voluta == ora:
            return dopo, dopo
        if ora not in (nota["online_id"], volo):
            self._avvisa("Sul sito online è stata scelta un'altra partita dopo la copia: resta quella."
                         " Riavvia il programma per averla anche sul PC.")
            return dopo, dopo
        cur.execute("UPDATE cronologie_indagine SET attiva = FALSE WHERE indagine_id = %s AND attiva = TRUE",
                    (indagine_id,))
        if voluta is not None:
            cur.execute("UPDATE cronologie_indagine SET attiva = TRUE WHERE id = %s", (voluta,))
        return ((indagine_id, nota["locale_id"], ora, json.dumps({"id": voluta})),
                (indagine_id, locale_id, voluta, None))

    def _riga_online(self, cur, online_id):
        cur.execute("SELECT * FROM cronologie_indagine WHERE id = %s FOR UPDATE", (online_id,))
        r = cur.fetchone()
        return dict(zip([d[0] for d in cur.description], r)) if r else None

    def _crea_online(self, cur, c):
        """Partita nata sul PC. L'id online è un altro: potrebbe essercene già
        una con lo stesso numero."""
        cur.execute("INSERT INTO cronologie_indagine (indagine_id, nome, creata_il, attiva)"
                    " VALUES (%s, %s, %s, FALSE) RETURNING id",
                    (c["indagine_id"], c["nome"], str(c["creata_il"])))
        return self._riga_online(cur, cur.fetchone()[0])

    def _avvisa(self, testo):
        if testo not in self.avvisi:
            di(f"ATTENZIONE: {testo}")
            self.avvisi = (self.avvisi + [testo])[-5:]

    # --- online -> PC ---
    def riprendi_lavagne(self):
        """Porta nella copia le lavagne cambiate online (e gli indizi sbloccati
        solo lì). Ritorna quante lavagne sono cambiate. Intanto controlla che
        lei possa davvero usare la sua."""
        with self._lucchetto:
            conn = apri_copia(self.percorso)
            try:
                mappa = self._leggi_mappa(conn)
                righe = [(c, mappa[c["id"]]) for c in _cronologie(conn)
                         if c["attiva"] and c["id"] in mappa and not mappa[c["id"]]["confermato"]["sparita"]]
                if not righe:
                    self._condizioni = []
                    return 0
                ids = [r["online_id"] for _, r in righe]
                segni = ", ".join(["%s"] * len(ids))
                with self._online() as cur:
                    cur.execute("SELECT c.id, c.lavagna, c.lavagna_versione, c.scena_corrente, c.sipario_aperto,"
                                " c.attiva, i.visibile_giocatrice FROM cronologie_indagine c"
                                f" JOIN indagini i ON i.id = c.indagine_id WHERE c.id IN ({segni})", ids)
                    online = {r[0]: r[1:] for r in cur.fetchall()}
                    scoperti = self._scoperti_online(cur, ids)
                n, condizioni, scene = 0, [], _Scene(conn)
                for c, r in righe:
                    if r["online_id"] not in online:
                        self._da_sistemare.add(c["id"])  # eliminata online: l'invio se ne accorge e avvisa
                        continue
                    lavagna, versione, scena, sipario, attiva, visibile = online[r["online_id"]]
                    if versione != r["lavagna_vista"]:
                        self._adotta(conn, c["id"], lavagna, versione)
                        n += 1
                    altri = [i for i in sorted(scoperti[r["online_id"]] - set(c["nodi"])) if i in scene.di_nodo]
                    if altri:
                        self._aggiungi_indizi(conn, c["id"], r["confermato"], altri)
                    if scene.correzioni(c, scena, sipario):
                        self._da_sistemare.add(c["id"])
                    if c["indagine_id"] in self._giocate:
                        if not visibile:
                            condizioni.append("La giocatrice non può aprire questa indagine: rendila visibile"
                                              " sul sito online")
                        elif not attiva:
                            condizioni.append("Sul sito online è attiva un'altra partita: riavvia il programma")
                conn.commit()
                self._condizioni = condizioni
                return n
            finally:
                conn.close()

    @staticmethod
    def _scoperti_online(cur, ids):
        cur.execute("SELECT cronologia_id, nodo_id FROM stato_nodi_cronologia WHERE scoperto = TRUE"
                    f" AND cronologia_id IN ({', '.join(['%s'] * len(ids))})", ids)
        out = {i: set() for i in ids}
        for cronologia_id, nodo_id in cur.fetchall():
            out[cronologia_id].add(nodo_id)
        return out

    @staticmethod
    def _aggiungi_indizi(conn, locale_id, confermato, nodi):
        conn.executemany(
            "INSERT INTO stato_nodi_cronologia (cronologia_id, nodo_id, scoperto, sbloccato_manualmente)"
            " VALUES (?, ?, 1, 1) ON CONFLICT (cronologia_id, nodo_id) DO UPDATE SET scoperto = 1",
            [(locale_id, n) for n in nodi])
        if confermato["foto"]:
            confermato["foto"]["nodi"] = sorted({*confermato["foto"]["nodi"], *nodi})
        conn.execute("UPDATE _sincronia SET confermato = ? WHERE locale_id = ?",
                     (json.dumps(confermato), locale_id))

    @staticmethod
    def _adotta(conn, locale_id, lavagna, versione_online):
        # La versione del PC cresce per conto suo: è quella che fa ridisegnare
        # gli schermi collegati al PC
        conn.execute("UPDATE cronologie_indagine SET lavagna = ?, lavagna_versione = lavagna_versione + 1"
                     " WHERE id = ?", (lavagna, locale_id))
        conn.execute("UPDATE _sincronia SET lavagna_vista = ? WHERE locale_id = ?",
                     (versione_online, locale_id))

    def modifica_lavagna(self, cronologia_id, applica):
        """Come db.modifica_lavagna, ma sulla lavagna online: la modifica del
        master si applica allo stato che la giocatrice ha davanti.
        `applica(stato, altri)` riceve anche gli indizi sbloccati solo online."""
        # A rete caduta si risponde subito: a riprovare ci pensa il sottofondo
        if self.raggiungibile is False or not self._lucchetto.acquire(timeout=4):
            raise NonRaggiungibile("il database online non risponde")
        try:
            self.invia()  # gli indizi appena scoperti devono esserci già
            conn = apri_copia(self.percorso)
            try:
                r = conn.execute("SELECT online_id FROM _sincronia WHERE locale_id = ?",
                                 (cronologia_id,)).fetchone()
                if not r:
                    return None, None
                with self._online() as cur:
                    cur.execute("SELECT lavagna FROM cronologie_indagine WHERE id = %s FOR UPDATE", (r[0],))
                    riga = cur.fetchone()
                    if not riga:
                        return None, None
                    try:
                        stato = json.loads(riga[0]) if riga[0] else {}
                    except ValueError:
                        stato = {}
                    nuovo = applica(stato, self._scoperti_online(cur, [r[0]])[r[0]])
                    cur.execute("UPDATE cronologie_indagine SET lavagna = %s,"
                                " lavagna_versione = lavagna_versione + 1 WHERE id = %s"
                                " RETURNING lavagna_versione", (json.dumps(nuovo), r[0]))
                    versione = cur.fetchone()[0]
                self._adotta(conn, cronologia_id, json.dumps(nuovo), versione)
                conn.commit()
                locale = conn.execute("SELECT lavagna_versione FROM cronologie_indagine WHERE id = ?",
                                      (cronologia_id,)).fetchone()[0]
                return locale, nuovo
            finally:
                conn.close()
        finally:
            self._lucchetto.release()

    # --- Lavoro di sottofondo ---
    def avvia(self):
        self._thread = threading.Thread(target=self._ciclo, name="sincronia", daemon=True)
        self._thread.start()
        if self.url_registro:
            threading.Thread(target=self._tieni_sveglio, name="sito-sveglio", daemon=True).start()

    def _ciclo(self):
        ultima_ripresa, attesa = 0.0, 0.3
        while not self._ferma.wait(attesa):
            try:
                self.invia()
                if time.monotonic() - ultima_ripresa >= 1.0:
                    self.riprendi_lavagne()
                    ultima_ripresa = time.monotonic()
                attesa = 0.3
            except NonRaggiungibile as e:
                if attesa < 1:
                    di(f"Sito online non raggiungibile, continuo dal PC e riprovo ({e})")
                attesa = min(max(attesa * 2, 1.0), 10.0)
            except Exception as e:  # noqa: BLE001 - il collegamento non deve morire a metà sessione
                self._avvisa(f"errore nel collegamento, riprovo: {e!r}")
                attesa = 10.0

    def _tieni_sveglio(self):
        """Il piano gratuito di Render si addormenta dopo 15 minuti senza visite:
        la lavagna della giocatrice impiegherebbe un po' a riaprirsi."""
        while True:
            try:
                urllib.request.urlopen(self.url_registro.rstrip("/") + "/ping", timeout=90).close()
            except (OSError, ValueError):
                pass
            if self._ferma.wait(300):
                return

    def chiudi(self):
        """Ferma il lavoro di sottofondo e manda tutto ciò che resta."""
        self._ferma.set()
        if self._thread:
            self._thread.join(15)
        with self._lucchetto:
            try:
                self.invia(finale=True)
            finally:
                self._chiudi_online()

    def stato(self):
        """Per l'avviso al master. Legge solo la copia: risponde subito anche
        mentre un invio è fermo ad aspettare la rete."""
        conn = apri_copia(self.percorso)
        try:
            mappa = self._leggi_mappa(conn)
            in_attesa = 0
            for c in _cronologie(conn):
                conf = mappa[c["id"]]["confermato"] if c["id"] in mappa else {"sparita": False, "foto": None}
                if not conf["sparita"]:
                    in_attesa += len(set(c["nodi"]) - set((conf["foto"] or {}).get("nodi", [])))
        finally:
            conn.close()
        return {"online": self.raggiungibile, "in_attesa": in_attesa, "avvisi": self.avvisi + self._condizioni}
