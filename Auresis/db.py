import base64
import datetime
import json
import os
import re
import secrets
import sqlite3
import threading
import time

import psycopg2
import psycopg2.extensions
import psycopg2.extras
import psycopg2.pool
from dotenv import load_dotenv

load_dotenv()

DATABASE_URL = os.environ.get("DATABASE_URL")

def is_sqlite():
    return not bool(DATABASE_URL)

def percorso_sqlite():
    """File del database locale. SQLITE_PATH lo sposta altrove (i test usano
    un file temporaneo, così non toccano mai la campagna vera)."""
    return os.environ.get("SQLITE_PATH") or os.path.join(os.path.dirname(__file__), "campagna.db")


def get_storage_mode():
    """Ritorna 'disk' o 'db'. Se non settato, default: 'disk' per SQLite, 'db' per Postgres."""
    mode = os.environ.get("STORAGE_MODE")
    if mode in ("disk", "db"):
        return mode
    return "disk" if is_sqlite() else "db"

_pg_pool = None
_pg_pool_lock = threading.Lock()
# Quando ogni connessione è tornata al pool: id(conn) -> time.monotonic().
# Una connessione usata da poco è sicuramente viva e non serve il SELECT 1.
_ultimo_uso_conn = {}
_PING_DOPO_INATTIVITA_S = 20
_POOL_MIN = 2
_POOL_MAX = 5
_indici_performance_assicurati = False
_quest_locations_assicurata = False
_punto_interesse_assicurato = False
_lavagna_assicurata = False
_orologio_assicurato = False
_audio_caricati_assicurato = False


# --- Diagnostica dei tempi (solo con DEBUG_TIMING=1) -------------------------
# Per ogni richiesta somma il tempo speso a prendere la connessione dal pool
# e a eseguire le query, per distinguere database da CPU Python.
TIMING_ATTIVO = os.environ.get("DEBUG_TIMING") == "1"
_timing = threading.local()


def timing_inizia():
    _timing.query = 0
    _timing.db_s = 0.0
    _timing.pool_s = 0.0


def timing_totali():
    return (getattr(_timing, "query", 0), getattr(_timing, "db_s", 0.0),
            getattr(_timing, "pool_s", 0.0))


class _CursoreCronometrato:
    """Delega al cursore vero e cronometra execute/executemany."""

    def __init__(self, cur):
        self._cur = cur

    def _cronometra(self, metodo, *args, **kwargs):
        t0 = time.perf_counter()
        try:
            return metodo(*args, **kwargs)
        finally:
            _timing.query = getattr(_timing, "query", 0) + 1
            _timing.db_s = getattr(_timing, "db_s", 0.0) + (time.perf_counter() - t0)

    def execute(self, *args, **kwargs):
        return self._cronometra(self._cur.execute, *args, **kwargs)

    def executemany(self, *args, **kwargs):
        return self._cronometra(self._cur.executemany, *args, **kwargs)

    def __enter__(self):
        self._cur.__enter__()
        return self

    def __exit__(self, *exc):
        return self._cur.__exit__(*exc)

    def __iter__(self):
        return iter(self._cur)

    def __getattr__(self, name):
        return getattr(self._cur, name)


class _ConnessioneDalPool:
    """Proxy di una connessione Postgres: close() la restituisce al pool invece di chiuderla.

    putconn() esegue automaticamente il rollback delle transazioni rimaste aperte
    (es. dopo le sole letture), quindi le connessioni tornano al pool pulite.
    """

    def __init__(self, conn, pool):
        self._conn = conn
        self._pool = pool
        self._restituita = False

    def close(self):
        if not self._restituita:
            self._restituita = True
            _ultimo_uso_conn[id(self._conn)] = time.monotonic()
            self._pool.putconn(self._conn)

    def cursor(self, *args, **kwargs):
        cur = self._conn.cursor(*args, **kwargs)
        return _CursoreCronometrato(cur) if TIMING_ATTIVO else cur

    def __getattr__(self, name):
        return getattr(self._conn, name)


def _crea_pool():
    # Il pool tiene da parte al massimo `minconn` connessioni libere: quelle in
    # più, restituite, vengono chiuse e la volta dopo se ne apre una nuova
    # (TCP + TLS + login verso Supabase, centinaia di ms). Con 1 bastava che due
    # richieste si sovrapponessero per pagare una connessione nuova. 2 per
    # worker coprono le sovrapposizioni normali senza avvicinarsi al limite di
    # connessioni del pooler, anche durante un deploy (vecchia + nuova istanza).
    return psycopg2.pool.ThreadedConnectionPool(_POOL_MIN, _POOL_MAX, DATABASE_URL)


def _preleva_dal_pool():
    """Preleva una connessione viva dal pool (connessione psycopg2 grezza).

    Il controllo con SELECT 1 costa un viaggio al database a ogni prelievo,
    quindi si fa solo se la connessione è rimasta ferma più di
    _PING_DOPO_INATTIVITA_S secondi (il server può averla chiusa per idle)."""
    global _pg_pool
    if _pg_pool is None:
        with _pg_pool_lock:
            if _pg_pool is None:
                _pg_pool = _crea_pool()
    for _ in range(2):
        conn = _pg_pool.getconn()
        try:
            if conn.closed:
                raise psycopg2.InterfaceError("connessione chiusa")
            ultimo = _ultimo_uso_conn.get(id(conn))
            if ultimo is None or time.monotonic() - ultimo > _PING_DOPO_INATTIVITA_S:
                with conn.cursor() as cur:
                    cur.execute("SELECT 1")
            return conn
        except psycopg2.Error:
            # connessione chiusa lato server (idle timeout): la scartiamo e riproviamo
            _scarta_connessione(conn)
    return _pg_pool.getconn()


def _scarta_connessione(conn):
    _ultimo_uso_conn.pop(id(conn), None)
    _pg_pool.putconn(conn, close=True)


def _restituisci_al_pool(conn):
    """Rimette la connessione nel pool; putconn() annulla l'eventuale
    transazione aperta. Se la connessione è rotta, la scarta."""
    try:
        _ultimo_uso_conn[id(conn)] = time.monotonic()
        _pg_pool.putconn(conn)
    except psycopg2.Error:
        try:
            _scarta_connessione(conn)
        except Exception:
            pass


# --- Una connessione per richiesta HTTP --------------------------------------
# Durante una richiesta tutte le funzioni di questo modulo usano la stessa
# connessione: invece di prenderla e restituirla al pool (con un ROLLBACK, cioè
# un viaggio al database) a ogni funzione, la si restituisce una volta sola
# alla fine. app.py chiama richiesta_inizia()/richiesta_finisci(); fuori da una
# richiesta (script, avvio) ogni funzione prende e restituisce la sua.
_richiesta = threading.local()


def richiesta_inizia():
    richiesta_finisci()  # per sicurezza, se la richiesta precedente non ha chiuso
    _richiesta.attiva = True


def richiesta_finisci():
    conn = getattr(_richiesta, "conn", None)
    _richiesta.attiva = False
    _richiesta.conn = None
    if conn is not None:
        _restituisci_al_pool(conn)


class _ConnessioneDellaRichiesta(_ConnessioneDalPool):
    """Proxy della connessione condivisa dalla richiesta: close() non la
    restituisce al pool (lo fa richiesta_finisci). Se una query è fallita, la
    transazione viene annullata, così le funzioni successive partono pulite;
    commit() e rollback() funzionano come sempre."""

    def __init__(self, conn):
        super().__init__(conn, None)

    def close(self):
        if self._conn.closed:
            return
        if self._conn.get_transaction_status() == psycopg2.extensions.TRANSACTION_STATUS_INERROR:
            self._conn.rollback()


def _get_pg_connection():
    if not getattr(_richiesta, "attiva", False):
        return _ConnessioneDalPool(_preleva_dal_pool(), _pg_pool)
    conn = _richiesta.conn
    if conn is not None and conn.closed:
        _scarta_connessione(conn)
        conn = _richiesta.conn = None
    if conn is None:
        conn = _richiesta.conn = _preleva_dal_pool()
    elif conn.get_transaction_status() == psycopg2.extensions.TRANSACTION_STATUS_INERROR:
        conn.rollback()
    return _ConnessioneDellaRichiesta(conn)


def get_connection():
    """Ritorna una connessione Postgres (dal pool) o SQLite a seconda della configurazione."""
    if not is_sqlite():
        if TIMING_ATTIVO:
            t0 = time.perf_counter()
            try:
                return _get_pg_connection()
            finally:
                _timing.pool_s = getattr(_timing, "pool_s", 0.0) + (time.perf_counter() - t0)
        return _get_pg_connection()
    else:
        conn = sqlite3.connect(percorso_sqlite(), factory=_ConnessioneSQLite,
                               detect_types=sqlite3.PARSE_DECLTYPES)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        return conn


def _converti_timestamp_sqlite(valore):
    testo = valore.decode()
    try:
        return datetime.datetime.fromisoformat(testo)
    except ValueError:
        return testo


# Le colonne dichiarate BOOLEAN / TIMESTAMP tornano bool e datetime, come con
# psycopg2: il codice (e il JSON verso il browser) si aspetta questi tipi.
sqlite3.register_converter("BOOLEAN", lambda v: v not in (b"0", b"", b"false", b"False"))
sqlite3.register_converter("TIMESTAMP", _converti_timestamp_sqlite)


def _sql_epoch(colonna):
    """Espressione SQL: secondi epoch di un timestamp (0 se NULL), per i cache-buster."""
    if is_sqlite():
        return f"COALESCE(CAST((julianday({colonna}) - 2440587.5) * 86400 AS INTEGER), 0)"
    return f"COALESCE(EXTRACT(EPOCH FROM {colonna})::bigint, 0)"


def _binario(data):
    """Byte da salvare in una colonna BYTEA / BLOB."""
    if data is None:
        return None
    return bytes(data) if is_sqlite() else psycopg2.Binary(data)


def _adatta_query_sqlite(query):
    """Traduce i pochi costrutti Postgres usati dalle query dell'app."""
    query = query.replace("%s", "?")
    query = query.replace(" ILIKE ", " LIKE ")
    query = query.replace(" NOW()", " CURRENT_TIMESTAMP")
    query = query.replace(" TRUE", " 1").replace(" FALSE", " 0")
    query = query.replace(" FOR UPDATE", "")
    return query


class _CursoreSQLite(sqlite3.Cursor):
    """Cursore SQLite che accetta le query scritte per psycopg2."""

    def execute(self, query, params=None):
        query = _adatta_query_sqlite(query)
        try:
            return super().execute(query) if params is None else super().execute(query, params)
        except sqlite3.Error:
            # Una transazione lasciata aperta bloccherebbe l'intero file per
            # le richieste successive ("database is locked"): la annulliamo subito.
            self.connection.rollback()
            raise

    def executemany(self, query, seq_params):
        try:
            return super().executemany(_adatta_query_sqlite(query), seq_params)
        except sqlite3.Error:
            self.connection.rollback()
            raise


class _ConnessioneSQLite(sqlite3.Connection):
    """Da Python 3.11 non si può più sostituire conn.cursor a runtime:
    la traduzione delle query passa da una sottoclasse. Ignora
    cursor_factory=RealDictCursor (le righe sono già sqlite3.Row)."""

    def cursor(self, *args, **kwargs):
        return super().cursor(_CursoreSQLite)


_RE_IDENTIFICATORE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def _valida_nomi_colonna(nomi):
    """Difesa in profondità per le query che interpolano nomi di colonna presi
    dalle chiavi di **kwargs: i nomi devono essere identificatori SQL semplici.
    I chiamanti attuali passano già chiavi fisse; questo blocca a monte qualsiasi
    futura chiamata che inoltri chiavi controllate dall'utente (SQL injection)."""
    for nome in nomi:
        if not _RE_IDENTIFICATORE.match(nome):
            raise ValueError(f"Nome colonna non valido: {nome!r}")


def testo_o_null(valore):
    """Normalizza un testo in arrivo da un form: vuoto, solo spazi o la stringa
    'None' (un None finito in un value="{{ ... }}" e rimandato indietro)
    diventano None, cioè NULL nel DB. Gli altri valori passano invariati."""
    if valore is None:
        return None
    if isinstance(valore, str):
        valore = valore.strip()
        if not valore or valore == "None":
            return None
    return valore


def _normalizza_valori(kwargs):
    """Rete di sicurezza per le scritture con colonne da **kwargs: la stringa
    'None' non è mai un valore legittimo e diventa NULL. Il testo vuoto resta
    com'è qui (alcune colonne sono NOT NULL): lo normalizza il binding dei form."""
    for chiave, valore in kwargs.items():
        if isinstance(valore, str) and valore.strip() == "None":
            kwargs[chiave] = None
    return kwargs


# Colonne testuali facoltative scritte dai form: init_db ripulisce le
# stringhe 'None' salvate prima della normalizzazione.
_COLONNE_TESTO_FORM = {
    "fazioni": ["nome_popolare", "ideologia", "territorio", "stato_attuale", "note"],
    "locations": ["tipo", "descrizione_breve", "stato_attuale", "note"],
    "npc": ["ruolo", "relazione_pg", "descrizione_breve", "note_caratteriali", "note"],
    "quest": ["riassunto", "obiettivo_attuale", "note"],
    "eventi": ["conseguenze_attive"],
    "pg_stato": ["nome", "condizione_fisica", "ferite_attive", "equipaggiamento",
                 "risorse", "abilita_acquisite", "note"],
    "tracce_audio": ["note"],
    "indagini": ["descrizione"],
    "nodi_indagine": ["descrizione", "immagine_url"],
    "note_master": ["ramo_giocato", "note"],
}


def ripulisci_stringhe_none():
    """Riporta a NULL i campi testuali che contengono la stringa 'None'."""
    conn = get_connection()
    cur = conn.cursor()
    for tabella, colonne in _COLONNE_TESTO_FORM.items():
        for colonna in colonne:
            try:
                cur.execute(f"UPDATE {tabella} SET {colonna} = NULL WHERE {colonna} = 'None'")
                conn.commit()
            except Exception:
                conn.rollback()  # colonna assente su un DB vecchio: si salta
    cur.close()
    conn.close()


def _dictify(rows):
    """psycopg2.extras.RealDictRow o sqlite3.Row si comporta già come un dict, ma lo
    convertiamo esplicitamente a dict puro per coerenza."""
    return [dict(r) for r in rows]


_INDICI_PERFORMANCE = [
    "CREATE INDEX IF NOT EXISTS idx_npc_fazione ON npc(fazione_id)",
    "CREATE INDEX IF NOT EXISTS idx_npc_location ON npc(location_attuale_id)",
    "CREATE INDEX IF NOT EXISTS idx_npc_stato ON npc(stato)",
    "CREATE INDEX IF NOT EXISTS idx_npc_visibile ON npc(visibile_giocatrice)",
    "CREATE INDEX IF NOT EXISTS idx_quest_stato ON quest(stato)",
    "CREATE INDEX IF NOT EXISTS idx_quest_tipo ON quest(tipo)",
    "CREATE INDEX IF NOT EXISTS idx_quest_location ON quest(location_id)",
    "CREATE INDEX IF NOT EXISTS idx_quest_visibile ON quest(visibile_giocatrice)",
    "CREATE INDEX IF NOT EXISTS idx_quest_locations_location ON quest_locations(location_id)",
    "CREATE INDEX IF NOT EXISTS idx_quest_npc_npc ON quest_npc(npc_id)",
    "CREATE INDEX IF NOT EXISTS idx_locations_fazione ON locations(fazione_controllante_id)",
    "CREATE INDEX IF NOT EXISTS idx_locations_padre ON locations(location_padre_id)",
    "CREATE INDEX IF NOT EXISTS idx_locations_visibile ON locations(visibile_giocatrice)",
    "CREATE INDEX IF NOT EXISTS idx_eventi_location ON eventi(location_id)",
    "CREATE INDEX IF NOT EXISTS idx_eventi_sessione ON eventi(sessione)",
    "CREATE INDEX IF NOT EXISTS idx_audio_location ON tracce_audio(location_id)",
    "CREATE INDEX IF NOT EXISTS idx_audio_quest ON tracce_audio(quest_id)",
]


