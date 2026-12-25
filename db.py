import datetime
import os
import secrets
import sqlite3

CARTELLA = os.path.dirname(os.path.abspath(__file__))
SCHEMA_PATH = os.path.join(CARTELLA, "schema.sql")
COPIE_DA_TENERE = 10


def trasloca(vecchio, nuovo):
    """Il database stava accanto ad app.py, dove un aggiornamento con git poteva
    toccarlo: si sposta una volta sola in dati/, che git ignora."""
    os.makedirs(os.path.dirname(nuovo), exist_ok=True)
    if not os.path.exists(vecchio):
        return
    if os.path.exists(nuovo):
        print(f"Nota: {vecchio} non viene usato, i dati stanno in {nuovo}")
        return
    try:
        # Aprirlo chiude in ordine una scrittura rimasta a metà: il suo file
        # -journal non lo seguirebbe
        conn = sqlite3.connect(vecchio)
        conn.execute("SELECT COUNT(*) FROM sqlite_master").fetchone()
        conn.close()
        os.replace(vecchio, nuovo)
    except (OSError, sqlite3.Error) as errore:
        raise SystemExit(f"Non riesco a spostare {vecchio} in {nuovo}: {errore}\n"
                         "Chiudi le altre finestre dell'app e riprova. I dati sono ancora al loro posto.")


# CAMPAGNA_DB permette a test e prove di usare un altro file
DB_PATH = os.environ.get("CAMPAGNA_DB")
if not DB_PATH:
    DB_PATH = os.path.join(CARTELLA, "dati", "campagna.db")
    trasloca(os.path.join(CARTELLA, "campagna.db"), DB_PATH)


def copia_di_sicurezza(giorno=None):
    """Una copia al giorno in copie/, accanto al database; restano le più recenti."""
    if not os.path.exists(DB_PATH):
        return
    cartella = os.path.join(os.path.dirname(DB_PATH), "copie")
    os.makedirs(cartella, exist_ok=True)
    copia = os.path.join(cartella, f"campagna-{giorno or datetime.date.today().isoformat()}.db")
    if os.path.exists(copia):
        return
    provvisoria = copia + ".tmp"
    origine, destinazione = sqlite3.connect(DB_PATH), sqlite3.connect(provvisoria)
    try:
        origine.backup(destinazione)
    finally:
        destinazione.close()
        origine.close()
    os.replace(provvisoria, copia)
    fatte = sorted(f for f in os.listdir(cartella) if f.startswith("campagna-") and f.endswith(".db"))
    for vecchia in fatte[:-COPIE_DA_TENERE]:
        os.remove(os.path.join(cartella, vecchia))


class EliminazioneBloccata(Exception):
    """Sollevata da delete_record quando FK impedisce la cancellazione.
    Il messaggio è già in italiano e leggibile dall'utente finale."""


# (ref_tabella, colonna_fk, label_singolare, label_plurale)
_FK_DIPENDENZE: dict[str, list[tuple[str, str, str, str]]] = {
    "fazioni": [
        ("locations_fazioni", "fazione_id", "luogo", "luoghi"),
        ("pg_fazioni", "fazione_id", "soggetto", "soggetti"),
        ("npc",       "fazione_id",              "personaggio",         "personaggi"),
    ],
    "locations": [
        ("locations",    "location_padre_id",   "location figlia",      "location figlie"),
        ("npc",          "location_attuale_id", "personaggio",          "personaggi"),
        ("quest",        "location_id",         "incarico",             "incarichi"),
        ("eventi",       "location_id",         "evento",               "eventi"),
        ("tracce_audio", "location_id",         "traccia audio",        "tracce audio"),
    ],
    "npc": [],
    "quest": [
        ("tracce_audio", "quest_id", "traccia audio",              "tracce audio"),
    ],
    "eventi": [
        ("ritrovamenti", "evento_id", "ritrovamento", "ritrovamenti"),
    ],
}

# Legami che le pagine non mostrano più: non devono impedire di eliminare, si tolgono da soli
_LEGAMI_DI_PRIMA = {
    "npc": "DELETE FROM quest_npc WHERE npc_id = ?",
    "quest": "DELETE FROM quest_npc WHERE quest_id = ?",
    "locations": "UPDATE pg_stato SET location_attuale_id = NULL WHERE location_attuale_id = ?",
}

# (descrizione entità, participio concordato per "è ancora ___ata/o a")
_ETICHETTE_TABELLE: dict[str, tuple[str, str]] = {
    "fazioni":         ("questa fazione",    "collegata"),
    "locations":       ("questa location",   "collegata"),
    "npc":             ("questo personaggio","collegato"),
    "quest":           ("questo incarico",   "collegato"),
    "eventi":          ("questo evento",     "collegato"),
}


def chiave_segreta():
    """La chiave che firma lo sblocco della vista Master. Si genera una volta sola e
    resta accanto al database: chi legge il codice non può falsificare lo sblocco."""
    percorso = os.path.join(os.path.dirname(DB_PATH), "chiave_segreta")
    try:
        descrittore = os.open(percorso, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        pass
    else:
        with os.fdopen(descrittore, "w", encoding="ascii") as f:
            f.write(secrets.token_hex(32))
    with open(percorso, encoding="ascii") as f:
        chiave = f.read().strip()
    # Vuota se un avvio si è interrotto a metà: meglio una chiave che dura fino alla chiusura
    return chiave if len(chiave) >= 32 else secrets.token_hex(32)


def get_connection():
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def _dictify(rows):
    return [dict(r) for r in rows]


# Colonne aggiunte dopo la prima uscita di una tabella: CREATE TABLE IF NOT
# EXISTS non le aggiunge ai database che la tabella ce l'hanno già.
_COLONNE_AGGIUNTE = [
    ("eventi", "episodio_id", "INTEGER REFERENCES episodi(id) ON DELETE SET NULL"),
    *(("ritrovamenti", c, "TEXT NOT NULL DEFAULT ''") for c in ("descrizione_breve", "classe", "fascicolo", "didascalia")),
    ("ritrovamenti", "immagine_id", "INTEGER REFERENCES immagini(id)"),
    ("ritrovamenti", "visibile_giocatrice", "INTEGER NOT NULL DEFAULT 0"),
    ("nodi", "tentativi", "INTEGER NOT NULL DEFAULT 0"),
    ("nodi", "fallimento_id", "INTEGER REFERENCES nodi(id) ON DELETE SET NULL"),
    ("oggetti_scena", "nome", "TEXT NOT NULL DEFAULT ''"),
    ("oggetti_scena", "descrizione", "TEXT NOT NULL DEFAULT ''"),
    ("oggetti_scena", "esaminabile", "INTEGER NOT NULL DEFAULT 1"),
    *((t, "scadenza", "INTEGER NOT NULL DEFAULT 0") for t in ("nodi", "oggetti_scena")),
    *((t, "scadenza_id", "INTEGER REFERENCES nodi(id) ON DELETE SET NULL") for t in ("nodi", "oggetti_scena")),
]


def applica_schema():
    """Crea le tabelle mancanti e converte quelle vecchie, senza perdere dati.
    Sicuro da rilanciare più volte, anche dopo un'interruzione a metà."""
    conn = get_connection()
    try:
        # SQLite non sa modificare CHECK e NOT NULL: "mosse" si mette da parte, si
        # ricrea dallo schema e si riempie di nuovo.
        mosse = conn.execute("SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'mosse'").fetchone()
        if mosse and "'esame'" not in mosse["sql"]:
            with conn:
                conn.execute("DROP INDEX IF EXISTS idx_mosse_partita")
                conn.execute("ALTER TABLE mosse RENAME TO mosse_vecchie")
        with open(SCHEMA_PATH, "r", encoding="utf-8") as f:
            conn.executescript(f.read())
        with conn:
            conn.execute("BEGIN IMMEDIATE")     # tutto o niente, colonne nuove comprese
            if conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'mosse_vecchie'").fetchone():
                conn.execute("""INSERT INTO mosse (id, partita_id, tipo, nodo_id, combinazione_id)
                                SELECT id, partita_id, tipo, nodo_id, combinazione_id FROM mosse_vecchie""")
                conn.execute("DROP TABLE mosse_vecchie")
            for tabella, colonna, tipo in _COLONNE_AGGIUNTE:
                if colonna not in {r["name"] for r in conn.execute(f"PRAGMA table_info({tabella})")}:
                    conn.execute(f"ALTER TABLE {tabella} ADD COLUMN {colonna} {tipo}")
                    if (tabella, colonna) == ("ritrovamenti", "visibile_giocatrice"):
                        conn.execute("UPDATE ritrovamenti SET visibile_giocatrice = 1")     # erano già in cronaca
            # Prima un oggetto dava la prova appena cliccato: ora la dà un suo esame
            conn.execute("""INSERT INTO esami (oggetto_id, nodo_id)
                            SELECT id, nodo_id FROM oggetti_scena WHERE nodo_id IS NOT NULL""")
            conn.execute("UPDATE oggetti_scena SET nodo_id = NULL WHERE nodo_id IS NOT NULL")
            # Un luogo aveva una sola fazione, quella controllante: ora ha quelle presenti
            conn.execute("""INSERT OR IGNORE INTO locations_fazioni (location_id, fazione_id)
                            SELECT locations.id, fazioni.id FROM locations
                            JOIN fazioni ON fazioni.id = locations.fazione_controllante_id""")
            conn.execute("UPDATE locations SET fazione_controllante_id = NULL WHERE fazione_controllante_id IS NOT NULL")
    finally:
        conn.close()


def init_db():
    applica_schema()
    print("Database inizializzato.")


# QUERY DI LETTURA

def get_location_by_nome(nome):
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("SELECT * FROM locations WHERE nome LIKE ?", (f"%{nome}%",))
    row = cur.fetchone()
    cur.close()
    conn.close()
    return dict(row) if row else None


def get_npc_in_location(location_id):
    conn = get_connection()
    cur = conn.cursor()
    cur.execute(
        """SELECT npc.*, fazioni.nome as fazione_nome
           FROM npc
                    LEFT JOIN fazioni ON npc.fazione_id = fazioni.id
           WHERE npc.location_attuale_id = ? AND npc.stato != 'morto'""",
        (location_id,)
    )
    rows = cur.fetchall()
    cur.close()
    conn.close()
    return _dictify(rows)


def get_quest_attive(location_id=None):
    conn = get_connection()
    cur = conn.cursor()
    if location_id:
        cur.execute(
            "SELECT * FROM quest WHERE stato = 'attiva' AND (location_id = ? OR location_id IS NULL)",
            (location_id,)
        )
    else:
        cur.execute("SELECT * FROM quest WHERE stato = 'attiva'")
    rows = cur.fetchall()
    cur.close()
    conn.close()
    return _dictify(rows)


# Dal più recente: prima l'episodio, poi la sessione. Chi non ha episodio va in fondo.
_EVENTI = """SELECT eventi.*, locations.nome AS location_nome,
                    episodi.numero AS episodio_numero, episodi.titolo AS episodio_titolo
             FROM eventi
                      LEFT JOIN locations ON eventi.location_id = locations.id
                      LEFT JOIN episodi ON eventi.episodio_id = episodi.id"""
_ORDINE_EVENTI = "ORDER BY episodi.numero IS NULL, episodi.numero DESC, eventi.sessione DESC, eventi.id DESC"


def _leggi(query, parametri=()):
    conn = get_connection()
    try:
        return _dictify(conn.execute(query, parametri).fetchall())
    finally:
        conn.close()


def _scrivi(query, parametri=()):
    """Esegue e salva; restituisce il cursore, per lastrowid e rowcount."""
    conn = get_connection()
    try:
        with conn:
            return conn.execute(query, parametri)
    finally:
        conn.close()


def get_eventi_recenti(n=5):
    return _leggi(f"{_EVENTI} {_ORDINE_EVENTI} LIMIT ?", (n,))


def get_evento(evento_id):
    return next(iter(_leggi(f"{_EVENTI} WHERE eventi.id = ?", (evento_id,))), None)


def aggiorna_evento(evento_id, sessione, riassunto, conseguenze_attive=None, location_id=None, episodio_id=None):
    _scrivi("""UPDATE eventi SET sessione = ?, riassunto = ?, conseguenze_attive = ?, location_id = ?, episodio_id = ?
               WHERE id = ?""", (sessione, riassunto, conseguenze_attive, location_id, episodio_id, evento_id))


def sposta_sessione(da_episodio, da_sessione, episodio_id, sessione):
    """Sposta tutti gli eventi di una sessione; restituisce quanti."""
    return _scrivi("UPDATE eventi SET episodio_id = ?, sessione = ? WHERE episodio_id IS ? AND sessione = ?",
                   (episodio_id, sessione, da_episodio, da_sessione)).rowcount


# --- RITROVAMENTI ---

def get_all_ritrovamenti():
    """Dal più recente, con il luogo e l'episodio dell'evento in cui sono stati trovati."""
    return _leggi(f"""SELECT ritrovamenti.*, eventi.episodio_id, eventi.sessione, locations.nome AS location_nome,
                             episodi.numero AS episodio_numero
                      FROM ritrovamenti
                               JOIN eventi ON ritrovamenti.evento_id = eventi.id
                               LEFT JOIN locations ON eventi.location_id = locations.id
                               LEFT JOIN episodi ON eventi.episodio_id = episodi.id
                      {_ORDINE_EVENTI}, ritrovamenti.id DESC""")


def add_ritrovamento(nome, evento_id):
    return _scrivi("INSERT INTO ritrovamenti (nome, evento_id) VALUES (?, ?)", (nome, evento_id)).lastrowid


def aggiorna_ritrovamento(ritrovamento_id, nome, evento_id):
    _scrivi("UPDATE ritrovamenti SET nome = ?, evento_id = ? WHERE id = ?", (nome, evento_id, ritrovamento_id))


# --- COLLEGAMENTI ---

# tabella ponte: (colonna di chi collega, colonna del collegato, tabella del collegato, ordine)
_PONTI = {
    "locations_fazioni": ("location_id", "fazione_id", "fazioni", "nome"),
    "pg_fazioni": ("pg_id", "fazione_id", "fazioni", "nome"),
    "quest_pg": ("quest_id", "pg_id", "pg_stato", "nome"),
    "quest_episodi": ("quest_id", "episodio_id", "episodi", "numero"),
}


def get_collegati(ponte):
    """{id di chi collega: [collegati]}, per esempio le fazioni di ogni luogo."""
    da, a, tabella, ordine = _PONTI[ponte]
    risultato = {}
    for r in _leggi(f"SELECT {ponte}.{da} AS _da, {tabella}.* FROM {ponte} JOIN {tabella} ON {tabella}.id = {ponte}.{a} "
                    f"ORDER BY {tabella}.{ordine}"):
        risultato.setdefault(r.pop("_da"), []).append(r)
    return risultato


def imposta_collegati(ponte, id_, collegati):
    """Sostituisce i collegamenti di id_; quelli verso qualcosa che non esiste più si ignorano."""
    da, a, tabella, _ = _PONTI[ponte]
    conn = get_connection()
    try:
        with conn:
            conn.execute(f"DELETE FROM {ponte} WHERE {da} = ?", (id_,))
            conn.executemany(f"INSERT OR IGNORE INTO {ponte} ({da}, {a}) SELECT ?, id FROM {tabella} WHERE id = ?",
                             [(id_, c) for c in collegati])
    finally:
        conn.close()


def aggiungi_collegato(ponte, id_, collegato):
    da, a, _, _ = _PONTI[ponte]
    _scrivi(f"INSERT OR IGNORE INTO {ponte} ({da}, {a}) VALUES (?, ?)", (id_, collegato))


# --- EPISODI ---

class NumeroOccupato(Exception):
    """Esiste già un episodio con quel numero."""


def get_all_episodi():
    return _leggi("SELECT * FROM episodi ORDER BY numero DESC")


def add_episodio(numero, titolo=""):
    try:
        return _scrivi("INSERT INTO episodi (numero, titolo) VALUES (?, ?)", (numero, titolo)).lastrowid
    except sqlite3.IntegrityError as errore:
        raise NumeroOccupato(numero) from errore


def aggiorna_episodio(episodio_id, numero, titolo):
    try:
        _scrivi("UPDATE episodi SET numero = ?, titolo = ? WHERE id = ?", (numero, titolo, episodio_id))
    except sqlite3.IntegrityError as errore:
        raise NumeroOccupato(numero) from errore


def elimina_episodio(episodio_id):
    """I suoi eventi restano in cronaca, senza episodio."""
    _scrivi("DELETE FROM episodi WHERE id = ?", (episodio_id,))


def get_all_pg():
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("SELECT * FROM pg_stato ORDER BY id")
    rows = cur.fetchall()
    cur.close()
    conn.close()
    return _dictify(rows)


def get_pg_by_id(pg_id):
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("SELECT * FROM pg_stato WHERE id = ?", (pg_id,))
    row = cur.fetchone()
    cur.close()
    conn.close()
    return dict(row) if row else None


def crea_pg(**kwargs):
    if not kwargs:
        return None
    conn = get_connection()
    cur = conn.cursor()
    cols = ", ".join(kwargs.keys())
    placeholders = ", ".join(["?"] * len(kwargs))
    cur.execute(f"INSERT INTO pg_stato ({cols}) VALUES ({placeholders})", tuple(kwargs.values()))
    new_id = cur.lastrowid
    conn.commit()
    cur.close()
    conn.close()
    return new_id


def aggiorna_pg(pg_id, **kwargs):
    if not kwargs:
        return
    conn = get_connection()
    cur = conn.cursor()
    set_clause = ", ".join(f"{k} = ?" for k in kwargs)
    cur.execute(f"UPDATE pg_stato SET {set_clause} WHERE id = ?", (*kwargs.values(), pg_id))
    conn.commit()
    cur.close()
    conn.close()


def delete_pg(pg_id):
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("DELETE FROM pg_statistiche WHERE pg_id = ?", (pg_id,))
    cur.execute("DELETE FROM pg_abilita WHERE pg_id = ?", (pg_id,))
    cur.execute("DELETE FROM pg_stato WHERE id = ?", (pg_id,))
    conn.commit()
    cur.close()
    conn.close()


def get_statistiche_pg(pg_id):
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("SELECT * FROM pg_statistiche WHERE pg_id = ? ORDER BY posizione, id", (pg_id,))
    rows = cur.fetchall()
    cur.close()
    conn.close()
    return _dictify(rows)


def aggiungi_statistica_pg(pg_id, nome, valore):
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("SELECT COALESCE(MAX(posizione), -1) + 1 FROM pg_statistiche WHERE pg_id = ?", (pg_id,))
    prossima = cur.fetchone()[0]
    cur.execute(
        "INSERT INTO pg_statistiche (pg_id, nome_statistica, valore, posizione) VALUES (?, ?, ?, ?)",
        (pg_id, nome, valore, prossima)
    )
    conn.commit()
    cur.close()
    conn.close()


def aggiorna_posizione_statistica(stat_id, posizione):
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("UPDATE pg_statistiche SET posizione = ? WHERE id = ?", (posizione, stat_id))
    conn.commit()
    cur.close()
    conn.close()


def aggiorna_statistica_pg(stat_id, valore):
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("UPDATE pg_statistiche SET valore = ? WHERE id = ?", (valore, stat_id))
    conn.commit()
    cur.close()
    conn.close()


def delete_statistica_pg(stat_id):
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("DELETE FROM pg_statistiche WHERE id = ?", (stat_id,))
    conn.commit()
    cur.close()
    conn.close()


def get_abilita_pg(pg_id):
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("SELECT * FROM pg_abilita WHERE pg_id = ? ORDER BY id", (pg_id,))
    rows = cur.fetchall()
    cur.close()
    conn.close()
    return _dictify(rows)


def aggiungi_abilita_pg(pg_id, nome, descrizione):
    conn = get_connection()
    cur = conn.cursor()
    cur.execute(
        "INSERT INTO pg_abilita (pg_id, nome, descrizione) VALUES (?, ?, ?)",
        (pg_id, nome, descrizione or None)
    )
    conn.commit()
    cur.close()
    conn.close()


def aggiorna_abilita_pg(abilita_id, nome, descrizione):
    conn = get_connection()
    cur = conn.cursor()
    cur.execute(
        "UPDATE pg_abilita SET nome = ?, descrizione = ? WHERE id = ?",
        (nome, descrizione or None, abilita_id)
    )
    conn.commit()
    cur.close()
    conn.close()


def delete_abilita_pg(abilita_id):
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("DELETE FROM pg_abilita WHERE id = ?", (abilita_id,))
    conn.commit()
    cur.close()
    conn.close()


def get_fazioni_rilevanti(location_id=None):
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("SELECT * FROM fazioni WHERE attiva = 1")
    rows = cur.fetchall()
    cur.close()
    conn.close()
    return _dictify(rows)


def get_all_locations():
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("SELECT id, nome, tipo FROM locations ORDER BY nome")
    rows = cur.fetchall()
    cur.close()
    conn.close()
    return _dictify(rows)


def get_all_quest(stato=None):
    conn = get_connection()
    cur = conn.cursor()
    if stato:
        cur.execute("SELECT id, nome, tipo, stato FROM quest WHERE stato = ? ORDER BY nome", (stato,))
    else:
        cur.execute("SELECT id, nome, tipo, stato FROM quest ORDER BY nome")
    rows = cur.fetchall()
    cur.close()
    conn.close()
    return _dictify(rows)


def get_all_tracce_audio(categoria=None):
    conn = get_connection()
    cur = conn.cursor()
    if categoria:
        cur.execute("SELECT * FROM tracce_audio WHERE categoria = ? ORDER BY nome", (categoria,))
    else:
        cur.execute("SELECT * FROM tracce_audio ORDER BY categoria, nome")
    rows = cur.fetchall()
    cur.close()
    conn.close()
    return _dictify(rows)


def get_tracce_audio_per_location(location_id):
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("SELECT * FROM tracce_audio WHERE location_id = ? ORDER BY nome", (location_id,))
    rows = cur.fetchall()
    cur.close()
    conn.close()
    return _dictify(rows)


def get_tracce_audio_per_quest(quest_id):
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("SELECT * FROM tracce_audio WHERE quest_id = ? ORDER BY nome", (quest_id,))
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


def add_traccia_audio(nome, categoria, youtube_id, timestamp_inizio=0,
                      note=None, location_id=None, quest_id=None):
    conn = get_connection()
    cur = conn.cursor()
    cur.execute(
        """INSERT INTO tracce_audio
           (nome, categoria, youtube_id, timestamp_inizio, note, location_id, quest_id)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (nome, categoria, youtube_id, timestamp_inizio, note, location_id, quest_id),
    )
    new_id = cur.lastrowid
    conn.commit()
    cur.close()
    conn.close()
    return new_id


def update_traccia_audio(traccia_id, **campi):
    if not campi:
        return
    colonne = ", ".join(f"{k} = ?" for k in campi)
    valori = list(campi.values()) + [traccia_id]
    conn = get_connection()
    cur = conn.cursor()
    cur.execute(f"UPDATE tracce_audio SET {colonne} WHERE id = ?", valori)
    conn.commit()
    cur.close()
    conn.close()


def delete_traccia_audio(traccia_id):
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("DELETE FROM tracce_audio WHERE id = ?", (traccia_id,))
    conn.commit()
    cur.close()
    conn.close()


# QUERY COMPLETE PER LA DASHBOARD WEB

def get_all_npc_full():
    conn = get_connection()
    cur = conn.cursor()
    cur.execute(
        """SELECT npc.*, fazioni.nome as fazione_nome, locations.nome as location_nome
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
    cur = conn.cursor()
    cur.execute(
        """SELECT npc.*, fazioni.nome as fazione_nome, locations.nome as location_nome
           FROM npc
                    LEFT JOIN fazioni ON npc.fazione_id = fazioni.id
                    LEFT JOIN locations ON npc.location_attuale_id = locations.id
           WHERE npc.id = ?""",
        (npc_id,)
    )
    row = cur.fetchone()
    if not row:
        cur.close()
        conn.close()
        return None
    npc = dict(row)
    cur.close()
    conn.close()
    return npc


def get_all_fazioni_full():
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("SELECT * FROM fazioni ORDER BY nome")
    rows = cur.fetchall()
    cur.close()
    conn.close()
    return _dictify(rows)


def get_fazione_full(fazione_id):
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("SELECT * FROM fazioni WHERE id = ?", (fazione_id,))
    row = cur.fetchone()
    if not row:
        cur.close()
        conn.close()
        return None
    fazione = dict(row)
    cur.execute("SELECT id, nome, stato, visibile_giocatrice FROM npc WHERE fazione_id = ?", (fazione_id,))
    fazione["membri"] = _dictify(cur.fetchall())
    cur.execute("""SELECT locations.id, locations.nome, locations.visibile_giocatrice FROM locations
                   JOIN locations_fazioni ON locations_fazioni.location_id = locations.id
                   WHERE locations_fazioni.fazione_id = ? ORDER BY locations.nome""", (fazione_id,))
    fazione["luoghi"] = _dictify(cur.fetchall())
    cur.execute("""SELECT pg_stato.id, pg_stato.nome, pg_stato.stato FROM pg_stato
                   JOIN pg_fazioni ON pg_fazioni.pg_id = pg_stato.id
                   WHERE pg_fazioni.fazione_id = ? ORDER BY pg_stato.nome""", (fazione_id,))
    fazione["soggetti"] = _dictify(cur.fetchall())
    cur.close()
    conn.close()
    return fazione


def get_all_quest_full():
    conn = get_connection()
    cur = conn.cursor()
    cur.execute(
        """SELECT quest.*, locations.nome as location_nome
           FROM quest LEFT JOIN locations ON quest.location_id = locations.id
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
    conn = get_connection()
    cur = conn.cursor()
    cur.execute(
        """SELECT quest.*, locations.nome as location_nome
           FROM quest LEFT JOIN locations ON quest.location_id = locations.id
           WHERE quest.id = ?""",
        (quest_id,)
    )
    row = cur.fetchone()
    if not row:
        cur.close()
        conn.close()
        return None
    quest = dict(row)
    cur.close()
    conn.close()
    quest["soggetti"] = get_collegati("quest_pg").get(quest_id, [])
    quest["episodi"] = get_collegati("quest_episodi").get(quest_id, [])
    return quest


def get_all_locations_full():
    presenti = get_collegati("locations_fazioni")
    return [{**l, "fazioni": presenti.get(l["id"], [])} for l in _leggi("SELECT * FROM locations ORDER BY nome")]


def get_location_full(location_id):
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("SELECT * FROM locations WHERE id = ?", (location_id,))
    row = cur.fetchone()
    if not row:
        cur.close()
        conn.close()
        return None
    location = {**dict(row), "fazioni": get_collegati("locations_fazioni").get(location_id, [])}
    cur.execute("SELECT id, nome, stato, visibile_giocatrice FROM npc WHERE location_attuale_id = ?", (location_id,))
    location["npc_presenti"] = _dictify(cur.fetchall())
    cur.execute("SELECT id, nome, stato, visibile_giocatrice FROM quest WHERE location_id = ?", (location_id,))
    location["quest_collegate"] = _dictify(cur.fetchall())
    cur.execute(
        f"{_EVENTI} WHERE eventi.location_id = ? {_ORDINE_EVENTI}",
        (location_id,)
    )
    location["eventi_qui"] = _dictify(cur.fetchall())
    cur.close()
    conn.close()
    return location


def get_all_eventi():
    return _leggi(f"{_EVENTI} {_ORDINE_EVENTI}")


def delete_record(tabella, record_id):
    tabelle_consentite = {"npc", "fazioni", "locations", "quest", "eventi"}
    if tabella not in tabelle_consentite:
        raise ValueError(f"Tabella non consentita: {tabella}")

    conn = get_connection()
    cur = conn.cursor()
    try:
        blocchi = []
        for ref_tab, colonna, label_sing, label_plur in _FK_DIPENDENZE.get(tabella, []):
            cur.execute(f"SELECT COUNT(*) FROM {ref_tab} WHERE {colonna} = ?", (record_id,))
            count = cur.fetchone()[0]
            if count > 0:
                blocchi.append(f"{count} {label_sing if count == 1 else label_plur}")

        if blocchi:
            entita, coniug = _ETICHETTE_TABELLE.get(tabella, ("questo elemento", "collegato"))
            if len(blocchi) == 1:
                lista = blocchi[0]
            elif len(blocchi) == 2:
                lista = f"{blocchi[0]} e {blocchi[1]}"
            else:
                lista = ", ".join(blocchi[:-1]) + f" e {blocchi[-1]}"
            raise EliminazioneBloccata(
                f"Non puoi eliminare {entita}: è ancora {coniug} a {lista}. "
                f"Rimuovi o sposta prima quei collegamenti."
            )

        if tabella in _LEGAMI_DI_PRIMA:
            cur.execute(_LEGAMI_DI_PRIMA[tabella], (record_id,))
        cur.execute(f"DELETE FROM {tabella} WHERE id = ?", (record_id,))
        conn.commit()
    finally:
        cur.close()
        conn.close()


def get_stats_riepilogo(solo_visibili=False):
    """solo_visibili: per la vista giocatori, dove anche un numero può svelare qualcosa"""
    conn = get_connection()
    cur = conn.cursor()

    def scalare(query):
        cur.execute(query)
        row = cur.fetchone()
        assert row is not None
        return row[0]

    visibili = " AND visibile_giocatrice = 1" if solo_visibili else ""
    stats = {
        "npc_totali": scalare("SELECT COUNT(*) FROM npc WHERE 1" + visibili),
        "quest_attive": scalare("SELECT COUNT(*) FROM quest WHERE stato = 'attiva'" + visibili),
        "fazioni_totali": scalare("SELECT COUNT(*) FROM fazioni WHERE attiva = 1"),
        "locations_totali": scalare("SELECT COUNT(*) FROM locations WHERE 1" + visibili),
        "eventi_totali": scalare("SELECT COUNT(*) FROM eventi"),
        "ritrovamenti_totali": scalare("SELECT COUNT(*) FROM ritrovamenti WHERE 1" + visibili),
        "pg_totali": scalare("SELECT COUNT(*) FROM pg_stato"),
    }
    cur.close()
    conn.close()
    return stats


# QUERY DI SCRITTURA

def upsert_fazione(nome, **kwargs):
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("SELECT id FROM fazioni WHERE nome = ?", (nome,))
    existing = cur.fetchone()
    if existing:
        if kwargs:
            set_clause = ", ".join(f"{k} = ?" for k in kwargs)
            cur.execute(f"UPDATE fazioni SET {set_clause} WHERE nome = ?", (*kwargs.values(), nome))
        fazione_id = existing["id"]
    else:
        cols = ", ".join(["nome"] + list(kwargs.keys()))
        placeholders = ", ".join(["?"] * (1 + len(kwargs)))
        cur.execute(f"INSERT INTO fazioni ({cols}) VALUES ({placeholders})", (nome, *kwargs.values()))
        fazione_id = cur.lastrowid
    conn.commit()
    cur.close()
    conn.close()
    return fazione_id


def upsert_location(nome, **kwargs):
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("SELECT id FROM locations WHERE nome = ?", (nome,))
    existing = cur.fetchone()
    if existing:
        if kwargs:
            set_clause = ", ".join(f"{k} = ?" for k in kwargs)
            cur.execute(f"UPDATE locations SET {set_clause} WHERE nome = ?", (*kwargs.values(), nome))
        location_id = existing[0]
    else:
        cols = ", ".join(["nome"] + list(kwargs.keys()))
        placeholders = ", ".join(["?"] * (1 + len(kwargs)))
        cur.execute(f"INSERT INTO locations ({cols}) VALUES ({placeholders})", (nome, *kwargs.values()))
        location_id = cur.lastrowid
    conn.commit()
    cur.close()
    conn.close()
    return location_id


def upsert_npc(nome, **kwargs):
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("SELECT id FROM npc WHERE nome = ?", (nome,))
    existing = cur.fetchone()
    if existing:
        if kwargs:
            set_clause = ", ".join(f"{k} = ?" for k in kwargs)
            cur.execute(f"UPDATE npc SET {set_clause} WHERE nome = ?", (*kwargs.values(), nome))
        npc_id = existing[0]
    else:
        cols = ", ".join(["nome"] + list(kwargs.keys()))
        placeholders = ", ".join(["?"] * (1 + len(kwargs)))
        cur.execute(
            f"INSERT INTO npc ({cols}) VALUES ({placeholders})",
            (nome, *kwargs.values())
        )
        npc_id = cur.lastrowid
    conn.commit()
    cur.close()
    conn.close()
    return npc_id


def upsert_quest(nome, **kwargs):
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("SELECT id FROM quest WHERE nome = ?", (nome,))
    existing = cur.fetchone()
    if existing:
        if kwargs:
            set_clause = ", ".join(f"{k} = ?" for k in kwargs)
            cur.execute(f"UPDATE quest SET {set_clause} WHERE nome = ?", (*kwargs.values(), nome))
        quest_id = existing[0]
    else:
        cols = ", ".join(["nome"] + list(kwargs.keys()))
        placeholders = ", ".join(["?"] * (1 + len(kwargs)))
        cur.execute(
            f"INSERT INTO quest ({cols}) VALUES ({placeholders})",
            (nome, *kwargs.values())
        )
        quest_id = cur.lastrowid
    conn.commit()
    cur.close()
    conn.close()
    return quest_id


class NomeNonValido(ValueError):
    """Il messaggio è già scritto per chi usa la pagina."""


def aggiorna_scheda(tabella, id_, nome, **kwargs):
    """Modifica un personaggio, una fazione o un luogo che esiste già, anche nel nome.
    (Le funzioni upsert_ cercano per nome: con un nome nuovo creerebbero un doppione.)"""
    if tabella not in {"npc", "fazioni", "locations"}:
        raise ValueError(f"Tabella non consentita: {tabella}")
    nome = nome.strip()
    if not nome:
        raise NomeNonValido("Serve un nome.")
    conn = get_connection()
    try:
        with conn:
            conn.execute("BEGIN IMMEDIATE")
            omonime = [r["id"] for r in conn.execute(f"SELECT id FROM {tabella} WHERE TRIM(nome) = ?", (nome,))]
            if id_ not in omonime:      # il nome cambia; se resta uguale si salva sempre, anche con un'omonima
                if omonime:
                    raise NomeNonValido(f"C'è già un'altra scheda con il nome «{nome}»: scegline uno diverso.")
                kwargs["nome"] = nome
            if kwargs:
                conn.execute(f"UPDATE {tabella} SET {', '.join(f'{k} = ?' for k in kwargs)} WHERE id = ?", (*kwargs.values(), id_))
    finally:
        conn.close()


def aggiorna_quest(quest_id, nome, **kwargs):
    conn = get_connection()
    cur = conn.cursor()
    kwargs["nome"] = nome
    set_clause = ", ".join(f"{k} = ?" for k in kwargs)
    cur.execute(f"UPDATE quest SET {set_clause} WHERE id = ?", (*kwargs.values(), quest_id))
    conn.commit()
    cur.close()
    conn.close()


def add_evento(sessione, riassunto, conseguenze_attive=None, location_id=None, episodio_id=None):
    _scrivi("""INSERT INTO eventi (sessione, riassunto, conseguenze_attive, location_id, episodio_id)
               VALUES (?, ?, ?, ?, ?)""", (sessione, riassunto, conseguenze_attive, location_id, episodio_id))


def get_sessione_completata(numero_sessione):
    conn = get_connection()
    cur = conn.cursor()
    cur.execute(
        "SELECT completata FROM sessioni_copioni WHERE numero_sessione = ?",
        (numero_sessione,),
    )
    row = cur.fetchone()
    cur.close()
    conn.close()
    return bool(row[0]) if row else False


def get_sessioni_completate_map():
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
           VALUES (?, ?)
               ON CONFLICT (numero_sessione) DO UPDATE SET completata = excluded.completata""",
        (numero_sessione, 1 if completata else 0),
    )
    conn.commit()
    cur.close()
    conn.close()


def rinumera_sessione_copione(vecchio, nuovo):
    """La spunta "Completata" segue il copione al suo nuovo numero."""
    conn = get_connection()
    try:
        with conn:
            conn.execute("DELETE FROM sessioni_copioni WHERE numero_sessione = ?", (nuovo,))
            conn.execute("UPDATE sessioni_copioni SET numero_sessione = ? WHERE numero_sessione = ?", (nuovo, vecchio))
    finally:
        conn.close()


def get_npc_visibile(npc_id):
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("SELECT visibile_giocatrice FROM npc WHERE id = ?", (npc_id,))
    row = cur.fetchone()
    cur.close()
    conn.close()
    return bool(row[0]) if row else False


def set_npc_visibile(npc_id, visibile):
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("UPDATE npc SET visibile_giocatrice = ? WHERE id = ?", (1 if visibile else 0, npc_id))
    conn.commit()
    cur.close()
    conn.close()


def get_location_visibile(location_id):
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("SELECT visibile_giocatrice FROM locations WHERE id = ?", (location_id,))
    row = cur.fetchone()
    cur.close()
    conn.close()
    return bool(row[0]) if row else False


def set_location_visibile(location_id, visibile):
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("UPDATE locations SET visibile_giocatrice = ? WHERE id = ?", (1 if visibile else 0, location_id))
    conn.commit()
    cur.close()
    conn.close()


def get_quest_visibile(quest_id):
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("SELECT visibile_giocatrice FROM quest WHERE id = ?", (quest_id,))
    row = cur.fetchone()
    cur.close()
    conn.close()
    return bool(row[0]) if row else False


def set_quest_visibile(quest_id, visibile):
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("UPDATE quest SET visibile_giocatrice = ? WHERE id = ?", (1 if visibile else 0, quest_id))
    conn.commit()
    cur.close()
    conn.close()


def get_password_master():
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("SELECT password_master FROM impostazioni_sicurezza WHERE id = 1")
    row = cur.fetchone()
    cur.close()
    conn.close()
    return row[0] if row else None


def set_password_master(password_hash):
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("SELECT id FROM impostazioni_sicurezza WHERE id = 1")
    if cur.fetchone():
        cur.execute("UPDATE impostazioni_sicurezza SET password_master = ? WHERE id = 1", (password_hash,))
    else:
        cur.execute("INSERT INTO impostazioni_sicurezza (id, password_master) VALUES (1, ?)", (password_hash,))
    conn.commit()
    cur.close()
    conn.close()


def get_palette():
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("SELECT variabile, valore FROM palette_personalizzata")
    rows = cur.fetchall()
    cur.close()
    conn.close()
    return {r[0]: r[1] for r in rows}


def set_palette_colore(variabile, valore):
    conn = get_connection()
    cur = conn.cursor()
    cur.execute(
        """INSERT INTO palette_personalizzata (variabile, valore)
           VALUES (?, ?)
               ON CONFLICT (variabile) DO UPDATE SET valore = excluded.valore""",
        (variabile, valore),
    )
    conn.commit()
    cur.close()
    conn.close()


def sostituisci_palette(colori):
    """Toglie le personalizzazioni e mette questi colori; {} torna al tema di base."""
    conn = get_connection()
    try:
        with conn:
            conn.execute("DELETE FROM palette_personalizzata")
            conn.executemany("INSERT INTO palette_personalizzata (variabile, valore) VALUES (?, ?)", colori.items())
    finally:
        conn.close()


if __name__ == "__main__":
    init_db()