def assicura_indici_performance(force=False):
    """Crea gli indici utili anche sui database gia avviati.

    Eseguiamo questo lavoro una sola volta per processo: CREATE INDEX IF NOT
    EXISTS e i commit ripetuti sono troppo costosi per stare nel path caldo
    della home o della mappa.
    """
    global _indici_performance_assicurati
    if _indici_performance_assicurati and not force:
        return
    conn = get_connection()
    cur = conn.cursor()
    for query in _INDICI_PERFORMANCE:
        try:
            cur.execute(query)
            conn.commit()
        except Exception:
            conn.rollback()
    cur.close()
    conn.close()
    _indici_performance_assicurati = True


def init_db():
    """Crea le tabelle (se non esistono) applicando lo schema appropriato."""
    conn = get_connection()
    cur = conn.cursor()
    schema_file = "schema.sql" if is_sqlite() else "schema_postgres.sql"
    schema_path = os.path.join(os.path.dirname(__file__), schema_file)
    with open(schema_path, "r", encoding="utf-8") as f:
        schema = f.read()
    if is_sqlite():
        # Prima le colonne delle tabelle già esistenti (gli indici dello schema
        # possono riferirsi a colonne nuove), poi tabelle e indici mancanti.
        _allinea_colonne_sqlite(conn, schema)
        cur.executescript(schema)
        _allinea_colonne_sqlite(conn, schema)
    else:
        cur.execute(schema)
    conn.commit()
    cur.close()
    conn.close()
    assicura_indici_performance()
    ripulisci_stringhe_none()
    print(f"Database inizializzato ({'SQLite' if is_sqlite() else 'Postgres'}).")


def assicura_database_locale():
    """Per gli script da terminale: in locale crea o aggiorna il database
    SQLite prima dell'uso, come fa app.py all'avvio. Senza, uno script lanciato
    su una cartella appena clonata falliva con "no such table". Con Postgres
    non fa nulla (lo schema lì si applica a mano)."""
    if is_sqlite():
        init_db()


def _allinea_colonne_sqlite(conn, schema):
    """Aggiunge a un database SQLite esistente le colonne che schema.sql prevede
    ma il file non ha: CREATE TABLE IF NOT EXISTS non tocca le tabelle già create.
    schema.sql è l'unico riferimento, letto da un database in memoria."""
    riferimento = sqlite3.connect(":memory:")
    riferimento.executescript(schema)
    tabelle = riferimento.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
    ).fetchall()
    for (tabella,) in tabelle:
        attuali = {r[1] for r in conn.execute(f"PRAGMA table_info({tabella})")}
        if not attuali:
            continue  # tabella ancora da creare: ci pensa lo schema
        for _, nome, tipo, notnull, default, pk in riferimento.execute(f"PRAGMA table_info({tabella})"):
            if nome in attuali or pk:
                continue
            colonna = f"{nome} {tipo}".strip()
            try:
                if default is None:
                    conn.execute(f"ALTER TABLE {tabella} ADD COLUMN {colonna}")
                else:
                    conn.execute(f"ALTER TABLE {tabella} ADD COLUMN {colonna} DEFAULT {default}"
                                 + (" NOT NULL" if notnull else ""))
            except sqlite3.OperationalError:
                # default non costante (es. CURRENT_TIMESTAMP): ADD COLUMN non lo accetta
                conn.execute(f"ALTER TABLE {tabella} ADD COLUMN {colonna}")
    conn.commit()
    riferimento.close()

# --- IMPOSTAZIONI GLOBALI ---
def get_impostazione(chiave):
    conn = get_connection()
    cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    cur.execute("SELECT * FROM impostazioni_globali WHERE chiave = %s", (chiave,))
    row = cur.fetchone()
    cur.close()
    conn.close()
    return dict(row) if row else None

def set_impostazione_bytea(chiave, data, mime):
    conn = get_connection()
    cur = conn.cursor()
    cur.execute(
        """
        INSERT INTO impostazioni_globali (chiave, valore_bytea, valore_mime)
        VALUES (%s, %s, %s)
        ON CONFLICT (chiave) DO UPDATE SET 
            valore_bytea = EXCLUDED.valore_bytea,
            valore_mime = EXCLUDED.valore_mime
        """,
        (chiave, data, mime)
    )
    conn.commit()
    cur.close()
    conn.close()

def _assicura_tabella_impostazioni(cur):
    """Crea impostazioni_globali se manca (i db creati con schemi vecchi non la hanno)."""
    tipo_blob = "BLOB" if is_sqlite() else "BYTEA"
    cur.execute(
        f"""CREATE TABLE IF NOT EXISTS impostazioni_globali (
            chiave TEXT PRIMARY KEY,
            valore_text TEXT,
            valore_bytea {tipo_blob},
            valore_mime TEXT
        )"""
    )


def get_o_crea_secret_key():
    """Ritorna la SECRET_KEY persistente dell'app, generandola al primo avvio.

    Persistere la chiave (invece di os.urandom a ogni avvio) evita che le sessioni
    si invalidino a ogni riavvio e che i worker gunicorn abbiano chiavi diverse.
    """
    conn = get_connection()
    cur = conn.cursor()
    _assicura_tabella_impostazioni(cur)
    cur.execute("SELECT valore_text FROM impostazioni_globali WHERE chiave = %s", ("secret_key",))
    row = cur.fetchone()
    if row and row[0]:
        cur.close()
        conn.close()
        return row[0]

    nuova = secrets.token_hex(32)
    cur.execute(
        "INSERT INTO impostazioni_globali (chiave, valore_text) VALUES (%s, %s) ON CONFLICT (chiave) DO NOTHING",
        ("secret_key", nuova),
    )
    conn.commit()
    # Rilettura: se un altro worker ha generato la chiave nel frattempo, usiamo la sua
    cur.execute("SELECT valore_text FROM impostazioni_globali WHERE chiave = %s", ("secret_key",))
    row = cur.fetchone()
    cur.close()
    conn.close()
    return row[0] if row and row[0] else nuova


# --- SIPARIO ---
def toggle_sipario(indagine_id):
    # Nota: assume esistenza di get_cronologia_attiva definita altrove
    cronologia = get_cronologia_attiva(indagine_id)
    if not cronologia:
        return False
    
    conn = get_connection()
    cur = conn.cursor()
    
    nuovo_stato = not cronologia.get("sipario_aperto", False)
    
    cur.execute(
        "UPDATE cronologie_indagine SET sipario_aperto = %s WHERE id = %s",
        (nuovo_stato, cronologia["id"])
    )
    conn.commit()
    cur.close()
    conn.close()
    return nuovo_stato

def toggle_sipario_globale():
    """Inverte lo stato del sipario per tutte le cronologie attive (solitamente 1)."""
    conn = get_connection()
    cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    cur.execute("SELECT id, sipario_aperto FROM cronologie_indagine WHERE attiva = TRUE")
    rows = cur.fetchall()
    
    # Se ce ne sono di miste, li portiamo tutti a False o True, per semplicità invertiamo il primo trovato e applichiamo a tutti
    if not rows:
        cur.close()
        conn.close()
        return False
        
    nuovo_stato = not rows[0]["sipario_aperto"]
    ids = [r["id"] for r in rows]
    
    segnaposto = ", ".join(["%s"] * len(ids))
    cur.execute(
        f"UPDATE cronologie_indagine SET sipario_aperto = %s WHERE id IN ({segnaposto})",
        (nuovo_stato, *ids)
    )
    conn.commit()
    cur.close()
    conn.close()
    return nuovo_stato

# --- RICERCA GLOBALE ---

# (tabella, campi di testo in cui cercare, colonna di visibilità per la modalità giocatrice)
_SPECIFICHE_RICERCA = [
    ("npc", ["nome", "ruolo", "descrizione_breve", "note_caratteriali", "note"], "visibile_giocatrice"),
    ("fazioni", ["nome", "nome_popolare", "ideologia", "territorio", "stato_attuale", "note"], None),
    ("locations", ["nome", "tipo", "descrizione_breve", "stato_attuale", "note"], "visibile_giocatrice"),
    ("quest", ["nome", "riassunto", "obiettivo_attuale", "note"], "visibile_giocatrice"),
    ("eventi", ["riassunto", "conseguenze_attive"], None),
    ("fatti_accertati", ["descrizione", "note"], None),
    ("indagini", ["titolo", "descrizione"], "visibile_giocatrice"),
    ("tracce_audio", ["nome", "note"], None),
]


def ricerca_globale(testo, solo_visibili=False):
    """Cerca il testo (case-insensitive) in tutte le entità della campagna.

    Ritorna {tabella: [righe]} con le sole tabelle che hanno risultati.
    Con solo_visibili=True (modalità giocatrice) filtra gli elementi nascosti.
    """
    like = f"%{testo}%"
    risultati = {}
    conn = get_connection()
    for tabella, campi, colonna_visibilita in _SPECIFICHE_RICERCA:
        cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
        condizioni = " OR ".join(f"{campo} ILIKE %s" for campo in campi)
        query = f"SELECT * FROM {tabella} WHERE ({condizioni})"
        if solo_visibili and colonna_visibilita:
            # Su Postgres la colonna è BOOLEAN per le indagini e INTEGER per
            # le altre tabelle: il confronto sbagliato è un errore, che qui
            # sotto azzerava in silenzio i risultati della giocatrice.
            vero = "TRUE" if tabella == "indagini" else "1"
            query += f" AND {colonna_visibilita} = {vero}"
        try:
            cur.execute(query, [like] * len(campi))
            righe = _dictify(cur.fetchall())
        except Exception:
            # tabella o colonna assente in questo schema: la saltiamo
            conn.rollback()
            righe = []
        cur.close()
        if righe:
            risultati[tabella] = righe
    conn.close()
    return risultati


# --- BACKUP / EXPORT ---

# impostazioni_sicurezza è esclusa di proposito: hash password e secret key
# non servono a ripristinare la campagna e non vanno messi in un file scaricabile.
_TABELLE_EXPORT = [
    "fazioni", "locations", "npc", "quest", "quest_locations", "quest_npc", "eventi",
    "pg_stato", "fatti_accertati", "tracce_audio", "tag_audio",
    "traccia_audio_tag", "sessioni_copioni",
    "indagini", "nodi_indagine", "collegamenti_nodi", "cronologie_indagine",
    "stato_nodi_cronologia", "scene_indagine", "impostazioni_globali",
    "note_master",
]


def _valore_esportabile(v):
    if isinstance(v, (bytes, memoryview)):
        return {"__base64__": base64.b64encode(bytes(v)).decode("ascii")}
    if isinstance(v, (datetime.datetime, datetime.date)):
        return v.isoformat()
    return v


def export_tutto():
    """Dump di tutte le tabelle in un dict JSON-serializzabile, per il backup."""
    dump = {}
    conn = get_connection()
    for tabella in _TABELLE_EXPORT:
        cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
        try:
            cur.execute(f"SELECT * FROM {tabella}")
            righe = [
                {k: _valore_esportabile(v) for k, v in dict(r).items()}
                for r in cur.fetchall()
            ]
            if tabella == "impostazioni_globali":
                righe = [r for r in righe if r.get("chiave") != "secret_key"]
            dump[tabella] = righe
        except Exception:
            # tabella assente in questo schema (db creato con versioni vecchie)
            conn.rollback()
        cur.close()
    conn.close()
    return dump


# ------------------------------------------------------------------
# QUERY DI LETTURA (per generare il context pack)
# ------------------------------------------------------------------

def get_location_by_nome(nome):
    conn = get_connection()
    cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    cur.execute("SELECT * FROM locations WHERE nome ILIKE %s", (f"%{nome}%",))
    row = cur.fetchone()
    cur.close()
    conn.close()
    return dict(row) if row else None


def get_npc_in_location(location_id):
    """NPC attualmente presenti in una location, solo se vivi/rilevanti."""
    conn = get_connection()
    cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    cur.execute(
        """SELECT npc.*, fazioni.nome as fazione_nome
           FROM npc
                    LEFT JOIN fazioni ON npc.fazione_id = fazioni.id
           WHERE npc.location_attuale_id = %s AND npc.stato != 'morto'""",
        (location_id,)
    )
    rows = cur.fetchall()
    cur.close()
    conn.close()
    return _dictify(rows)


def assicura_quest_locations(force=False):
    """Crea la tabella ponte incarichi-luoghi sui database esistenti.

    Manteniamo quest.location_id come campo legacy/primario, ma la relazione
    completa vive in quest_locations. Anche questo e' cacheato per processo,
    per evitare DDL nel path caldo delle pagine.
    """
    global _quest_locations_assicurata
    if _quest_locations_assicurata and not force:
        return
    conn = get_connection()
    cur = conn.cursor()
    cur.execute(
        """CREATE TABLE IF NOT EXISTS quest_locations (
            quest_id INTEGER NOT NULL,
            location_id INTEGER NOT NULL,
            ruolo TEXT,
            PRIMARY KEY (quest_id, location_id),
            FOREIGN KEY (quest_id) REFERENCES quest(id) ON DELETE CASCADE,
            FOREIGN KEY (location_id) REFERENCES locations(id) ON DELETE CASCADE
        )"""
    )
    cur.execute(
        """INSERT INTO quest_locations (quest_id, location_id)
           SELECT id, location_id FROM quest
           WHERE location_id IS NOT NULL
           ON CONFLICT DO NOTHING"""
    )
    conn.commit()
    cur.close()
    conn.close()
    _quest_locations_assicurata = True
    assicura_indici_performance()


def set_locations_per_quest(quest_id, location_ids):
    assicura_quest_locations()
    ids = []
    for raw in location_ids:
        if raw in (None, ""):
            continue
        value = int(raw)
        if value not in ids:
            ids.append(value)

    conn = get_connection()
    cur = conn.cursor()
    cur.execute("DELETE FROM quest_locations WHERE quest_id = %s", (quest_id,))
    for location_id in ids:
        cur.execute(
            "INSERT INTO quest_locations (quest_id, location_id) VALUES (%s, %s) ON CONFLICT DO NOTHING",
            (quest_id, location_id),
        )
    cur.execute("UPDATE quest SET location_id = %s WHERE id = %s", (ids[0] if ids else None, quest_id))
    conn.commit()
    cur.close()
    conn.close()


def get_locations_per_quest(quest_id):
    assicura_quest_locations()
    conn = get_connection()
    cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    cur.execute(
        """SELECT locations.*
           FROM quest_locations
           JOIN locations ON quest_locations.location_id = locations.id
           WHERE quest_locations.quest_id = %s
           ORDER BY locations.nome""",
        (quest_id,),
    )
    rows = _dictify(cur.fetchall())
    cur.close()
    conn.close()
    return rows

def get_legami_quest():
    """Tutti i legami incarico-luogo e incarico-personaggio in due query, per
    la mappa relazioni (prima erano due query per ogni incarico).
    Ritorna (luoghi, personaggi): liste di dict con quest_id e l'id collegato."""
    assicura_quest_locations()
    conn = get_connection()
    cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    cur.execute("SELECT quest_id, location_id FROM quest_locations")
    luoghi = _dictify(cur.fetchall())
    cur.execute("SELECT quest_id, npc_id, ruolo_nella_quest FROM quest_npc")
    personaggi = _dictify(cur.fetchall())
    cur.close()
    conn.close()
    return luoghi, personaggi


def get_quest_attive(location_id=None):
    """Quest attive, opzionalmente filtrate per location."""
    assicura_quest_locations()
    conn = get_connection()
    cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    if location_id:
        cur.execute(
            """SELECT DISTINCT quest.*
               FROM quest
               LEFT JOIN quest_locations ON quest_locations.quest_id = quest.id
               WHERE quest.stato = 'attiva'
                 AND (quest.location_id = %s OR quest_locations.location_id = %s OR quest.location_id IS NULL)""",
            (location_id, location_id),
        )
    else:
        cur.execute("SELECT * FROM quest WHERE stato = 'attiva'")
    rows = cur.fetchall()
    cur.close()
    conn.close()
    return _dictify(rows)


def get_npc_per_quest(quest_id):
    conn = get_connection()
    cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    cur.execute(
        """SELECT npc.*, quest_npc.ruolo_nella_quest
           FROM quest_npc
                    JOIN npc ON quest_npc.npc_id = npc.id
           WHERE quest_npc.quest_id = %s""",
        (quest_id,)
    )
    rows = cur.fetchall()
    cur.close()
    conn.close()
    return _dictify(rows)


def get_eventi_recenti(n=5):
    """Ultimi N eventi per numero di sessione decrescente."""
    conn = get_connection()
    cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    cur.execute("SELECT * FROM eventi ORDER BY sessione DESC, id DESC LIMIT %s", (n,))
    rows = cur.fetchall()
    cur.close()
    conn.close()
    return _dictify(rows)


def get_pg_stato():
    conn = get_connection()
    cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    cur.execute("SELECT * FROM pg_stato WHERE id = 1")
    row = cur.fetchone()
    cur.close()
    conn.close()
    return dict(row) if row else None


def get_fazioni_rilevanti(location_id=None):
    """Tutte le fazioni attive; se data una location, prima quella controllante."""
    conn = get_connection()
    cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    cur.execute("SELECT * FROM fazioni WHERE attiva = 1")
    rows = cur.fetchall()
    cur.close()
    conn.close()
    return _dictify(rows)


def get_fatti_accertati(rilevanza_minima=None):
    conn = get_connection()
    cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    if rilevanza_minima:
        cur.execute(
            "SELECT * FROM fatti_accertati WHERE rilevanza = %s ORDER BY sessione DESC",
            (rilevanza_minima,)
        )
    else:
        cur.execute("SELECT * FROM fatti_accertati ORDER BY sessione DESC")
    rows = cur.fetchall()
    cur.close()
    conn.close()
    return _dictify(rows)


def get_all_locations():
    conn = get_connection()
    cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    cur.execute("SELECT id, nome, tipo FROM locations ORDER BY nome")
    rows = cur.fetchall()
    cur.close()
    conn.close()
    return _dictify(rows)


def get_all_quest(stato=None):
    conn = get_connection()
    cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    if stato:
        cur.execute("SELECT id, nome, tipo, stato FROM quest WHERE stato = %s ORDER BY nome", (stato,))
    else:
        cur.execute("SELECT id, nome, tipo, stato FROM quest ORDER BY nome")
    rows = cur.fetchall()
    cur.close()
    conn.close()
    return _dictify(rows)


def get_all_tracce_audio(tag=None):
    """Tutte le tracce con la lista dei loro tag, opzionalmente filtrate per un tag."""
    conn = get_connection()
    cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    # SQLite non ha array: i nomi arrivano uniti da un separatore e si dividono sotto
    aggrega_tag = ("GROUP_CONCAT(ta.nome, char(31))" if is_sqlite()
                   else "ARRAY_AGG(ta.nome ORDER BY ta.nome) FILTER (WHERE ta.nome IS NOT NULL)")
    if tag:
        cur.execute(
            f"""
            SELECT t.*,
                   {aggrega_tag} AS tags
            FROM tracce_audio t
            LEFT JOIN traccia_audio_tag tat ON tat.traccia_id = t.id
            LEFT JOIN tag_audio ta ON ta.id = tat.tag_id
            WHERE t.id IN (
                SELECT tat2.traccia_id FROM traccia_audio_tag tat2
                JOIN tag_audio ta2 ON ta2.id = tat2.tag_id
                WHERE LOWER(ta2.nome) = LOWER(%s)
            )
            GROUP BY t.id
            ORDER BY t.nome
            """,
            (tag,),
        )
    else:
        cur.execute(
            f"""
            SELECT t.*,
                   {aggrega_tag} AS tags
            FROM tracce_audio t
            LEFT JOIN traccia_audio_tag tat ON tat.traccia_id = t.id
            LEFT JOIN tag_audio ta ON ta.id = tat.tag_id
            GROUP BY t.id
            ORDER BY t.nome
            """
        )
    rows = cur.fetchall()
    cur.close()
    conn.close()
    result = _dictify(rows)
    for r in result:
        if r.get('tags') is None:
            r['tags'] = []
        elif isinstance(r['tags'], str):
            r['tags'] = sorted(r['tags'].split(chr(31)))
    return result


def _regex_ilike(pattern):
    """Regex Python equivalente a `ILIKE pattern` di Postgres: % qualsiasi
    sequenza, _ un carattere, \\ protegge il carattere dopo; senza maiuscole."""
    parti, i = [], 0
    while i < len(pattern):
        c = pattern[i]
        if c == "\\" and i + 1 < len(pattern):
            parti.append(re.escape(pattern[i + 1]))
            i += 2
            continue
        parti.append(".*" if c == "%" else "." if c == "_" else re.escape(c))
        i += 1
    return re.compile("".join(parti), re.IGNORECASE | re.DOTALL)


def get_tracce_audio_by_nomi(nomi):
    """{nome: traccia o None} per più nomi in una sola query, con la stessa
    ricerca di get_traccia_audio_by_nome (ILIKE, prima traccia trovata)."""
    nomi = list(dict.fromkeys(nomi))
    if not nomi:
        return {}
    if is_sqlite():
        return {n: get_traccia_audio_by_nome(n) for n in nomi}
    conn = get_connection()
    cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    cur.execute("SELECT * FROM tracce_audio WHERE nome ILIKE ANY(%s) ORDER BY id", (nomi,))
    righe = _dictify(cur.fetchall())
    cur.close()
    conn.close()
    out = {}
    for nome in nomi:
        rx = _regex_ilike(nome)
        out[nome] = next((r for r in righe if rx.fullmatch(r["nome"] or "")), None)
    return out


def get_traccia_audio_by_nome(nome):
    """Cerca una traccia audio per nome (case-insensitive) per l'integrazione nei copioni."""
    conn = get_connection()
    cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    # L'uso di ILIKE rende la ricerca insensibile a maiuscole/minuscole
    cur.execute("SELECT * FROM tracce_audio WHERE nome ILIKE %s LIMIT 1", (nome,))
    row = cur.fetchone()
    cur.close()
    conn.close()
    return dict(row) if row else None


def get_tracce_audio_per_location(location_id):
    conn = get_connection()
    cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    cur.execute("SELECT * FROM tracce_audio WHERE location_id = %s ORDER BY nome", (location_id,))
    rows = cur.fetchall()
    cur.close()
    conn.close()
    return _dictify(rows)


def get_tracce_audio_per_quest(quest_id):
    conn = get_connection()
    cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    cur.execute("SELECT * FROM tracce_audio WHERE quest_id = %s ORDER BY nome", (quest_id,))
    rows = cur.fetchall()
    cur.close()
    conn.close()
    return _dictify(rows)


def get_categorie_audio_esistenti():
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("SELECT DISTINCT categoria FROM tracce_audio ORDER BY categoria")
    rows = cur.fetchall()
    cur.close()
    conn.close()
    return [r[0] for r in rows]


def get_tutti_tag_audio():
    """Tutti i tag esistenti ordinati alfabeticamente."""
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("SELECT nome FROM tag_audio ORDER BY nome")
    rows = cur.fetchall()
    cur.close()
    conn.close()
    return [r[0] for r in rows]


def get_o_crea_tag(nome):
    """Cerca un tag per nome (case-insensitive, trim). Lo crea se non esiste. Ritorna l'id."""
    nome = nome.strip()
    if not nome:
        return None
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("SELECT id FROM tag_audio WHERE LOWER(nome) = LOWER(%s)", (nome,))
    row = cur.fetchone()
    if row:
        tag_id = row[0]
    else:
        cur.execute("INSERT INTO tag_audio (nome) VALUES (%s) RETURNING id", (nome,))
        tag_id = cur.fetchone()[0]
        conn.commit()
    cur.close()
    conn.close()
    return tag_id


def get_tag_di_traccia(traccia_id):
    """Lista di nomi tag associati a una traccia."""
    conn = get_connection()
    cur = conn.cursor()
    cur.execute(
        """SELECT ta.nome FROM tag_audio ta
           JOIN traccia_audio_tag tat ON tat.tag_id = ta.id
           WHERE tat.traccia_id = %s ORDER BY ta.nome""",
        (traccia_id,),
    )
    rows = cur.fetchall()
    cur.close()
    conn.close()
    return [r[0] for r in rows]


def set_tag_traccia(traccia_id, lista_tag_id):
    """Sostituisce tutti i tag della traccia con la lista fornita di id."""
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("DELETE FROM traccia_audio_tag WHERE traccia_id = %s", (traccia_id,))
    for tag_id in lista_tag_id:
        cur.execute(
            "INSERT INTO traccia_audio_tag (traccia_id, tag_id) VALUES (%s, %s) ON CONFLICT DO NOTHING",
            (traccia_id, tag_id),
        )
    conn.commit()
    cur.close()
    conn.close()


def get_traccia_audio(traccia_id):
    """Singola traccia per id."""
    conn = get_connection()
    cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    cur.execute("SELECT * FROM tracce_audio WHERE id = %s", (traccia_id,))
    row = cur.fetchone()
    cur.close()
    conn.close()
    return dict(row) if row else None


def get_tag_con_conteggio_uso():
    """Tutti i tag con quante tracce li usano."""
    conn = get_connection()
    cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    cur.execute(
        """SELECT ta.id, ta.nome, COUNT(tat.traccia_id) AS uso
           FROM tag_audio ta
           LEFT JOIN traccia_audio_tag tat ON tat.tag_id = ta.id
           GROUP BY ta.id, ta.nome
           ORDER BY ta.nome"""
    )
    rows = cur.fetchall()
    cur.close()
    conn.close()
    return _dictify(rows)


def delete_tag(tag_id):
    """Elimina un tag (le associazioni in traccia_audio_tag vengono rimosse via ON DELETE CASCADE)."""
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("DELETE FROM tag_audio WHERE id = %s", (tag_id,))
    conn.commit()
    cur.close()
    conn.close()


def get_file_audio_disponibili():
    """Lista ordinata dei file audio in static/audio/. Crea la cartella se mancante."""
    audio_dir = os.path.join(os.path.dirname(__file__), "static", "audio")
    os.makedirs(audio_dir, exist_ok=True)
    estensioni = {".mp3", ".ogg", ".wav", ".m4a"}
    try:
        files = [
            f for f in os.listdir(audio_dir)
            if os.path.splitext(f)[1].lower() in estensioni
        ]
        return sorted(files)
    except OSError:
        return []


def add_traccia_audio(nome, categoria, youtube_id=None, timestamp_inizio=0,
                      note=None, location_id=None, quest_id=None,
                      tipo_sorgente='youtube', file_path=None):
    conn = get_connection()
    cur = conn.cursor()
    cur.execute(
        """INSERT INTO tracce_audio
           (nome, categoria, tipo_sorgente, youtube_id, file_path, timestamp_inizio, note, location_id, quest_id)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
               RETURNING id""",
        (nome, categoria, tipo_sorgente, youtube_id, file_path, timestamp_inizio, note, location_id, quest_id),
    )
    new_id = cur.fetchone()[0]
    conn.commit()
    cur.close()
    conn.close()
    return new_id


def update_traccia_audio(traccia_id, **campi):
    if not campi:
        return
    _valida_nomi_colonna(campi)
    _normalizza_valori(campi)
    colonne = ", ".join(f"{k} = %s" for k in campi)
    valori = list(campi.values()) + [traccia_id]
    conn = get_connection()
    cur = conn.cursor()
    cur.execute(f"UPDATE tracce_audio SET {colonne} WHERE id = %s", valori)
    conn.commit()
    cur.close()
    conn.close()


def delete_traccia_audio(traccia_id):
    conn = get_connection()
    cur = conn.cursor()
    assicura_audio_caricati()
    # Esplicito anche se c'è ON DELETE CASCADE: sui DB SQLite creati prima
    # della tabella le FK potrebbero non valere.
    cur.execute("DELETE FROM audio_caricati WHERE traccia_id = %s", (traccia_id,))
    cur.execute("DELETE FROM tracce_audio WHERE id = %s", (traccia_id,))
    conn.commit()
    cur.close()
    conn.close()


# --- FILE AUDIO CARICATI E MARCATORI ---

def assicura_audio_caricati(force=False):
    """Crea tabella e colonna dei brani caricati sui Postgres creati prima della
    funzione (sono anche in schema_postgres.sql; SQLite li prende da schema.sql
    all'avvio). Cacheato per processo."""
    global _audio_caricati_assicurato
    if (_audio_caricati_assicurato and not force) or is_sqlite():
        return
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("ALTER TABLE tracce_audio ADD COLUMN IF NOT EXISTS marcatori TEXT")
    cur.execute(
        """CREATE TABLE IF NOT EXISTS audio_caricati (
               traccia_id INTEGER PRIMARY KEY REFERENCES tracce_audio(id) ON DELETE CASCADE,
               data       BYTEA NOT NULL,
               mime       TEXT NOT NULL,
               dimensione INTEGER NOT NULL,
               caricato_il TIMESTAMP DEFAULT NOW()
           )"""
    )
    cur.execute("ALTER TABLE audio_caricati ENABLE ROW LEVEL SECURITY")
    cur.execute("REVOKE ALL ON audio_caricati FROM anon, authenticated")
    conn.commit()
    cur.close()
    conn.close()
    _audio_caricati_assicurato = True


def salva_audio_caricato(traccia_id, data, mime):
    """Salva (o sostituisce) i byte del file audio caricato per una traccia."""
    assicura_audio_caricati()
    conn = get_connection()
    cur = conn.cursor()
    cur.execute(
        """INSERT INTO audio_caricati (traccia_id, data, mime, dimensione, caricato_il)
           VALUES (%s, %s, %s, %s, NOW())
           ON CONFLICT (traccia_id) DO UPDATE SET
               data = EXCLUDED.data,
               mime = EXCLUDED.mime,
               dimensione = EXCLUDED.dimensione,
               caricato_il = EXCLUDED.caricato_il""",
        (traccia_id, _binario(data), mime, len(data)),
    )
    conn.commit()
    cur.close()
    conn.close()


def elimina_audio_caricato(traccia_id):
    """Rimuove il file caricato di una traccia (se c'è)."""
    assicura_audio_caricati()
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("DELETE FROM audio_caricati WHERE traccia_id = %s", (traccia_id,))
    conn.commit()
    cur.close()
    conn.close()


def get_audio_caricato(traccia_id, con_dati=True):
    """File caricato di una traccia: dict con mime, dimensione, versione (epoch del
    caricamento, per cache-buster ed ETag) e, se con_dati, i byte. None se assente."""
    colonne = "data, " if con_dati else ""
    assicura_audio_caricati()
    conn = get_connection()
    cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    cur.execute(
        f"""SELECT {colonne}mime, dimensione, {_sql_epoch('caricato_il')} AS versione
            FROM audio_caricati WHERE traccia_id = %s""",
        (traccia_id,),
    )
    row = cur.fetchone()
    cur.close()
    conn.close()
    return dict(row) if row else None


def get_versioni_audio_caricati():
    """{traccia_id: versione} di tutte le tracce con un file caricato (senza i byte)."""
    assicura_audio_caricati()
    conn = get_connection()
    cur = conn.cursor()
    cur.execute(f"SELECT traccia_id, {_sql_epoch('caricato_il')} FROM audio_caricati")
    rows = cur.fetchall()
    cur.close()
    conn.close()
    return {r[0]: r[1] for r in rows}


def get_marcatori(traccia):
    """Lista dei marcatori di una traccia (dict già letto dal DB), ordinata per tempo."""
    try:
        marcatori = json.loads(traccia.get("marcatori") or "[]")
    except (TypeError, ValueError):
        return []
    return sorted((m for m in marcatori if isinstance(m, dict)), key=lambda m: m.get("tempo", 0))


def get_proposte_marcatori(traccia):
    """Marcatori proposti dall'analisi audio (colonna marcatori_auto, scritta da
    analisi_audio/batch.py): lista {nome, tempo, loop_da}, senza quelli scartati in
    revisione. jsonb in Postgres (arriva già come dict), testo JSON in SQLite."""
    dati = traccia.get("marcatori_auto")
    if isinstance(dati, str):
        try:
            dati = json.loads(dati)
        except ValueError:
            return []
    if not isinstance(dati, dict):
        return []
    candidati = dati.get("candidati")
    if not isinstance(candidati, list):
        return []
    return [
        {"nome": c.get("nome"), "tempo": c.get("tempo"), "loop_da": c.get("loop_da")}
        for c in candidati
        if isinstance(c, dict) and c.get("stato") != "scartato"
    ]


def set_marcatori(traccia_id, marcatori):
    """Sostituisce i marcatori di una traccia (lista già validata dal chiamante)."""
    assicura_audio_caricati()
    conn = get_connection()
    cur = conn.cursor()
    cur.execute(
        "UPDATE tracce_audio SET marcatori = %s WHERE id = %s",
        (json.dumps(marcatori, ensure_ascii=False) if marcatori else None, traccia_id),
    )
    conn.commit()
    cur.close()
    conn.close()



# ------------------------------------------------------------------
# QUERY COMPLETE PER LA DASHBOARD WEB (tutti i campi, nessun filtro)
# ------------------------------------------------------------------

def get_all_npc_full():
    conn = get_connection()
    cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    cur.execute(
        """SELECT npc.*, fazioni.nome as fazione_nome, locations.nome as location_nome,
                  locations.visibile_giocatrice as location_visibile
           FROM npc
                    LEFT JOIN fazioni ON npc.fazione_id = fazioni.id
                    LEFT JOIN locations ON npc.location_attuale_id = locations.id
           ORDER BY npc.nome"""
    )
    rows = cur.fetchall()
    cur.close()
    conn.close()
    return _dictify(rows)


def get_npc_full(npc_id):
    conn = get_connection()
    cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    cur.execute(
        """SELECT npc.*, fazioni.nome as fazione_nome, locations.nome as location_nome,
                  locations.visibile_giocatrice as location_visibile
           FROM npc
                    LEFT JOIN fazioni ON npc.fazione_id = fazioni.id
                    LEFT JOIN locations ON npc.location_attuale_id = locations.id
           WHERE npc.id = %s""",
        (npc_id,)
    )
    row = cur.fetchone()
    if not row:
        cur.close()
        conn.close()
        return None
    npc = dict(row)
    cur.execute(
        """SELECT quest.id, quest.nome, quest.stato, quest.visibile_giocatrice,
                  quest_npc.ruolo_nella_quest
           FROM quest_npc JOIN quest ON quest_npc.quest_id = quest.id
           WHERE quest_npc.npc_id = %s""",
        (npc_id,)
    )
    npc["quest_collegate"] = _dictify(cur.fetchall())
    cur.close()
    conn.close()
    return npc


def get_all_fazioni_full():
    conn = get_connection()
    cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    cur.execute("SELECT * FROM fazioni ORDER BY nome")
    rows = cur.fetchall()
    cur.close()
    conn.close()
    return _dictify(rows)


def get_fazione_full(fazione_id):
    conn = get_connection()
    cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    cur.execute("SELECT * FROM fazioni WHERE id = %s", (fazione_id,))
    row = cur.fetchone()
    if not row:
        cur.close()
        conn.close()
        return None
    fazione = dict(row)
    cur.execute("SELECT id, nome, stato, visibile_giocatrice FROM npc WHERE fazione_id = %s ORDER BY nome", (fazione_id,))
    fazione["membri"] = _dictify(cur.fetchall())
    cur.execute("SELECT id, nome, visibile_giocatrice FROM locations WHERE fazione_controllante_id = %s ORDER BY nome", (fazione_id,))
    fazione["territori"] = _dictify(cur.fetchall())
    cur.close()
    conn.close()
    return fazione


def get_all_quest_full(solo_luoghi_visibili=False):
    """Con solo_luoghi_visibili=True (vista giocatrice) i nomi dei luoghi
    ancora nascosti non compaiono tra quelli dell'incarico."""
    assicura_quest_locations()
    conn = get_connection()
    cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    filtro_luoghi = " AND locations.visibile_giocatrice = 1" if solo_luoghi_visibili else ""
    aggregazione_luoghi = "GROUP_CONCAT(locations.nome, ', ')" if is_sqlite() else "STRING_AGG(locations.nome, ', ' ORDER BY locations.nome)"
    cur.execute(
        f"""SELECT quest.*,
                   MIN(locations.nome) as location_nome,
                   {aggregazione_luoghi} as location_nomi
            FROM quest
            LEFT JOIN quest_locations ON quest_locations.quest_id = quest.id
            LEFT JOIN locations ON quest_locations.location_id = locations.id{filtro_luoghi}
            GROUP BY quest.id
            ORDER BY
                CASE quest.stato WHEN 'attiva' THEN 0 ELSE 1 END,
                CASE quest.tipo WHEN 'main' THEN 0 ELSE 1 END,
                quest.nome"""
    )
    rows = cur.fetchall()
    cur.close()
    conn.close()
    return _dictify(rows)


def get_quest_full(quest_id):
    assicura_quest_locations()
    conn = get_connection()
    cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    cur.execute(
        """SELECT quest.*, locations.nome as location_nome
           FROM quest LEFT JOIN locations ON quest.location_id = locations.id
           WHERE quest.id = %s""",
        (quest_id,)
    )
    row = cur.fetchone()
    if not row:
        cur.close()
        conn.close()
        return None
    quest = dict(row)
    cur.execute(
        """SELECT locations.*
           FROM quest_locations
           JOIN locations ON quest_locations.location_id = locations.id
           WHERE quest_locations.quest_id = %s
           ORDER BY locations.nome""",
        (quest_id,),
    )
    quest["locations_collegate"] = _dictify(cur.fetchall())
    quest["location_ids"] = [l["id"] for l in quest["locations_collegate"]]
    quest["location_nomi"] = ", ".join(l["nome"] for l in quest["locations_collegate"])
    cur.execute(
        """SELECT npc.id, npc.nome, npc.stato, npc.visibile_giocatrice,
                  quest_npc.ruolo_nella_quest
           FROM quest_npc JOIN npc ON quest_npc.npc_id = npc.id
           WHERE quest_npc.quest_id = %s""",
        (quest_id,)
    )
    quest["npc_coinvolti"] = _dictify(cur.fetchall())
    cur.close()
    conn.close()
    return quest


def get_all_locations_full():
    conn = get_connection()
    cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    cur.execute(
        """SELECT locations.*, fazioni.nome as fazione_nome
           FROM locations LEFT JOIN fazioni ON locations.fazione_controllante_id = fazioni.id
           ORDER BY locations.nome"""
    )
    rows = cur.fetchall()
    cur.close()
    conn.close()
    return _dictify(rows)


def get_location_full(location_id):
    assicura_quest_locations()
    conn = get_connection()
    cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    cur.execute(
        """SELECT locations.*, fazioni.nome as fazione_nome
           FROM locations LEFT JOIN fazioni ON locations.fazione_controllante_id = fazioni.id
           WHERE locations.id = %s""",
        (location_id,)
    )
    row = cur.fetchone()
    if not row:
        cur.close()
        conn.close()
        return None
    location = dict(row)
    cur.execute("SELECT id, nome, stato, visibile_giocatrice FROM npc WHERE location_attuale_id = %s ORDER BY nome", (location_id,))
    location["npc_presenti"] = _dictify(cur.fetchall())
    cur.execute(
        """SELECT DISTINCT quest.id, quest.nome, quest.stato, quest.visibile_giocatrice
           FROM quest
           LEFT JOIN quest_locations ON quest_locations.quest_id = quest.id
           WHERE quest.location_id = %s OR quest_locations.location_id = %s
           ORDER BY quest.nome""",
        (location_id, location_id),
    )
    location["quest_collegate"] = _dictify(cur.fetchall())
    cur.execute(
        "SELECT id, sessione, riassunto FROM eventi WHERE location_id = %s ORDER BY sessione DESC",
        (location_id,)
    )
    location["eventi_qui"] = _dictify(cur.fetchall())
    cur.close()
    conn.close()
    return location


def get_all_eventi():
    conn = get_connection()
    cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    cur.execute(
        """SELECT eventi.*, locations.nome as location_nome
           FROM eventi LEFT JOIN locations ON eventi.location_id = locations.id
           ORDER BY eventi.sessione DESC, eventi.id DESC"""
    )
    rows = cur.fetchall()
    cur.close()
    conn.close()
    return _dictify(rows)


def get_all_fatti():
    conn = get_connection()
    cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    cur.execute("SELECT * FROM fatti_accertati ORDER BY sessione DESC, id DESC")
    rows = cur.fetchall()
    cur.close()
    conn.close()
    return _dictify(rows)


# Riferimenti da sistemare prima di cancellare un record: le chiavi esterne
# senza ON DELETE farebbero fallire la cancellazione. I legami incarico-personaggio
# si cancellano; i riferimenti "dove si trova / a chi appartiene" si svuotano,
# così personaggi, eventi e tracce restano, solo senza quel collegamento.
# (quest_locations, sfondi_location e scene_indagine si arrangiano già da sole.)
_PULIZIA_PRIMA_DI_ELIMINARE = {
    "quest": [
        "DELETE FROM quest_npc WHERE quest_id = %s",
        "UPDATE tracce_audio SET quest_id = NULL WHERE quest_id = %s",
    ],
    "npc": [
        "DELETE FROM quest_npc WHERE npc_id = %s",
    ],
    "locations": [
        "UPDATE npc SET location_attuale_id = NULL WHERE location_attuale_id = %s",
        "UPDATE quest SET location_id = NULL WHERE location_id = %s",
        "UPDATE eventi SET location_id = NULL WHERE location_id = %s",
        "UPDATE tracce_audio SET location_id = NULL WHERE location_id = %s",
        "UPDATE pg_stato SET location_attuale_id = NULL WHERE location_attuale_id = %s",
        "UPDATE locations SET location_padre_id = NULL WHERE location_padre_id = %s",
    ],
    "fazioni": [
        "UPDATE npc SET fazione_id = NULL WHERE fazione_id = %s",
        "UPDATE locations SET fazione_controllante_id = NULL WHERE fazione_controllante_id = %s",
    ],
}


def delete_record(tabella, record_id):
    """Cancellazione generica per id, usata dalle route di delete della dashboard."""
    tabelle_consentite = {"npc", "fazioni", "locations", "quest", "eventi", "fatti_accertati"}
    if tabella not in tabelle_consentite:
        raise ValueError(f"Tabella non consentita: {tabella}")
    conn = get_connection()
    cur = conn.cursor()
    # Tutto nella stessa transazione: se la cancellazione fallisce, anche la
    # pulizia dei riferimenti viene annullata.
    for query in _PULIZIA_PRIMA_DI_ELIMINARE.get(tabella, []):
        cur.execute(query, (record_id,))
    cur.execute(f"DELETE FROM {tabella} WHERE id = %s", (record_id,))
    conn.commit()
    cur.close()
    conn.close()


def get_stats_riepilogo(solo_visibili=False):
    """Numeri di riepilogo per la home della dashboard.

    Con solo_visibili=True (modalità giocatrice) i conteggi contano solo
    gli elementi con visibile_giocatrice = 1, coerentemente con quanto
    mostrato nelle liste dell'interfaccia giocatrice.
    """
    conn = get_connection()
    cur = conn.cursor()

    def scalare(query):
        cur.execute(query)
        return cur.fetchone()[0]

    filtro_npc = " AND visibile_giocatrice = 1" if solo_visibili else ""
    filtro_quest = " AND visibile_giocatrice = 1" if solo_visibili else ""
    filtro_locations = " WHERE visibile_giocatrice = 1" if solo_visibili else ""

    stats = {
        "npc_totali": scalare(f"SELECT COUNT(*) FROM npc WHERE 1=1{filtro_npc}"),
        "npc_vivi": scalare(f"SELECT COUNT(*) FROM npc WHERE stato = 'vivo'{filtro_npc}"),
        "quest_attive": scalare(f"SELECT COUNT(*) FROM quest WHERE stato = 'attiva'{filtro_quest}"),
        "quest_completate": scalare(f"SELECT COUNT(*) FROM quest WHERE stato = 'completata'{filtro_quest}"),
        "fazioni_totali": scalare("SELECT COUNT(*) FROM fazioni WHERE attiva = 1"),
        "locations_totali": scalare(f"SELECT COUNT(*) FROM locations{filtro_locations}"),
        "sessioni_giocate": scalare("SELECT COALESCE(MAX(sessione), 0) FROM eventi"),
    }
    cur.close()
    conn.close()
    return stats


def get_home_dashboard_data(solo_visibili=False):
    """Dati della home in un solo giro DB.

    La home e' la pagina piu vista: evitare molte aperture/pre-ping di
    connessione riduce parecchio la latenza percepita su Render/Supabase.
    """
    assicura_quest_locations()
    conn = get_connection()
    cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)

    filtro_npc = " AND visibile_giocatrice = 1" if solo_visibili else ""
    filtro_quest = " AND visibile_giocatrice = 1" if solo_visibili else ""
    filtro_locations = " WHERE visibile_giocatrice = 1" if solo_visibili else ""
    filtro_indagini = " AND visibile_giocatrice = TRUE" if solo_visibili else ""
    filtro_npc_join = " AND npc.visibile_giocatrice = 1" if solo_visibili else ""
    filtro_quest_join = " AND quest.visibile_giocatrice = 1" if solo_visibili else ""

    # Tutti i conteggi in un'unica query: ogni query è un viaggio di rete
    # verso il database, e qui erano dieci.
    conteggi = {
        "npc_totali": f"SELECT COUNT(*) FROM npc WHERE 1=1{filtro_npc}",
        "npc_vivi": f"SELECT COUNT(*) FROM npc WHERE stato = 'vivo'{filtro_npc}",
        "quest_attive": f"SELECT COUNT(*) FROM quest WHERE stato = 'attiva'{filtro_quest}",
        "quest_completate": f"SELECT COUNT(*) FROM quest WHERE stato = 'completata'{filtro_quest}",
        "fazioni_totali": "SELECT COUNT(*) FROM fazioni WHERE attiva = 1",
        "locations_totali": f"SELECT COUNT(*) FROM locations{filtro_locations}",
        "sessioni_giocate": "SELECT COALESCE(MAX(sessione), 0) FROM eventi",
        "indagini_aperte_totale": f"SELECT COUNT(*) FROM indagini WHERE attiva = TRUE{filtro_indagini}",
        "npc_critici_totale": f"""SELECT COUNT(*) FROM npc
                                  WHERE stato = 'vivo'
                                    AND COALESCE(livello_contaminazione, 0) > 0{filtro_npc}""",
    }
    cur.execute("SELECT " + ", ".join(f"({query}) AS {nome}" for nome, query in conteggi.items()))
    stats = dict(cur.fetchone())
    indagini_aperte_totale = stats.pop("indagini_aperte_totale")
    npc_critici_totale = stats.pop("npc_critici_totale")
    quest_attive_totale = stats["quest_attive"]

    cur.execute("SELECT * FROM eventi ORDER BY sessione DESC, id DESC LIMIT 6")
    eventi_recenti = _dictify(cur.fetchall())

    # In vista giocatrice i luoghi ancora nascosti non si nominano nemmeno
    # accanto a incarichi e personaggi visibili.
    filtro_luoghi = " AND locations.visibile_giocatrice = 1" if solo_visibili else ""
    aggregazione_luoghi = "GROUP_CONCAT(locations.nome, ', ')" if is_sqlite() else "STRING_AGG(locations.nome, ', ' ORDER BY locations.nome)"
    cur.execute(
        f"""SELECT quest.*,
                   MIN(locations.nome) AS location_nome,
                   {aggregazione_luoghi} AS location_nomi
            FROM quest
            LEFT JOIN quest_locations ON quest_locations.quest_id = quest.id
            LEFT JOIN locations ON quest_locations.location_id = locations.id{filtro_luoghi}
            WHERE quest.stato = 'attiva'{filtro_quest_join}
            GROUP BY quest.id
            ORDER BY CASE quest.tipo WHEN 'main' THEN 0 ELSE 1 END, quest.nome
            LIMIT 4"""
    )
    quest_attive = _dictify(cur.fetchall())

    cur.execute(
        f"""SELECT * FROM indagini
            WHERE attiva = TRUE{filtro_indagini}
            ORDER BY id DESC
            LIMIT 4"""
    )
    indagini_aperte = _dictify(cur.fetchall())

    cur.execute(
        f"""SELECT npc.*, locations.nome AS location_nome
            FROM npc
            LEFT JOIN locations ON npc.location_attuale_id = locations.id{filtro_luoghi}
            WHERE npc.stato = 'vivo'
              AND COALESCE(npc.livello_contaminazione, 0) > 0{filtro_npc_join}
            ORDER BY COALESCE(npc.livello_contaminazione, 0) DESC, COALESCE(npc.ultima_apparizione_sessione, 0) DESC
            LIMIT 4"""
    )
    npc_critici = _dictify(cur.fetchall())

    cur.close()
    conn.close()

    return {
        "stats": stats,
        "eventi_recenti": eventi_recenti,
        "dashboard": {
            "quest_attive": quest_attive,
            "quest_attive_totale": quest_attive_totale,
            "indagini_aperte": indagini_aperte,
            "indagini_aperte_totale": indagini_aperte_totale,
            "npc_critici": npc_critici,
            "npc_critici_totale": npc_critici_totale,
        },
    }


# ------------------------------------------------------------------
# QUERY DI SCRITTURA (per popolare/aggiornare)
# ------------------------------------------------------------------

def upsert_fazione(nome, **kwargs):
    _valida_nomi_colonna(kwargs)
    _normalizza_valori(kwargs)
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("SELECT id FROM fazioni WHERE nome = %s", (nome,))
    existing = cur.fetchone()
    if existing:
        if kwargs:
            set_clause = ", ".join(f"{k} = %s" for k in kwargs)
            cur.execute(f"UPDATE fazioni SET {set_clause} WHERE nome = %s", (*kwargs.values(), nome))
    else:
        cols = ", ".join(["nome"] + list(kwargs.keys()))
        placeholders = ", ".join(["%s"] * (1 + len(kwargs)))
        cur.execute(f"INSERT INTO fazioni ({cols}) VALUES ({placeholders})", (nome, *kwargs.values()))
    conn.commit()
    cur.close()
    conn.close()


def upsert_location(nome, **kwargs):
    _valida_nomi_colonna(kwargs)
    _normalizza_valori(kwargs)
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("SELECT id FROM locations WHERE nome = %s", (nome,))
    existing = cur.fetchone()
    if existing:
        if kwargs:
            set_clause = ", ".join(f"{k} = %s" for k in kwargs)
            cur.execute(f"UPDATE locations SET {set_clause} WHERE nome = %s", (*kwargs.values(), nome))
    else:
        cols = ", ".join(["nome"] + list(kwargs.keys()))
        placeholders = ", ".join(["%s"] * (1 + len(kwargs)))
        cur.execute(f"INSERT INTO locations ({cols}) VALUES ({placeholders})", (nome, *kwargs.values()))
    conn.commit()
    cur.close()
    conn.close()


def upsert_npc(nome, **kwargs):
    _valida_nomi_colonna(kwargs)
    _normalizza_valori(kwargs)
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("SELECT id FROM npc WHERE nome = %s", (nome,))
    existing = cur.fetchone()
    if existing:
        if kwargs:
            set_clause = ", ".join(f"{k} = %s" for k in kwargs)
            cur.execute(f"UPDATE npc SET {set_clause} WHERE nome = %s", (*kwargs.values(), nome))
        npc_id = existing[0]
    else:
        cols = ", ".join(["nome"] + list(kwargs.keys()))
        placeholders = ", ".join(["%s"] * (1 + len(kwargs)))
        cur.execute(
            f"INSERT INTO npc ({cols}) VALUES ({placeholders}) RETURNING id",
            (nome, *kwargs.values())
        )
        npc_id = cur.fetchone()[0]
    conn.commit()
    cur.close()
    conn.close()
    return npc_id


class NomeDuplicato(Exception):
    """Il nome scelto appartiene già a un'altra voce della stessa tabella."""


_TABELLE_CON_NOME = {"npc", "fazioni", "locations", "quest"}


def _aggiorna_per_id(tabella, record_id, nome, kwargs):
    """Aggiorna una voce individuandola per id, nome compreso.

    Le upsert_* cercano per nome: usate per modificare una scheda, un cambio di
    nome creava un doppione (o sovrascriveva la voce omonima) lasciando intatta
    la scheda che si stava modificando. Solleva NomeDuplicato se il nuovo nome
    è già di un'altra voce."""
    if tabella not in _TABELLE_CON_NOME:
        raise ValueError(f"Tabella non consentita: {tabella}")
    _valida_nomi_colonna(kwargs)
    _normalizza_valori(kwargs)
    conn = get_connection()
    cur = conn.cursor()
    try:
        cur.execute(f"SELECT id FROM {tabella} WHERE nome = %s AND id <> %s", (nome, record_id))
        if cur.fetchone():
            raise NomeDuplicato(nome)
        set_clause = ", ".join(["nome = %s"] + [f"{k} = %s" for k in kwargs])
        cur.execute(f"UPDATE {tabella} SET {set_clause} WHERE id = %s",
                    (nome, *kwargs.values(), record_id))
        conn.commit()
    finally:
        cur.close()
        conn.close()
    return record_id


def update_npc(npc_id, nome, **kwargs):
    return _aggiorna_per_id("npc", npc_id, nome, kwargs)


def update_fazione(fazione_id, nome, **kwargs):
    return _aggiorna_per_id("fazioni", fazione_id, nome, kwargs)


def update_location(location_id, nome, **kwargs):
    return _aggiorna_per_id("locations", location_id, nome, kwargs)


def update_quest(quest_id, nome, **kwargs):
    return _aggiorna_per_id("quest", quest_id, nome, kwargs)


def esiste_nome(tabella, nome):
    """True se in tabella c'è già una voce con questo nome."""
    if tabella not in _TABELLE_CON_NOME:
        raise ValueError(f"Tabella non consentita: {tabella}")
    conn = get_connection()
    cur = conn.cursor()
    cur.execute(f"SELECT 1 FROM {tabella} WHERE nome = %s", (nome,))
    trovato = cur.fetchone() is not None
    cur.close()
    conn.close()
    return trovato


def upsert_quest(nome, **kwargs):
    _valida_nomi_colonna(kwargs)
    _normalizza_valori(kwargs)
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("SELECT id FROM quest WHERE nome = %s", (nome,))
    existing = cur.fetchone()
    if existing:
        if kwargs:
            set_clause = ", ".join(f"{k} = %s" for k in kwargs)
            cur.execute(f"UPDATE quest SET {set_clause} WHERE nome = %s", (*kwargs.values(), nome))
        quest_id = existing[0]
    else:
        cols = ", ".join(["nome"] + list(kwargs.keys()))
        placeholders = ", ".join(["%s"] * (1 + len(kwargs)))
        cur.execute(
            f"INSERT INTO quest ({cols}) VALUES ({placeholders}) RETURNING id",
            (nome, *kwargs.values())
        )
        quest_id = cur.fetchone()[0]
    conn.commit()
    cur.close()
    conn.close()
    return quest_id


def link_npc_quest(quest_id, npc_id, ruolo_nella_quest=None):
    conn = get_connection()
    cur = conn.cursor()
    cur.execute(
        """INSERT INTO quest_npc (quest_id, npc_id, ruolo_nella_quest)
           VALUES (%s, %s, %s)
               ON CONFLICT (quest_id, npc_id) DO UPDATE SET ruolo_nella_quest = excluded.ruolo_nella_quest""",
        (quest_id, npc_id, ruolo_nella_quest)
    )
    conn.commit()
    cur.close()
    conn.close()


def get_evento(evento_id):
    conn = get_connection()
    cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    cur.execute("SELECT * FROM eventi WHERE id = %s", (evento_id,))
    row = cur.fetchone()
    cur.close()
    conn.close()
    return dict(row) if row else None


def update_evento(evento_id, sessione, riassunto, conseguenze_attive=None, location_id=None):
    conn = get_connection()
    cur = conn.cursor()
    cur.execute(
        """UPDATE eventi SET sessione = %s, riassunto = %s, conseguenze_attive = %s, location_id = %s
           WHERE id = %s""",
        (sessione, riassunto, conseguenze_attive, location_id, evento_id)
    )
    conn.commit()
    cur.close()
    conn.close()


def get_note_master_per_sessione():
    """Sessioni della Cronaca con le note riservate al Master.

    Usata SOLO dalla pagina /master/note: le note non vanno lette altrove,
    così non finiscono mai in una pagina servita alla giocatrice.
    [{"sessione", "riassunti": [..], "nota": {ramo_giocato, note, aggiornato} | None}]
    """
    conn = get_connection()
    cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    cur.execute("SELECT sessione, riassunto FROM eventi ORDER BY sessione DESC, id")
    eventi = _dictify(cur.fetchall())
    cur.execute("SELECT sessione, ramo_giocato, note, aggiornato FROM note_master")
    note = {r["sessione"]: dict(r) for r in cur.fetchall()}
    cur.close()
    conn.close()
    riassunti = {}
    for e in eventi:
        riassunti.setdefault(e["sessione"], []).append(e["riassunto"])
    sessioni = sorted(set(riassunti) | set(note), reverse=True)
    return [
        {"sessione": s, "riassunti": riassunti.get(s, []), "nota": note.get(s)}
        for s in sessioni
    ]


def upsert_note_master(sessione, ramo_giocato=None, note=None):
    conn = get_connection()
    cur = conn.cursor()
    cur.execute(
        """INSERT INTO note_master (sessione, ramo_giocato, note)
           VALUES (%s, %s, %s)
           ON CONFLICT (sessione) DO UPDATE SET
               ramo_giocato = EXCLUDED.ramo_giocato,
               note = EXCLUDED.note,
               aggiornato = CURRENT_TIMESTAMP""",
        (sessione, ramo_giocato, note)
    )
    conn.commit()
    cur.close()
    conn.close()


def add_evento(sessione, riassunto, conseguenze_attive=None, location_id=None):
    conn = get_connection()
    cur = conn.cursor()
    cur.execute(
        """INSERT INTO eventi (sessione, riassunto, conseguenze_attive, location_id)
           VALUES (%s, %s, %s, %s)""",
        (sessione, riassunto, conseguenze_attive, location_id)
    )
    conn.commit()
    cur.close()
    conn.close()


def set_pg_stato(**kwargs):
    _valida_nomi_colonna(kwargs)
    _normalizza_valori(kwargs)
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("SELECT id FROM pg_stato WHERE id = 1")
    existing = cur.fetchone()
    if existing:
        if kwargs:
            set_clause = ", ".join(f"{k} = %s" for k in kwargs)
            cur.execute(f"UPDATE pg_stato SET {set_clause} WHERE id = 1", tuple(kwargs.values()))
    else:
        cols = ", ".join(["id"] + list(kwargs.keys()))
        placeholders = ", ".join(["%s"] * (1 + len(kwargs)))
        cur.execute(f"INSERT INTO pg_stato ({cols}) VALUES ({placeholders})", (1, *kwargs.values()))
    conn.commit()
    cur.close()
    conn.close()


def add_fatto_accertato(descrizione, sessione=None, rilevanza='media', note=None):
    conn = get_connection()
    cur = conn.cursor()
    cur.execute(
        """INSERT INTO fatti_accertati (descrizione, sessione, rilevanza, note)
           VALUES (%s, %s, %s, %s)""",
        (descrizione, sessione, rilevanza, note)
    )
    conn.commit()
    cur.close()
    conn.close()


def get_sessione_completata(numero_sessione):
    """True/False se la sessione è marcata come completata.
    Se non esiste ancora una riga (sessione mai toccata), default False."""
    conn = get_connection()
    cur = conn.cursor()
    cur.execute(
        "SELECT completata FROM sessioni_copioni WHERE numero_sessione = %s",
        (numero_sessione,),
    )
    row = cur.fetchone()
    cur.close()
    conn.close()
    return bool(row[0]) if row else False


def get_sessioni_completate_map():
    """Dict {numero_sessione: bool} per TUTTE le sessioni che hanno una riga
    nella tabella. Comodo per l'indice, per non fare una query per ogni
    sessione elencata (N+1 query)."""
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("SELECT numero_sessione, completata FROM sessioni_copioni")
    rows = cur.fetchall()
    cur.close()
    conn.close()
    return {r[0]: bool(r[1]) for r in rows}


def set_sessione_completata(numero_sessione, completata):
    conn = get_connection()
    cur = conn.cursor()
    cur.execute(
        """INSERT INTO sessioni_copioni (numero_sessione, completata)
           VALUES (%s, %s)
               ON CONFLICT (numero_sessione) DO UPDATE SET completata = excluded.completata""",
        (numero_sessione, 1 if completata else 0),
    )
    conn.commit()
    cur.close()
    conn.close()


def get_sessioni_testi_db():
    """{numero_sessione: testo_md} di tutte le sessioni salvate nel DB, in una
    sola query (prima: una per l'elenco più una per ogni sessione)."""
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("SELECT numero_sessione, testo_md FROM sessioni_copioni WHERE testo_md IS NOT NULL")
    rows = cur.fetchall()
    cur.close()
    conn.close()
    return {r[0]: r[1] for r in rows}


def get_sessione_testo(numero_sessione):
    conn = get_connection()
    cur = conn.cursor()
    cur.execute(
        "SELECT testo_md FROM sessioni_copioni WHERE numero_sessione = %s",
        (numero_sessione,),
    )
    row = cur.fetchone()
    cur.close()
    conn.close()
    return row[0] if row else None


def upsert_sessione_testo(numero_sessione, testo_md):
    conn = get_connection()
    cur = conn.cursor()
    cur.execute(
        """INSERT INTO sessioni_copioni (numero_sessione, testo_md, data_modifica)
           VALUES (%s, %s, NOW())
               ON CONFLICT (numero_sessione) DO UPDATE SET 
                  testo_md = excluded.testo_md,
                  data_modifica = NOW()""",
        (numero_sessione, testo_md),
    )
    conn.commit()
    cur.close()
    conn.close()


def get_all_sessioni_db():
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("SELECT numero_sessione FROM sessioni_copioni WHERE testo_md IS NOT NULL")
    rows = cur.fetchall()
    cur.close()
    conn.close()
    return [r[0] for r in rows]


def get_npc_visibile(npc_id):
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("SELECT visibile_giocatrice FROM npc WHERE id = %s", (npc_id,))
    row = cur.fetchone()
    cur.close()
    conn.close()
    return bool(row[0]) if row else False


def set_npc_visibile(npc_id, visibile):
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("UPDATE npc SET visibile_giocatrice = %s WHERE id = %s", (1 if visibile else 0, npc_id))
    conn.commit()
    cur.close()
    conn.close()


def get_location_visibile(location_id):
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("SELECT visibile_giocatrice FROM locations WHERE id = %s", (location_id,))
    row = cur.fetchone()
    cur.close()
    conn.close()
    return bool(row[0]) if row else False


def set_location_visibile(location_id, visibile):
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("UPDATE locations SET visibile_giocatrice = %s WHERE id = %s", (1 if visibile else 0, location_id))
    conn.commit()
    cur.close()
    conn.close()


def get_quest_visibile(quest_id):
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("SELECT visibile_giocatrice FROM quest WHERE id = %s", (quest_id,))
    row = cur.fetchone()
    cur.close()
    conn.close()
    return bool(row[0]) if row else False


def set_quest_visibile(quest_id, visibile):
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("UPDATE quest SET visibile_giocatrice = %s WHERE id = %s", (1 if visibile else 0, quest_id))
    conn.commit()
    cur.close()
    conn.close()


def _assicura_tabella_sicurezza(cur):
    """Crea impostazioni_sicurezza se manca (i db creati con schemi vecchi non la hanno)."""
    cur.execute(
        """CREATE TABLE IF NOT EXISTS impostazioni_sicurezza (
            id INTEGER PRIMARY KEY,
            password_master TEXT
        )"""
    )


def get_password_master():
    conn = get_connection()
    cur = conn.cursor()
    _assicura_tabella_sicurezza(cur)
    cur.execute("SELECT password_master FROM impostazioni_sicurezza WHERE id = 1")
    row = cur.fetchone()
    cur.close()
    conn.close()
    return row[0] if row else None


def set_password_master(password_hash):
    conn = get_connection()
    cur = conn.cursor()
    _assicura_tabella_sicurezza(cur)
    cur.execute("SELECT id FROM impostazioni_sicurezza WHERE id = 1")
    if cur.fetchone():
        cur.execute("UPDATE impostazioni_sicurezza SET password_master = %s WHERE id = 1", (password_hash,))
    else:
        cur.execute("INSERT INTO impostazioni_sicurezza (id, password_master) VALUES (1, %s)", (password_hash,))
    conn.commit()
    cur.close()
    conn.close()


# ------------------------------------------------------------------
# INDAGINI
# ------------------------------------------------------------------

def get_all_indagini(solo_visibili=False):
    conn = get_connection()
    cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    if solo_visibili:
        cur.execute("SELECT * FROM indagini WHERE visibile_giocatrice = TRUE ORDER BY id DESC")
    else:
        cur.execute("SELECT * FROM indagini ORDER BY id DESC")
    rows = cur.fetchall()
    cur.close()
    conn.close()
    return _dictify(rows)


def get_indagine(indagine_id):
    conn = get_connection()
    cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    cur.execute("SELECT * FROM indagini WHERE id = %s", (indagine_id,))
    row = cur.fetchone()
    cur.close()
    conn.close()
    return dict(row) if row else None


def add_indagine(titolo, descrizione=None, attiva=True, visibile_giocatrice=False):
    conn = get_connection()
    cur = conn.cursor()
    cur.execute(
        "INSERT INTO indagini (titolo, descrizione, attiva, visibile_giocatrice) VALUES (%s, %s, %s, %s) RETURNING id",
        (titolo, descrizione, attiva, visibile_giocatrice),
    )
    new_id = cur.fetchone()[0]
    conn.commit()
    cur.close()
    conn.close()
    return new_id


def update_indagine(indagine_id, **kwargs):
    if not kwargs:
        return
    _valida_nomi_colonna(kwargs)
    _normalizza_valori(kwargs)
    cols = ", ".join(f"{k} = %s" for k in kwargs)
    vals = list(kwargs.values()) + [indagine_id]
    conn = get_connection()
    cur = conn.cursor()
    cur.execute(f"UPDATE indagini SET {cols} WHERE id = %s", vals)
    conn.commit()
    cur.close()
    conn.close()


def delete_indagine(indagine_id):
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("DELETE FROM indagini WHERE id = %s", (indagine_id,))
    conn.commit()
    cur.close()
    conn.close()


def get_nodi_indagine(indagine_id):
    conn = get_connection()
    cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    cur.execute(
        "SELECT * FROM nodi_indagine WHERE indagine_id = %s ORDER BY numero_nodo",
        (indagine_id,),
    )
    rows = cur.fetchall()
    cur.close()
    conn.close()
    return _dictify(rows)


def get_nodo(nodo_id):
    conn = get_connection()
    cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    cur.execute("SELECT * FROM nodi_indagine WHERE id = %s", (nodo_id,))
    row = cur.fetchone()
    cur.close()
    conn.close()
    return dict(row) if row else None


def calcola_profondita_nodi(indagine_id):
    """Restituisce {nodo_id: livello_sfx} con profondità massima dal DAG, cap a 3.
    Nodi isolati (senza genitori né figli) ricevono livello 1."""
    from collections import deque
    nodi = get_nodi_indagine(indagine_id)
    collegamenti = get_collegamenti(indagine_id)
    if not nodi:
        return {}
    nodo_ids = [n["id"] for n in nodi]
    figli_di = {}
    genitori_di = {}
    for c in collegamenti:
        pid, fid = c["nodo_genitore_id"], c["nodo_figlio_id"]
        figli_di.setdefault(pid, []).append(fid)
        genitori_di.setdefault(fid, []).append(pid)
    # Kahn topological sort
    in_degree = {nid: len(genitori_di.get(nid, [])) for nid in nodo_ids}
    queue = deque(nid for nid in nodo_ids if in_degree[nid] == 0)
    topo_order = []
    while queue:
        nid = queue.popleft()
        topo_order.append(nid)
        for fid in figli_di.get(nid, []):
            in_degree[fid] -= 1
            if in_degree[fid] == 0:
                queue.append(fid)
    profondita = {nid: 0 for nid in nodo_ids}
    for nid in nodo_ids:
        if nid not in genitori_di:
            profondita[nid] = 1
    for nid in topo_order:
        for fid in figli_di.get(nid, []):
            profondita[fid] = max(profondita[fid], profondita[nid] + 1)
    return {nid: min(max(profondita.get(nid, 1), 1), 3) for nid in nodo_ids}


def ricalcola_livelli_sfx(indagine_id, forza_tutti=False):
    """Ricalcola e aggiorna livello_sfx sui nodi non marcati come manuali.
    Con forza_tutti=True aggiorna anche quelli manuali."""
    livelli = calcola_profondita_nodi(indagine_id)
    if not livelli:
        return
    conn = get_connection()
    cur = conn.cursor()
    if forza_tutti:
        nodo_ids_da_aggiornare = list(livelli.keys())
    else:
        cur.execute(
            "SELECT id FROM nodi_indagine WHERE indagine_id = %s AND livello_sfx_manuale = FALSE",
            (indagine_id,),
        )
        nodo_ids_da_aggiornare = [r[0] for r in cur.fetchall()]
    for nid in nodo_ids_da_aggiornare:
        if nid in livelli:
            cur.execute(
                "UPDATE nodi_indagine SET livello_sfx = %s WHERE id = %s",
                (livelli[nid], nid),
            )
    conn.commit()
    cur.close()
    conn.close()


def ricalcola_livello_sfx_singolo(nodo_id):
    """Ricalcola e aggiorna livello_sfx per un solo nodo, resettando il flag manuale."""
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("SELECT indagine_id FROM nodi_indagine WHERE id = %s", (nodo_id,))
    row = cur.fetchone()
    cur.close()
    conn.close()
    if not row:
        return
    indagine_id = row[0]
    livelli = calcola_profondita_nodi(indagine_id)
    livello = livelli.get(nodo_id, 1)
    conn = get_connection()
    cur = conn.cursor()
    cur.execute(
        "UPDATE nodi_indagine SET livello_sfx = %s, livello_sfx_manuale = FALSE WHERE id = %s",
        (livello, nodo_id),
    )
    conn.commit()
    cur.close()
    conn.close()


def _aggiungi_colonne_mancanti(colonne):
    """Aggiunge le colonne [(tabella, colonna, definizione)] che mancano.

    ALTER TABLE ... ADD COLUMN IF NOT EXISTS prende un lock esclusivo sulla
    tabella anche quando la colonna c'è già: dentro una richiesta, che tiene
    i lock di lettura fino alla fine, due processi che lo fanno insieme vanno
    in deadlock. Quindi prima si guarda information_schema (nessun lock sulle
    tabelle) e si altera solo ciò che manca davvero. In quel caso la
    transazione di lettura in corso viene chiusa e ogni ALTER va in una
    transazione sua: chi aspetta un solo lock non può chiudere un ciclo."""
    conn = get_connection()
    cur = conn.cursor()
    tabelle = sorted({t for t, _, _ in colonne})
    cur.execute(
        """SELECT table_name, column_name FROM information_schema.columns
           WHERE table_schema = current_schema() AND table_name = ANY(%s)""",
        (tabelle,),
    )
    presenti = {(r[0], r[1]) for r in cur.fetchall()}
    mancanti = [(t, c, d) for t, c, d in colonne if (t, c) not in presenti]
    if mancanti:
        conn.commit()
        for tabella, colonna, definizione in mancanti:
            cur.execute(f"ALTER TABLE {tabella} ADD COLUMN IF NOT EXISTS {colonna} {definizione}")
            conn.commit()
    cur.close()
    conn.close()


def assicura_colonne_punti_interesse(force=False):
    """Aggiunge le colonne della lista "Da esaminare" sui database creati prima
    della funzione (sono anche in schema_postgres.sql). Cacheato per processo."""
    global _punto_interesse_assicurato
    if (_punto_interesse_assicurato and not force) or is_sqlite():
        return
    _aggiungi_colonne_mancanti([
        ("nodi_indagine", "punto_interesse", "TEXT"),
        ("scene_indagine", "punti_extra", "TEXT"),
        ("cronologie_indagine", "punti_extra_esaminati", "TEXT"),
        ("cronologie_indagine", "liste_mostrate", "TEXT"),
        ("cronologie_indagine", "spunti", "TEXT"),
    ])
    _punto_interesse_assicurato = True


def assicura_colonne_lavagna(force=False):
    """Aggiunge le colonne della lavagna indizi sui database creati prima
    della funzione (sono anche in schema_postgres.sql). Cacheato per processo."""
    global _lavagna_assicurata
    if (_lavagna_assicurata and not force) or is_sqlite():
        return
    _aggiungi_colonne_mancanti([
        ("scene_indagine", "lavagna", "BOOLEAN NOT NULL DEFAULT FALSE"),
        ("cronologie_indagine", "lavagna", "TEXT"),
        ("cronologie_indagine", "lavagna_versione", "INTEGER NOT NULL DEFAULT 0"),
        ("cronologie_indagine", "lavagna_aperta", "BOOLEAN NOT NULL DEFAULT FALSE"),
        # Scena "solo GIF": stessa famiglia di segni di scena della lavagna.
        ("scene_indagine", "solo_gif", "BOOLEAN NOT NULL DEFAULT FALSE"),
    ])
    _lavagna_assicurata = True


def get_lavagna(cronologia):
    """Stato grezzo della lavagna di una cronologia (dict), {} se assente."""
    raw = (cronologia or {}).get("lavagna")
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError:
            return {}
    return raw if isinstance(raw, dict) else {}


def add_nodo(indagine_id, numero_nodo, titolo, descrizione=None,
             immagine_url=None, regola_sblocco='TUTTI', tipo_speciale=None,
             punto_interesse=None):
    assicura_colonne_punti_interesse()
    conn = get_connection()
    cur = conn.cursor()
    cur.execute(
        """INSERT INTO nodi_indagine
           (indagine_id, numero_nodo, titolo, descrizione, immagine_url, regola_sblocco, tipo_speciale,
            punto_interesse)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s) RETURNING id""",
        (indagine_id, numero_nodo, titolo, descrizione, immagine_url, regola_sblocco, tipo_speciale,
         punto_interesse),
    )
    new_id = cur.fetchone()[0]
    conn.commit()
    cur.close()
    conn.close()
    ricalcola_livelli_sfx(indagine_id)
    return new_id


def update_nodo(nodo_id, **kwargs):
    if not kwargs:
        return
    _valida_nomi_colonna(kwargs)
    _normalizza_valori(kwargs)
    if "punto_interesse" in kwargs:
        assicura_colonne_punti_interesse()
    cols = ", ".join(f"{k} = %s" for k in kwargs)
    vals = list(kwargs.values()) + [nodo_id]
    conn = get_connection()
    cur = conn.cursor()
    cur.execute(f"UPDATE nodi_indagine SET {cols} WHERE id = %s", vals)
    conn.commit()
    cur.close()
    conn.close()


def delete_nodo(nodo_id):
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("DELETE FROM nodi_indagine WHERE id = %s", (nodo_id,))
    conn.commit()
    cur.close()
    conn.close()


def get_collegamenti(indagine_id):
    conn = get_connection()
    cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    cur.execute(
        "SELECT * FROM collegamenti_nodi WHERE indagine_id = %s ORDER BY id",
        (indagine_id,),
    )
    rows = cur.fetchall()
    cur.close()
    conn.close()
    return _dictify(rows)


def add_collegamento(indagine_id, nodo_genitore_id, nodo_figlio_id):
    conn = get_connection()
    cur = conn.cursor()
    cur.execute(
        """INSERT INTO collegamenti_nodi (indagine_id, nodo_genitore_id, nodo_figlio_id)
           VALUES (%s, %s, %s) RETURNING id""",
        (indagine_id, nodo_genitore_id, nodo_figlio_id),
    )
    new_id = cur.fetchone()[0]
    conn.commit()
    cur.close()
    conn.close()
    ricalcola_livelli_sfx(indagine_id)
    return new_id


def delete_collegamento(collegamento_id):
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("SELECT indagine_id FROM collegamenti_nodi WHERE id = %s", (collegamento_id,))
    row = cur.fetchone()
    indagine_id = row[0] if row else None
    cur.execute("DELETE FROM collegamenti_nodi WHERE id = %s", (collegamento_id,))
    conn.commit()
    cur.close()
    conn.close()
    if indagine_id:
        ricalcola_livelli_sfx(indagine_id)


# ------------------------------------------------------------------
# CRONOLOGIE INDAGINE
# ------------------------------------------------------------------

def get_cronologie_indagine(indagine_id):
    conn = get_connection()
    cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    cur.execute(
        "SELECT * FROM cronologie_indagine WHERE indagine_id = %s ORDER BY creata_il DESC",
        (indagine_id,),
    )
    rows = cur.fetchall()
    cur.close()
    conn.close()
    return _dictify(rows)


def get_cronologia_attiva(indagine_id):
    conn = get_connection()
    cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    cur.execute(
        "SELECT * FROM cronologie_indagine WHERE indagine_id = %s AND attiva = TRUE LIMIT 1",
        (indagine_id,),
    )
    row = cur.fetchone()
    cur.close()
    conn.close()
    return dict(row) if row else None


def get_nodi_con_stato(indagine_id, cronologia_id):
    """(nodi, stati) in una sola query: nodi come get_nodi_indagine, stati
    come get_stato_nodi_cronologia (solo per i nodi dell'indagine)."""
    if cronologia_id is None:
        return get_nodi_indagine(indagine_id), {}
    conn = get_connection()
    cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    cur.execute(
        """SELECT n.*, s.nodo_id AS stato__nodo_id, s.scoperto AS stato__scoperto,
                  s.sbloccato_manualmente AS stato__sbloccato_manualmente
           FROM nodi_indagine n
           LEFT JOIN stato_nodi_cronologia s ON s.nodo_id = n.id AND s.cronologia_id = %s
           WHERE n.indagine_id = %s
           ORDER BY n.numero_nodo""",
        (cronologia_id, indagine_id),
    )
    rows = cur.fetchall()
    cur.close()
    conn.close()
    nodi, stati = [], {}
    for row in _dictify(rows):
        nodo_stato = row.pop("stato__nodo_id")
        scoperto = row.pop("stato__scoperto")
        manuale = row.pop("stato__sbloccato_manualmente")
        if nodo_stato is not None:
            stati[nodo_stato] = {"scoperto": scoperto, "sbloccato_manualmente": manuale}
        nodi.append(row)
    return nodi, stati


def get_stato_nodi_cronologia(cronologia_id):
    """Ritorna {nodo_id: {scoperto, sbloccato_manualmente}} per la cronologia."""
    conn = get_connection()
    cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    cur.execute(
        "SELECT nodo_id, scoperto, sbloccato_manualmente FROM stato_nodi_cronologia WHERE cronologia_id = %s",
        (cronologia_id,),
    )
    rows = cur.fetchall()
    cur.close()
    conn.close()
    return {r["nodo_id"]: {"scoperto": r["scoperto"], "sbloccato_manualmente": r["sbloccato_manualmente"]} for r in rows}


def crea_cronologia(indagine_id, nome):
    """Crea una nuova cronologia attiva, disattivando quella corrente."""
    conn = get_connection()
    cur = conn.cursor()
    cur.execute(
        "UPDATE cronologie_indagine SET attiva = FALSE WHERE indagine_id = %s AND attiva = TRUE",
        (indagine_id,),
    )
    cur.execute(
        "INSERT INTO cronologie_indagine (indagine_id, nome, attiva) VALUES (%s, %s, TRUE) RETURNING id, nome, creata_il",
        (indagine_id, nome),
    )
    row = cur.fetchone()
    conn.commit()
    cur.close()
    conn.close()
    return {"id": row[0], "nome": row[1], "creata_il": row[2], "indagine_id": indagine_id, "attiva": True}


def disattiva_cronologia_attiva(indagine_id):
    """Imposta attiva=FALSE sulla cronologia corrente (reset lazy)."""
    conn = get_connection()
    cur = conn.cursor()
    cur.execute(
        "UPDATE cronologie_indagine SET attiva = FALSE WHERE indagine_id = %s AND attiva = TRUE",
        (indagine_id,),
    )
    conn.commit()
    cur.close()
    conn.close()


def attiva_cronologia(cronologia_id, indagine_id):
    """Switcha la cronologia attiva per l'indagine."""
    conn = get_connection()
    cur = conn.cursor()
    cur.execute(
        "UPDATE cronologie_indagine SET attiva = FALSE WHERE indagine_id = %s",
        (indagine_id,),
    )
    cur.execute(
        "UPDATE cronologie_indagine SET attiva = TRUE WHERE id = %s",
        (cronologia_id,),
    )
    conn.commit()
    cur.close()
    conn.close()


def elimina_cronologia(cronologia_id):
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("DELETE FROM cronologie_indagine WHERE id = %s", (cronologia_id,))
    conn.commit()
    cur.close()
    conn.close()


def rinomina_cronologia(cronologia_id, nome):
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("UPDATE cronologie_indagine SET nome = %s WHERE id = %s", (nome, cronologia_id))
    conn.commit()
    cur.close()
    conn.close()


def avanza_scena_cronologia(cronologia_id, nuova_scena):
    """Aggiorna scena_corrente per la cronologia — chiamato dal GM manualmente."""
    conn = get_connection()
    cur = conn.cursor()
    cur.execute(
        "UPDATE cronologie_indagine SET scena_corrente = %s WHERE id = %s",
        (nuova_scena, cronologia_id),
    )
    conn.commit()
    cur.close()
    conn.close()


def sblocca_nodo(nodo_id, manuale, cronologia_id):
    """Segna un nodo come scoperto in una cronologia.
    I figli diretti diventeranno BLOCCATO_VISIBILE per effetto di _calcola_stati_nodi —
    nessuna propagazione automatica: ogni sblocco è manuale."""
    conn = get_connection()
    cur = conn.cursor()

    cur.execute(
        """INSERT INTO stato_nodi_cronologia (cronologia_id, nodo_id, scoperto, sbloccato_manualmente)
           VALUES (%s, %s, TRUE, %s)
           ON CONFLICT (cronologia_id, nodo_id)
           DO UPDATE SET scoperto = TRUE, sbloccato_manualmente = %s""",
        (cronologia_id, nodo_id, manuale, manuale),
    )

    conn.commit()
    cur.close()
    conn.close()


def get_scene_gifs(indagine_id):
    """Restituisce {numero_scena: {"gif_url", "has_file", "versione"}} per
    un'indagine. "has_file" indica che l'immagine è salvata nel DB (gif_data);
    "versione" è un epoch usato come cache-buster negli URL."""
    assicura_colonne_lavagna()
    conn = get_connection()
    cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    cur.execute(
        f"""SELECT numero_scena, gif_url, location_id, lavagna, solo_gif,
                  (gif_data IS NOT NULL) AS has_file,
                  {_sql_epoch("gif_data_aggiornata")} AS versione
           FROM scene_indagine WHERE indagine_id = %s""",
        (indagine_id,),
    )
    rows = cur.fetchall()
    cur.close()
    conn.close()
    return {row["numero_scena"]: _info_gif_scena(row) for row in rows}


def _info_gif_scena(row):
    return {
        "gif_url": row["gif_url"],
        "location_id": row["location_id"],
        "lavagna": bool(row["lavagna"]),
        "solo_gif": bool(row["solo_gif"]),
        "has_file": row["has_file"],
        "versione": row["versione"],
    }


def upsert_scena_gif(indagine_id, numero_scena, gif_url):
    """Salva o aggiorna l'URL (esterno) di sfondo per una scena.
    Rimuove l'eventuale immagine caricata nel DB: URL e file sono alternativi."""
    conn = get_connection()
    cur = conn.cursor()
    gif_val = gif_url.strip() if gif_url and gif_url.strip() else None
    cur.execute(
        """INSERT INTO scene_indagine (indagine_id, numero_scena, gif_url)
           VALUES (%s, %s, %s)
           ON CONFLICT (indagine_id, numero_scena)
           DO UPDATE SET gif_url = EXCLUDED.gif_url,
                         gif_data = NULL,
                         gif_mime = NULL,
                         gif_data_aggiornata = NULL""",
        (indagine_id, numero_scena, gif_val),
    )
    conn.commit()
    cur.close()
    conn.close()


def get_scena_gif_file(indagine_id, numero_scena):
    """Restituisce (data, mime) dell'immagine salvata nel DB, o None."""
    conn = get_connection()
    cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    cur.execute(
        """SELECT gif_data, gif_mime FROM scene_indagine
           WHERE indagine_id = %s AND numero_scena = %s AND gif_data IS NOT NULL""",
        (indagine_id, numero_scena),
    )
    row = cur.fetchone()
    cur.close()
    conn.close()
    if not row:
        return None
    return bytes(row["gif_data"]), row["gif_mime"]


def set_scena_location(indagine_id, numero_scena, location_id):
    """Collega una scena a un luogo (None per scollegarla)."""
    conn = get_connection()
    cur = conn.cursor()
    cur.execute(
        """INSERT INTO scene_indagine (indagine_id, numero_scena, location_id)
           VALUES (%s, %s, %s)
           ON CONFLICT (indagine_id, numero_scena)
           DO UPDATE SET location_id = EXCLUDED.location_id""",
        (indagine_id, numero_scena, location_id),
    )
    conn.commit()
    cur.close()
    conn.close()


def get_punti_extra(indagine_id):
    """Voci "esca" della lista Da esaminare, per scena: cose che si possono
    guardare ma non nascondono indizi. {numero_scena: [etichetta, ...]}"""
    assicura_colonne_punti_interesse()
    conn = get_connection()
    cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    cur.execute(
        "SELECT numero_scena, punti_extra FROM scene_indagine WHERE indagine_id = %s AND punti_extra IS NOT NULL",
        (indagine_id,),
    )
    rows = cur.fetchall()
    cur.close()
    conn.close()
    out = {}
    for row in rows:
        voci = _voci_punti_extra(row["punti_extra"])
        if voci:
            out[row["numero_scena"]] = voci
    return out


def _voci_punti_extra(testo):
    return [r.strip() for r in (testo or "").splitlines() if r.strip()]


def set_punti_extra_scena(indagine_id, numero_scena, testo):
    """Salva le voci esca di una scena (una per riga)."""
    assicura_colonne_punti_interesse()
    testo = (testo or "").strip() or None
    conn = get_connection()
    cur = conn.cursor()
    cur.execute(
        """INSERT INTO scene_indagine (indagine_id, numero_scena, punti_extra)
           VALUES (%s, %s, %s)
           ON CONFLICT (indagine_id, numero_scena)
           DO UPDATE SET punti_extra = EXCLUDED.punti_extra""",
        (indagine_id, numero_scena, testo),
    )
    conn.commit()
    cur.close()
    conn.close()


def set_scena_lavagna(indagine_id, numero_scena, lavagna):
    """Marca una scena come "lavagna": nella player view apre la bacheca indizi."""
    assicura_colonne_lavagna()
    conn = get_connection()
    cur = conn.cursor()
    cur.execute(
        """INSERT INTO scene_indagine (indagine_id, numero_scena, lavagna)
           VALUES (%s, %s, %s)
           ON CONFLICT (indagine_id, numero_scena)
           DO UPDATE SET lavagna = EXCLUDED.lavagna""",
        (indagine_id, numero_scena, bool(lavagna)),
    )
    conn.commit()
    cur.close()
    conn.close()


def set_scena_solo_gif(indagine_id, numero_scena, solo_gif):
    """Marca una scena come "solo GIF": nella player view resta solo lo sfondo."""
    assicura_colonne_lavagna()
    conn = get_connection()
    cur = conn.cursor()
    cur.execute(
        """INSERT INTO scene_indagine (indagine_id, numero_scena, solo_gif)
           VALUES (%s, %s, %s)
           ON CONFLICT (indagine_id, numero_scena)
           DO UPDATE SET solo_gif = EXCLUDED.solo_gif""",
        (indagine_id, numero_scena, bool(solo_gif)),
    )
    conn.commit()
    cur.close()
    conn.close()


def scena_e_solo_gif(indagine_id, numero_scena):
    assicura_colonne_lavagna()
    conn = get_connection()
    cur = conn.cursor()
    cur.execute(
        "SELECT solo_gif FROM scene_indagine WHERE indagine_id = %s AND numero_scena = %s",
        (indagine_id, numero_scena),
    )
    row = cur.fetchone()
    cur.close()
    conn.close()
    return bool(row and row[0])


def toggle_punto_extra_esaminato(cronologia_id, chiave):
    """Segna o toglie una voce esca come esaminata nella cronologia.
    Le chiavi ("scena|etichetta") vivono in un array JSON. Ritorna il nuovo stato."""
    assicura_colonne_punti_interesse()
    conn = get_connection()
    cur = conn.cursor()
    cur.execute(
        "SELECT punti_extra_esaminati FROM cronologie_indagine WHERE id = %s FOR UPDATE",
        (cronologia_id,),
    )
    row = cur.fetchone()
    chiavi = json.loads(row[0]) if row and row[0] else []
    esaminato = chiave not in chiavi
    if esaminato:
        chiavi.append(chiave)
    else:
        chiavi.remove(chiave)
    cur.execute(
        "UPDATE cronologie_indagine SET punti_extra_esaminati = %s WHERE id = %s",
        (json.dumps(chiavi), cronologia_id),
    )
    conn.commit()
    cur.close()
    conn.close()
    return esaminato


def set_lista_mostrata(cronologia_id, scena, mostra):
    """Mostra o nasconde ai giocatori la lista "Da esaminare" di una scena.
    Le scene mostrate vivono in un array JSON nella cronologia."""
    assicura_colonne_punti_interesse()
    conn = get_connection()
    cur = conn.cursor()
    cur.execute(
        "SELECT liste_mostrate FROM cronologie_indagine WHERE id = %s FOR UPDATE",
        (cronologia_id,),
    )
    row = cur.fetchone()
    scene = set(json.loads(row[0])) if row and row[0] else set()
    if mostra:
        scene.add(scena)
    else:
        scene.discard(scena)
    cur.execute(
        "UPDATE cronologie_indagine SET liste_mostrate = %s WHERE id = %s",
        (json.dumps(sorted(scene)), cronologia_id),
    )
    conn.commit()
    cur.close()
    conn.close()


def leggi_spunti(cronologia):
    """Spunti di conversazione della cronologia:
    {"aperta": chiave | None, "schede": {chiave: {"nome", "promemoria",
    "voci": [{"testo", "chiesto"}]}}}, con chiave "scena|nome"."""
    raw = (cronologia or {}).get("spunti")
    return json.loads(raw) if raw else {"aperta": None, "schede": {}}


def modifica_spunti(cronologia_id, applica):
    """Applica `applica(stato, scena_corrente) -> stato` agli spunti della
    cronologia, con la riga bloccata: la scena è quella vera in quel momento,
    anche se cambia mentre la richiesta è in corso. Se ritorna None non scrive
    nulla. Ritorna il risultato."""
    assicura_colonne_punti_interesse()
    conn = get_connection()
    cur = conn.cursor()
    cur.execute(
        "SELECT spunti, scena_corrente FROM cronologie_indagine WHERE id = %s FOR UPDATE",
        (cronologia_id,),
    )
    row = cur.fetchone()
    stato = applica(leggi_spunti({"spunti": row[0]}), row[1] or 0) if row else None
    if stato is not None:
        cur.execute(
            "UPDATE cronologie_indagine SET spunti = %s WHERE id = %s",
            (json.dumps(stato, ensure_ascii=False), cronologia_id),
        )
    conn.commit()
    cur.close()
    conn.close()
    return stato


def scena_e_lavagna(indagine_id, numero_scena):
    assicura_colonne_lavagna()
    conn = get_connection()
    cur = conn.cursor()
    cur.execute(
        "SELECT lavagna FROM scene_indagine WHERE indagine_id = %s AND numero_scena = %s",
        (indagine_id, numero_scena),
    )
    row = cur.fetchone()
    cur.close()
    conn.close()
    return bool(row and row[0])


def set_lavagna_aperta(cronologia_id, aperta):
    """Lavagna o indizi classici nella player view (esclusivi)."""
    assicura_colonne_lavagna()
    conn = get_connection()
    cur = conn.cursor()
    cur.execute(
        "UPDATE cronologie_indagine SET lavagna_aperta = %s WHERE id = %s",
        (bool(aperta), cronologia_id),
    )
    conn.commit()
    cur.close()
    conn.close()



def assicura_colonne_orologio(force=False):
    """Aggiunge le colonne dell'orologio di scena sui database creati prima
    della funzione (sono anche in schema_postgres.sql). Cacheato per processo."""
    global _orologio_assicurato
    if (_orologio_assicurato and not force) or is_sqlite():
        return
    _aggiungi_colonne_mancanti([
        ("scene_indagine", "orologio", "BOOLEAN NOT NULL DEFAULT FALSE"),
        ("scene_indagine", "orologio_soglia", "INTEGER"),
        ("scene_indagine", "orologio_sirena", "BOOLEAN NOT NULL DEFAULT FALSE"),
        ("scene_indagine", "orologio_manuale", "BOOLEAN NOT NULL DEFAULT FALSE"),
        ("cronologie_indagine", "orologio_offset", "TEXT"),
        ("scene_indagine", "alba_inizio", "BOOLEAN NOT NULL DEFAULT FALSE"),
        ("scene_indagine", "alba_soglia", "INTEGER"),
        ("scene_indagine", "alba_sirena", "BOOLEAN NOT NULL DEFAULT FALSE"),
        ("cronologie_indagine", "alba_attiva", "BOOLEAN NOT NULL DEFAULT FALSE"),
        ("cronologie_indagine", "alba_tacche", "INTEGER NOT NULL DEFAULT 0"),
    ])
    _migra_orologi_manuali()
    _orologio_assicurato = True


def _migra_orologi_manuali():
    """Le scene configurate con il vecchio "orologio manuale" (un orologio per
    scena con la luce al posto del taschino) diventano la scena dove parte
    l'alba, che ora è per cronologia: stessa soglia e stessa sirena, e il
    taschino della scena si spegne. Dopo la prima volta non tocca più nulla."""
    conn = get_connection()
    cur = conn.cursor()
    cur.execute(
        """UPDATE scene_indagine
           SET alba_inizio = TRUE, alba_soglia = orologio_soglia, alba_sirena = orologio_sirena,
               orologio = FALSE, orologio_manuale = FALSE
           WHERE orologio_manuale = TRUE"""
    )
    conn.commit()
    cur.close()
    conn.close()


def assicura_schema_indagini():
    """Controlli di schema delle indagini, da fare all'avvio del processo
    (fuori dalle richieste): così il primo polling non li paga e non possono
    incrociarsi con le transazioni delle richieste."""
    assicura_colonne_punti_interesse()
    assicura_colonne_lavagna()
    assicura_colonne_orologio()


def get_orologio_scena(indagine_id, numero_scena):
    """(abilitato, soglia, sirena) dell'orologio di una sola scena."""
    assicura_colonne_orologio()
    conn = get_connection()
    cur = conn.cursor()
    cur.execute(
        """SELECT orologio, orologio_soglia, orologio_sirena FROM scene_indagine
           WHERE indagine_id = %s AND numero_scena = %s""",
        (indagine_id, numero_scena),
    )
    row = cur.fetchone()
    cur.close()
    conn.close()
    if not row:
        return False, None, False
    return _info_orologio(row[0], row[1], row[2])


def _info_orologio(abilitato, soglia, sirena):
    return bool(abilitato), soglia, bool(sirena)


def get_orologi_scene(indagine_id):
    """{numero_scena: {"soglia", "sirena"}} delle scene con l'orologio, per l'editor."""
    assicura_colonne_orologio()
    conn = get_connection()
    cur = conn.cursor()
    cur.execute(
        """SELECT numero_scena, orologio_soglia, orologio_sirena FROM scene_indagine
           WHERE indagine_id = %s AND orologio = TRUE""",
        (indagine_id,),
    )
    rows = cur.fetchall()
    cur.close()
    conn.close()
    return {r[0]: {"soglia": r[1], "sirena": bool(r[2])} for r in rows}


def set_scena_orologio(indagine_id, numero_scena, abilitato, soglia, sirena):
    assicura_colonne_orologio()
    conn = get_connection()
    cur = conn.cursor()
    cur.execute(
        """INSERT INTO scene_indagine (indagine_id, numero_scena, orologio, orologio_soglia, orologio_sirena)
           VALUES (%s, %s, %s, %s, %s)
           ON CONFLICT (indagine_id, numero_scena)
           DO UPDATE SET orologio = EXCLUDED.orologio, orologio_soglia = EXCLUDED.orologio_soglia,
                         orologio_sirena = EXCLUDED.orologio_sirena""",
        (indagine_id, numero_scena, bool(abilitato), soglia, bool(sirena)),
    )
    conn.commit()
    cur.close()
    conn.close()


def get_scene_alba(indagine_id):
    """{numero_scena: {"soglia", "sirena"}} delle scene dove parte l'alba, per l'editor."""
    assicura_colonne_orologio()
    conn = get_connection()
    cur = conn.cursor()
    cur.execute(
        """SELECT numero_scena, alba_soglia, alba_sirena FROM scene_indagine
           WHERE indagine_id = %s AND alba_inizio = TRUE""",
        (indagine_id,),
    )
    rows = cur.fetchall()
    cur.close()
    conn.close()
    return {r[0]: {"soglia": r[1], "sirena": bool(r[2])} for r in rows}


def get_alba_config(indagine_id):
    """(soglia, sirena) dell'alba dell'indagine, dalla prima scena dove parte;
    None se nessuna scena la prevede."""
    scene = get_scene_alba(indagine_id)
    if not scene:
        return None
    prima = scene[min(scene)]
    return prima["soglia"], prima["sirena"]


def set_scena_alba(indagine_id, numero_scena, inizio, soglia, sirena):
    assicura_colonne_orologio()
    conn = get_connection()
    cur = conn.cursor()
    cur.execute(
        """INSERT INTO scene_indagine (indagine_id, numero_scena, alba_inizio, alba_soglia, alba_sirena)
           VALUES (%s, %s, %s, %s, %s)
           ON CONFLICT (indagine_id, numero_scena)
           DO UPDATE SET alba_inizio = EXCLUDED.alba_inizio, alba_soglia = EXCLUDED.alba_soglia,
                         alba_sirena = EXCLUDED.alba_sirena""",
        (indagine_id, numero_scena, bool(inizio), soglia, bool(sirena)),
    )
    conn.commit()
    cur.close()
    conn.close()


def modifica_alba(cronologia_id, applica):
    """Applica `applica(attiva, tacche) -> (attiva, tacche)` all'alba della
    cronologia, con la riga bloccata. Ritorna il nuovo (attiva, tacche)."""
    assicura_colonne_orologio()
    conn = get_connection()
    cur = conn.cursor()
    cur.execute(
        "SELECT alba_attiva, alba_tacche FROM cronologie_indagine WHERE id = %s FOR UPDATE",
        (cronologia_id,),
    )
    row = cur.fetchone()
    attiva, tacche = applica(bool(row[0]) if row else False, int(row[1] or 0) if row else 0)
    tacche = max(0, int(tacche))
    cur.execute(
        "UPDATE cronologie_indagine SET alba_attiva = %s, alba_tacche = %s WHERE id = %s",
        (bool(attiva), tacche, cronologia_id),
    )
    conn.commit()
    cur.close()
    conn.close()
    return bool(attiva), tacche


def get_orologio_offset(cronologia, numero_scena):
    """Correzione manuale del master sulle tacche di una scena (0 se assente)."""
    raw = (cronologia or {}).get("orologio_offset")
    try:
        return int(json.loads(raw).get(str(numero_scena), 0)) if raw else 0
    except (ValueError, TypeError, AttributeError):
        return 0


def modifica_orologio_offset(cronologia_id, numero_scena, applica):
    """Applica `applica(offset) -> nuovo_offset` alla correzione manuale di una
    scena, con la riga bloccata come per le esche."""
    assicura_colonne_orologio()
    conn = get_connection()
    cur = conn.cursor()
    cur.execute(
        "SELECT orologio_offset FROM cronologie_indagine WHERE id = %s FOR UPDATE",
        (cronologia_id,),
    )
    row = cur.fetchone()
    try:
        offset = json.loads(row[0]) if row and row[0] else {}
    except ValueError:
        offset = {}
    if not isinstance(offset, dict):
        offset = {}
    chiave = str(numero_scena)
    nuovo = int(applica(int(offset.get(chiave, 0))))
    if nuovo:
        offset[chiave] = nuovo
    else:
        offset.pop(chiave, None)
    cur.execute(
        "UPDATE cronologie_indagine SET orologio_offset = %s WHERE id = %s",
        (json.dumps(offset), cronologia_id),
    )
    conn.commit()
    cur.close()
    conn.close()
    return nuovo

def modifica_lavagna(cronologia_id, applica):
    """Applica `applica(stato) -> nuovo_stato` alla lavagna della cronologia
    dentro una transazione con la riga bloccata: master e giocatrice possono
    modificarla insieme senza che uno cancelli le modifiche dell'altro.
    Incrementa la versione, che i client usano per riconoscere i dati nuovi.
    Ritorna (versione, nuovo_stato), o (None, None) se la cronologia non c'è."""
    assicura_colonne_lavagna()
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("SELECT lavagna FROM cronologie_indagine WHERE id = %s FOR UPDATE", (cronologia_id,))
    row = cur.fetchone()
    if not row:
        conn.rollback()
        cur.close()
        conn.close()
        return None, None
    nuovo = applica(get_lavagna({"lavagna": row[0]}))
    cur.execute(
        """UPDATE cronologie_indagine
           SET lavagna = %s, lavagna_versione = lavagna_versione + 1
           WHERE id = %s
           RETURNING lavagna_versione""",
        (json.dumps(nuovo), cronologia_id),
    )
    versione = cur.fetchone()[0]
    conn.commit()
    cur.close()
    conn.close()
    return versione, nuovo


def _sql_cte_sfondi_ereditati():
    """CTE (catena, candidati) dello sfondo ereditato dal luogo di ogni scena:
    candidati con rn = 1 è il luogo più vicino, risalendo location_padre_id,
    che ha uno sfondo. Usa un parametro: l'id dell'indagine."""
    return f"""WITH RECURSIVE catena AS (
               SELECT s.numero_scena, l.id AS loc_id, l.location_padre_id, 0 AS prof
               FROM scene_indagine s JOIN locations l ON l.id = s.location_id
               WHERE s.indagine_id = %s
               UNION ALL
               SELECT c.numero_scena, p.id, p.location_padre_id, c.prof + 1
               FROM catena c JOIN locations p ON p.id = c.location_padre_id
               WHERE c.prof < 10
           ),
           candidati AS (
               SELECT c.numero_scena, c.loc_id AS location_id, l.nome AS location_nome,
                      sl.url, (sl.data IS NOT NULL) AS has_file,
                      {_sql_epoch("sl.aggiornato")} AS versione,
                      ROW_NUMBER() OVER (PARTITION BY c.numero_scena ORDER BY c.prof) AS rn
               FROM catena c
               JOIN sfondi_location sl ON sl.location_id = c.loc_id
               JOIN locations l ON l.id = c.loc_id
               WHERE sl.data IS NOT NULL OR sl.url IS NOT NULL
           )"""


def get_sfondi_ereditati(indagine_id):
    """Per ogni scena collegata a un luogo, lo sfondo del luogo più vicino
    risalendo location_padre_id. {numero_scena: {location_id, location_nome,
    url, has_file, versione}}. Non considera l'immagine propria della scena:
    la precedenza la decide il chiamante."""
    conn = get_connection()
    cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    cur.execute(
        _sql_cte_sfondi_ereditati() + """
           SELECT numero_scena, location_id, location_nome, url, has_file, versione
           FROM candidati WHERE rn = 1 ORDER BY numero_scena""",
        (indagine_id,),
    )
    rows = cur.fetchall()
    cur.close()
    conn.close()
    return {row["numero_scena"]: dict(row) for row in rows}


def get_scene_info(indagine_id, con_sfondi=False):
    """Tutto ciò che serve ai polling sulle scene di un'indagine, in una sola
    query invece di quattro. Ritorna un dict con le stesse forme delle funzioni
    singole: "scene_gifs" (get_scene_gifs), "punti_extra" (get_punti_extra),
    "orologi" ({numero_scena: get_orologio_scena}), "alba" ((soglia, sirena,
    scena) della prima scena dove parte, o None) e, con con_sfondi,
    "sfondi_ereditati" (get_sfondi_ereditati)."""
    assicura_colonne_lavagna()
    assicura_colonne_punti_interesse()
    assicura_colonne_orologio()
    colonne = f"""s.numero_scena, s.gif_url, s.location_id, s.lavagna, s.solo_gif,
                  (s.gif_data IS NOT NULL) AS has_file,
                  {_sql_epoch("s.gif_data_aggiornata")} AS versione,
                  s.punti_extra, s.orologio, s.orologio_soglia, s.orologio_sirena,
                  s.alba_inizio, s.alba_soglia, s.alba_sirena"""
    conn = get_connection()
    cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    if con_sfondi:
        cur.execute(
            _sql_cte_sfondi_ereditati() + f"""
               SELECT {colonne},
                      c.location_id AS er_location_id, c.location_nome AS er_location_nome,
                      c.url AS er_url, c.has_file AS er_has_file, c.versione AS er_versione
               FROM scene_indagine s
               LEFT JOIN candidati c ON c.numero_scena = s.numero_scena AND c.rn = 1
               WHERE s.indagine_id = %s""",
            (indagine_id, indagine_id),
        )
    else:
        cur.execute(f"SELECT {colonne} FROM scene_indagine s WHERE s.indagine_id = %s", (indagine_id,))
    rows = cur.fetchall()
    cur.close()
    conn.close()
    out = {"scene_gifs": {}, "punti_extra": {}, "orologi": {}, "sfondi_ereditati": {}, "alba": None}
    for row in rows:
        numero = row["numero_scena"]
        out["scene_gifs"][numero] = _info_gif_scena(row)
        voci = _voci_punti_extra(row["punti_extra"])
        if voci:
            out["punti_extra"][numero] = voci
        out["orologi"][numero] = _info_orologio(row["orologio"], row["orologio_soglia"], row["orologio_sirena"])
        if row["alba_inizio"] and (out["alba"] is None or numero < out["alba"][2]):
            out["alba"] = (row["alba_soglia"], bool(row["alba_sirena"]), numero)
        if con_sfondi and row["er_location_id"] is not None:
            out["sfondi_ereditati"][numero] = {
                "numero_scena": numero,
                "location_id": row["er_location_id"],
                "location_nome": row["er_location_nome"],
                "url": row["er_url"],
                "has_file": row["er_has_file"],
                "versione": row["er_versione"],
            }
    out["sfondi_ereditati"] = dict(sorted(out["sfondi_ereditati"].items()))
    return out

def save_sfondo_location(location_id, url=None, data=None, mime=None):
    """Salva lo sfondo di un luogo: URL esterno oppure byte nel DB, alternativi."""
    conn = get_connection()
    cur = conn.cursor()
    cur.execute(
        """INSERT INTO sfondi_location (location_id, url, data, mime, aggiornato)
           VALUES (%s, %s, %s, %s, NOW())
           ON CONFLICT (location_id)
           DO UPDATE SET url = EXCLUDED.url, data = EXCLUDED.data,
                         mime = EXCLUDED.mime, aggiornato = NOW()""",
        (location_id, url, _binario(data), mime),
    )
    conn.commit()
    cur.close()
    conn.close()


def get_sfondo_location_file(location_id):
    """Restituisce (data, mime) dello sfondo del luogo salvato nel DB, o None."""
    conn = get_connection()
    cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    cur.execute(
        "SELECT data, mime FROM sfondi_location WHERE location_id = %s AND data IS NOT NULL",
        (location_id,),
    )
    row = cur.fetchone()
    cur.close()
    conn.close()
    if not row:
        return None
    return bytes(row["data"]), row["mime"]


def get_sfondo_location_info(location_id):
    """{url, has_file, aggiornato} dello sfondo del luogo, senza i byte; None se assente."""
    conn = get_connection()
    cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    cur.execute(
        """SELECT url, (data IS NOT NULL) AS has_file, aggiornato
           FROM sfondi_location WHERE location_id = %s""",
        (location_id,),
    )
    row = cur.fetchone()
    cur.close()
    conn.close()
    return dict(row) if row else None


def delete_sfondo_location(location_id):
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("DELETE FROM sfondi_location WHERE location_id = %s", (location_id,))
    conn.commit()
    cur.close()
    conn.close()


if __name__ == "__main__":
    init_db()
def set_sipario_aperto(cronologia_id, stato):
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("UPDATE cronologie_indagine SET sipario_aperto = %s WHERE id = %s", (stato, cronologia_id))
    conn.commit()
    cur.close()
    conn.close()
