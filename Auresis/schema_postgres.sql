-- ============================================================
-- SCHEMA DATABASE CAMPAGNA DND — VERSIONE POSTGRES (Supabase)
-- ============================================================
-- Convertito da schema.sql (SQLite). Stessa struttura logica,
-- sintassi adattata a Postgres. Differenze principali:
--   - INTEGER PRIMARY KEY AUTOINCREMENT -> GENERATED ALWAYS AS IDENTITY
--   - datetime('now') -> NOW()
--   - i FOREIGN KEY sono sempre attivi in Postgres, non serve PRAGMA
-- ============================================================

-- FAZIONI
CREATE TABLE IF NOT EXISTS fazioni (
    id INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    nome TEXT NOT NULL UNIQUE,
    nome_popolare TEXT,
    ideologia TEXT,
    territorio TEXT,
    relazione_pg TEXT DEFAULT 'neutrale',
    stato_attuale TEXT,
    note TEXT,
    attiva INTEGER DEFAULT 1
);

-- LOCATIONS
CREATE TABLE IF NOT EXISTS locations (
    id INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    nome TEXT NOT NULL UNIQUE,
    tipo TEXT,
    descrizione_breve TEXT,
    fazione_controllante_id INTEGER,
    location_padre_id INTEGER,
    stato_attuale TEXT,
    note TEXT,
    visibile_giocatrice INTEGER DEFAULT 0,
    FOREIGN KEY (fazione_controllante_id) REFERENCES fazioni(id),
    FOREIGN KEY (location_padre_id) REFERENCES locations(id)
);

-- NPC
CREATE TABLE IF NOT EXISTS palette_personalizzata (
    variabile VARCHAR(100) PRIMARY KEY,
    valore VARCHAR(50) NOT NULL
);

CREATE TABLE IF NOT EXISTS npc (
    id INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    nome TEXT NOT NULL,
    ruolo TEXT,
    fazione_id INTEGER,
    location_attuale_id INTEGER,
    stato TEXT DEFAULT 'vivo',
    relazione_pg TEXT,
    descrizione_breve TEXT,
    note_caratteriali TEXT,
    livello_contaminazione INTEGER DEFAULT 0,
    ultima_apparizione_sessione INTEGER,
    note TEXT,
    visibile_giocatrice INTEGER DEFAULT 0,
    FOREIGN KEY (fazione_id) REFERENCES fazioni(id),
    FOREIGN KEY (location_attuale_id) REFERENCES locations(id)
);

-- QUEST
CREATE TABLE IF NOT EXISTS quest (
    id INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    nome TEXT NOT NULL,
    tipo TEXT DEFAULT 'side',
    stato TEXT DEFAULT 'attiva',
    location_id INTEGER,
    riassunto TEXT,
    obiettivo_attuale TEXT,
    sessione_inizio INTEGER,
    sessione_fine INTEGER,
    note TEXT,
    visibile_giocatrice INTEGER DEFAULT 0,
    FOREIGN KEY (location_id) REFERENCES locations(id)
);

-- Tabella ponte: NPC coinvolti in una quest (relazione molti-a-molti)

CREATE TABLE IF NOT EXISTS quest_locations (
    quest_id INTEGER NOT NULL REFERENCES quest(id) ON DELETE CASCADE,
    location_id INTEGER NOT NULL REFERENCES locations(id) ON DELETE CASCADE,
    ruolo TEXT,
    PRIMARY KEY (quest_id, location_id)
);

CREATE TABLE IF NOT EXISTS quest_npc (
    quest_id INTEGER NOT NULL,
    npc_id INTEGER NOT NULL,
    ruolo_nella_quest TEXT,
    PRIMARY KEY (quest_id, npc_id),
    FOREIGN KEY (quest_id) REFERENCES quest(id),
    FOREIGN KEY (npc_id) REFERENCES npc(id)
);

-- EVENTI (log di sessione, append-only)
CREATE TABLE IF NOT EXISTS eventi (
    id INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    sessione INTEGER NOT NULL,
    riassunto TEXT NOT NULL,
    conseguenze_attive TEXT,
    location_id INTEGER,
    data_inserimento TIMESTAMP DEFAULT NOW(),
    FOREIGN KEY (location_id) REFERENCES locations(id)
);

-- STATO DEL PERSONAGGIO (singola riga aggiornata, single-player)
CREATE TABLE IF NOT EXISTS pg_stato (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    nome TEXT,
    condizione_fisica TEXT,
    ferite_attive TEXT,
    equipaggiamento TEXT,
    risorse TEXT,
    abilita_acquisite TEXT,
    sessione_corrente INTEGER DEFAULT 0,
    location_attuale_id INTEGER,
    note TEXT,
    FOREIGN KEY (location_attuale_id) REFERENCES locations(id)
);

-- FATTI ACCERTATI
CREATE TABLE IF NOT EXISTS fatti_accertati (
    id INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    descrizione TEXT NOT NULL,
    sessione INTEGER,
    rilevanza TEXT DEFAULT 'media',
    note TEXT
);

-- TRACCE AUDIO
CREATE TABLE IF NOT EXISTS tracce_audio (
    id INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    nome TEXT NOT NULL,
    categoria TEXT NOT NULL,
    tipo_sorgente TEXT NOT NULL DEFAULT 'youtube' CHECK (tipo_sorgente IN ('youtube', 'file')),
    youtube_id TEXT,
    file_path TEXT,
    timestamp_inizio INTEGER DEFAULT 0,
    note TEXT,
    location_id INTEGER,
    quest_id INTEGER,
    FOREIGN KEY (location_id) REFERENCES locations(id),
    FOREIGN KEY (quest_id) REFERENCES quest(id)
);

-- SESSIONI COPIONI (stato completata/mostrabile)
CREATE TABLE IF NOT EXISTS sessioni_copioni (
    numero_sessione INTEGER PRIMARY KEY,
    completata INTEGER DEFAULT 0
);

-- PASSWORD MASTER per il toggle modalità giocatrice
CREATE TABLE IF NOT EXISTS impostazioni_sicurezza (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    password_master TEXT
);

-- Migrazioni per DB già esistenti
ALTER TABLE npc ADD COLUMN IF NOT EXISTS visibile_giocatrice INTEGER DEFAULT 0;
ALTER TABLE locations ADD COLUMN IF NOT EXISTS visibile_giocatrice INTEGER DEFAULT 0;
ALTER TABLE quest ADD COLUMN IF NOT EXISTS visibile_giocatrice INTEGER DEFAULT 0;
ALTER TABLE tracce_audio ALTER COLUMN youtube_id DROP NOT NULL;
ALTER TABLE tracce_audio ADD COLUMN IF NOT EXISTS tipo_sorgente TEXT NOT NULL DEFAULT 'youtube' CHECK (tipo_sorgente IN ('youtube', 'file'));
ALTER TABLE tracce_audio ADD COLUMN IF NOT EXISTS file_path TEXT;
ALTER TABLE tracce_audio ADD COLUMN IF NOT EXISTS marcatori TEXT; -- JSON: [{"nome", "tempo", "loop_da"}]
ALTER TABLE tracce_audio ADD COLUMN IF NOT EXISTS marcatori_auto JSONB; -- proposte dell'analisi audio (analisi_audio/batch.py)

-- FILE AUDIO CARICATI DALL'APP (byte separati da tracce_audio: le liste non li leggono)
CREATE TABLE IF NOT EXISTS audio_caricati (
    traccia_id INTEGER PRIMARY KEY REFERENCES tracce_audio(id) ON DELETE CASCADE,
    data       BYTEA NOT NULL,
    mime       TEXT NOT NULL,
    dimensione INTEGER NOT NULL,
    caricato_il TIMESTAMP DEFAULT NOW()
);
-- Solo il server (ruolo proprietario) li legge: niente accesso dalla REST API di Supabase.
ALTER TABLE audio_caricati ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON audio_caricati FROM anon, authenticated;

-- TAG AUDIO (sistema many-to-many)
-- NOTA: tracce_audio.categoria è mantenuta ma non più scritta da nuovo codice.
-- I dati storici restano per migrazione manuale.
CREATE TABLE IF NOT EXISTS tag_audio (
    id INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    nome TEXT NOT NULL UNIQUE
);

CREATE TABLE IF NOT EXISTS traccia_audio_tag (
    traccia_id INTEGER NOT NULL REFERENCES tracce_audio(id) ON DELETE CASCADE,
    tag_id     INTEGER NOT NULL REFERENCES tag_audio(id) ON DELETE CASCADE,
    PRIMARY KEY (traccia_id, tag_id)
);

-- Migrazioni per DB già esistenti
CREATE TABLE IF NOT EXISTS tag_audio (
    id INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    nome TEXT NOT NULL UNIQUE
);
CREATE TABLE IF NOT EXISTS traccia_audio_tag (
    traccia_id INTEGER NOT NULL REFERENCES tracce_audio(id) ON DELETE CASCADE,
    tag_id     INTEGER NOT NULL REFERENCES tag_audio(id) ON DELETE CASCADE,
    PRIMARY KEY (traccia_id, tag_id)
);

-- Indici utili per le query di filtraggio più comuni
CREATE INDEX IF NOT EXISTS idx_npc_location ON npc(location_attuale_id);
CREATE INDEX IF NOT EXISTS idx_npc_stato ON npc(stato);
CREATE INDEX IF NOT EXISTS idx_quest_stato ON quest(stato);
CREATE INDEX IF NOT EXISTS idx_quest_location ON quest(location_id);
CREATE INDEX IF NOT EXISTS idx_eventi_sessione ON eventi(sessione);
CREATE INDEX IF NOT EXISTS idx_audio_categoria ON tracce_audio(categoria);
CREATE INDEX IF NOT EXISTS idx_audio_location ON tracce_audio(location_id);
CREATE INDEX IF NOT EXISTS idx_audio_quest ON tracce_audio(quest_id);

-- ============================================================
-- INDAGINI (mappa a nodi stile Detroit: Become Human)
-- ============================================================

CREATE TABLE IF NOT EXISTS indagini (
    id INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    titolo TEXT NOT NULL,
    descrizione TEXT,
    attiva BOOLEAN NOT NULL DEFAULT TRUE,
    visibile_giocatrice BOOLEAN NOT NULL DEFAULT FALSE
);

CREATE TABLE IF NOT EXISTS nodi_indagine (
    id INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    indagine_id INTEGER NOT NULL REFERENCES indagini(id) ON DELETE CASCADE,
    numero_nodo INTEGER NOT NULL,
    titolo TEXT NOT NULL,
    descrizione TEXT,
    immagine_url TEXT,
    scoperto BOOLEAN NOT NULL DEFAULT FALSE,
    sbloccato_manualmente BOOLEAN NOT NULL DEFAULT FALSE,
    regola_sblocco TEXT NOT NULL DEFAULT 'TUTTI' CHECK (regola_sblocco IN ('TUTTI', 'ALMENO_UNO'))
);

CREATE TABLE IF NOT EXISTS collegamenti_nodi (
    id INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    indagine_id INTEGER NOT NULL REFERENCES indagini(id) ON DELETE CASCADE,
    nodo_genitore_id INTEGER NOT NULL REFERENCES nodi_indagine(id) ON DELETE CASCADE,
    nodo_figlio_id INTEGER NOT NULL REFERENCES nodi_indagine(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_nodi_indagine ON nodi_indagine(indagine_id);
CREATE INDEX IF NOT EXISTS idx_collegamenti_indagine ON collegamenti_nodi(indagine_id);
CREATE INDEX IF NOT EXISTS idx_collegamenti_figlio ON collegamenti_nodi(nodo_figlio_id);

ALTER TABLE nodi_indagine ADD COLUMN IF NOT EXISTS tipo_speciale TEXT DEFAULT NULL CHECK (tipo_speciale IN ('rivelazione', NULL));
ALTER TABLE nodi_indagine ADD COLUMN IF NOT EXISTS livello_sfx INTEGER CHECK (livello_sfx IN (1, 2, 3));
ALTER TABLE nodi_indagine ADD COLUMN IF NOT EXISTS livello_sfx_manuale BOOLEAN NOT NULL DEFAULT FALSE;
-- Etichetta player-safe ("La scrivania"): compare nella lista "Da esaminare"
-- della player view. Mai titolo o descrizione, che restano segreti fino allo sblocco.
ALTER TABLE nodi_indagine ADD COLUMN IF NOT EXISTS punto_interesse TEXT;

-- Rimuove le colonne di stato che ora vivono in stato_nodi_cronologia
ALTER TABLE nodi_indagine DROP COLUMN IF EXISTS scoperto;
ALTER TABLE nodi_indagine DROP COLUMN IF EXISTS sbloccato_manualmente;

CREATE TABLE IF NOT EXISTS cronologie_indagine (
    id INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    indagine_id INTEGER NOT NULL REFERENCES indagini(id) ON DELETE CASCADE,
    nome TEXT NOT NULL,
    attiva BOOLEAN NOT NULL DEFAULT FALSE,
    creata_il TIMESTAMP NOT NULL DEFAULT NOW(),
    scena_corrente INTEGER NOT NULL DEFAULT 0,
    sipario_aperto BOOLEAN NOT NULL DEFAULT FALSE
);
-- Migrazione per DB esistenti
ALTER TABLE cronologie_indagine ADD COLUMN IF NOT EXISTS scena_corrente INTEGER NOT NULL DEFAULT 0;
ALTER TABLE cronologie_indagine ALTER COLUMN scena_corrente SET DEFAULT 0;
ALTER TABLE cronologie_indagine ADD COLUMN IF NOT EXISTS sipario_aperto BOOLEAN NOT NULL DEFAULT FALSE;
-- Voci esca della lista "Da esaminare" già segnate come esaminate (array JSON di "scena|etichetta")
ALTER TABLE cronologie_indagine ADD COLUMN IF NOT EXISTS punti_extra_esaminati TEXT;
-- Scene in cui il master ha già mostrato la lista "Da esaminare" ai giocatori (array JSON)
ALTER TABLE cronologie_indagine ADD COLUMN IF NOT EXISTS liste_mostrate TEXT;
-- Spunti di conversazione (bottone @spunti del copione): i biglietti dei
-- personaggi già mostrati e quale è aperto ora (JSON, vedi db.modifica_spunti)
ALTER TABLE cronologie_indagine ADD COLUMN IF NOT EXISTS spunti TEXT;

CREATE TABLE IF NOT EXISTS stato_nodi_cronologia (
    id INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    cronologia_id INTEGER NOT NULL REFERENCES cronologie_indagine(id) ON DELETE CASCADE,
    nodo_id INTEGER NOT NULL REFERENCES nodi_indagine(id) ON DELETE CASCADE,
    scoperto BOOLEAN NOT NULL DEFAULT FALSE,
    sbloccato_manualmente BOOLEAN NOT NULL DEFAULT FALSE,
    UNIQUE (cronologia_id, nodo_id)
);

CREATE INDEX IF NOT EXISTS idx_cronologie_indagine ON cronologie_indagine(indagine_id);
CREATE INDEX IF NOT EXISTS idx_stato_nodi_cron ON stato_nodi_cronologia(cronologia_id);

-- GIF di sfondo per ogni scena di un'indagine.
-- L'immagine caricata da file vive in gif_data (BYTEA): il filesystem di
-- Render è effimero e i file salvati su disco spariscono a ogni deploy.
CREATE TABLE IF NOT EXISTS scene_indagine (
    id INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    indagine_id INTEGER NOT NULL REFERENCES indagini(id) ON DELETE CASCADE,
    numero_scena INTEGER NOT NULL,
    gif_url TEXT,
    gif_data BYTEA,
    gif_mime TEXT,
    gif_data_aggiornata TIMESTAMPTZ,
    UNIQUE (indagine_id, numero_scena)
);
-- Migrazione per DB esistenti
ALTER TABLE scene_indagine ADD COLUMN IF NOT EXISTS gif_data BYTEA;
ALTER TABLE scene_indagine ADD COLUMN IF NOT EXISTS gif_mime TEXT;
ALTER TABLE scene_indagine ADD COLUMN IF NOT EXISTS gif_data_aggiornata TIMESTAMPTZ;
-- Voci esca della lista "Da esaminare": si guardano ma non nascondono indizi (una per riga)
ALTER TABLE scene_indagine ADD COLUMN IF NOT EXISTS punti_extra TEXT;

-- Sfondo per luogo: una scena senza immagine propria eredita quella del suo
-- luogo, risalendo la catena location_padre_id. Tabella separata perché
-- get_all_locations_full fa SELECT locations.* e si porterebbe dietro i BYTEA.
ALTER TABLE scene_indagine ADD COLUMN IF NOT EXISTS location_id INTEGER REFERENCES locations(id) ON DELETE SET NULL;
CREATE TABLE IF NOT EXISTS sfondi_location (
    location_id INTEGER PRIMARY KEY REFERENCES locations(id) ON DELETE CASCADE,
    url TEXT,
    data BYTEA,
    mime TEXT,
    aggiornato TIMESTAMPTZ
);
-- Come le altre tabelle di public: l'app si connette come owner e non ne risente.
ALTER TABLE sfondi_location ENABLE ROW LEVEL SECURITY;

-- Lavagna indizi: una scena marcata come "lavagna" apre nella player view la
-- bacheca in cuoio dove il master dispone e collega gli indizi raccolti.
-- Lo stato della bacheca vive nella cronologia: ogni run ha la sua.
-- lavagna = JSON {"posizioni": {"<nodo_id>": [x, y]}, "rimossi": [id], "fili": [[a, b]]}
-- con x, y frazioni 0..1 della bacheca (centro della carta).
-- Aggiunte anche a runtime da db.assicura_colonne_lavagna.
ALTER TABLE scene_indagine ADD COLUMN IF NOT EXISTS lavagna BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE cronologie_indagine ADD COLUMN IF NOT EXISTS lavagna TEXT;

-- Orologio di scena: nelle scene che lo prevedono la player view mostra un
-- orologio da taschino che avanza di una tacca per ogni cosa esaminata lì
-- (indizi scoperti ed esche). La soglia è un segno sul quadrante.
-- Le tacche si contano dalla cronologia; orologio_offset = JSON {"<scena>": n}
-- con le correzioni manuali del master. Aggiunte anche da db.assicura_colonne_orologio.
ALTER TABLE scene_indagine ADD COLUMN IF NOT EXISTS orologio BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE scene_indagine ADD COLUMN IF NOT EXISTS orologio_soglia INTEGER;
-- La sirena suona da sola quando l'orologio passa la soglia (player e vista live)
ALTER TABLE scene_indagine ADD COLUMN IF NOT EXISTS orologio_sirena BOOLEAN NOT NULL DEFAULT FALSE;
-- Vecchio "orologio manuale" di scena: sostituito dall'alba qui sotto (le
-- scene che lo avevano sono migrate da db._migra_orologi_manuali).
ALTER TABLE scene_indagine ADD COLUMN IF NOT EXISTS orologio_manuale BOOLEAN NOT NULL DEFAULT FALSE;
-- Alba: il tempo della partita, non di una scena. Parte entrando nella scena
-- marcata alba_inizio (che ne tiene soglia e sirena), avanza solo a mano
-- (bottone @tempo del copione, +1/−1 della vista live) e si spegne con
-- @tempo-reset. Vive nella cronologia e può coesistere con l'orologio di
-- scena. In player view è la luce dello sfondo, dall'alba fredda al sole alto.
-- In ritardo da soglia tacche in su. Aggiunte anche da db.assicura_colonne_orologio.
ALTER TABLE scene_indagine ADD COLUMN IF NOT EXISTS alba_inizio BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE scene_indagine ADD COLUMN IF NOT EXISTS alba_soglia INTEGER;
ALTER TABLE scene_indagine ADD COLUMN IF NOT EXISTS alba_sirena BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE cronologie_indagine ADD COLUMN IF NOT EXISTS alba_attiva BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE cronologie_indagine ADD COLUMN IF NOT EXISTS alba_tacche INTEGER NOT NULL DEFAULT 0;
ALTER TABLE cronologie_indagine ADD COLUMN IF NOT EXISTS orologio_offset TEXT;
ALTER TABLE cronologie_indagine ADD COLUMN IF NOT EXISTS lavagna_versione INTEGER NOT NULL DEFAULT 0;
-- Cosa mostra la player view: la lavagna o gli indizi classici. Si accende da
-- solo entrando in una scena marcata lavagna, e il copione lo commuta ovunque.
ALTER TABLE cronologie_indagine ADD COLUMN IF NOT EXISTS lavagna_aperta BOOLEAN NOT NULL DEFAULT FALSE;

-- Scena "solo GIF" (di solito il finale): nella player view sparisce tutta
-- l'HUD degli indizi e resta solo lo sfondo animato, a schermo intero.
-- Aggiunta anche a runtime da db.assicura_colonne_lavagna.
ALTER TABLE scene_indagine ADD COLUMN IF NOT EXISTS solo_gif BOOLEAN NOT NULL DEFAULT FALSE;

-- Migrazione per testo dei copioni salvato nel database
ALTER TABLE sessioni_copioni ADD COLUMN IF NOT EXISTS testo_md TEXT;

CREATE TABLE IF NOT EXISTS impostazioni_globali (
    chiave TEXT PRIMARY KEY,
    valore_text TEXT,
    valore_bytea BYTEA,
    valore_mime TEXT
);
ALTER TABLE sessioni_copioni ADD COLUMN IF NOT EXISTS data_modifica TIMESTAMP DEFAULT NOW();

-- ============================================================
-- INDICI PERFORMANCE / MAPPA RELAZIONALE
-- ============================================================
CREATE INDEX IF NOT EXISTS idx_npc_fazione ON npc(fazione_id);
CREATE INDEX IF NOT EXISTS idx_npc_location ON npc(location_attuale_id);
CREATE INDEX IF NOT EXISTS idx_npc_stato ON npc(stato);
CREATE INDEX IF NOT EXISTS idx_npc_visibile ON npc(visibile_giocatrice);
CREATE INDEX IF NOT EXISTS idx_quest_stato ON quest(stato);
CREATE INDEX IF NOT EXISTS idx_quest_tipo ON quest(tipo);
CREATE INDEX IF NOT EXISTS idx_quest_location ON quest(location_id);
CREATE INDEX IF NOT EXISTS idx_quest_visibile ON quest(visibile_giocatrice);
CREATE INDEX IF NOT EXISTS idx_quest_locations_location ON quest_locations(location_id);
CREATE INDEX IF NOT EXISTS idx_quest_npc_npc ON quest_npc(npc_id);
CREATE INDEX IF NOT EXISTS idx_locations_fazione ON locations(fazione_controllante_id);
CREATE INDEX IF NOT EXISTS idx_locations_padre ON locations(location_padre_id);
CREATE INDEX IF NOT EXISTS idx_locations_visibile ON locations(visibile_giocatrice);
CREATE INDEX IF NOT EXISTS idx_eventi_location ON eventi(location_id);
CREATE INDEX IF NOT EXISTS idx_eventi_sessione ON eventi(sessione);
CREATE INDEX IF NOT EXISTS idx_audio_location ON tracce_audio(location_id);
CREATE INDEX IF NOT EXISTS idx_audio_quest ON tracce_audio(quest_id);

-- ============================================================
-- NOTE DEL MASTER (riservate: ramo del copione giocato, verità nascoste,
-- continuità). Lette e scritte solo dalla pagina /master/note; incluse nel backup.
-- ============================================================
CREATE TABLE IF NOT EXISTS note_master (
    id SERIAL PRIMARY KEY,
    sessione INTEGER NOT NULL UNIQUE,
    ramo_giocato TEXT,
    note TEXT,
    aggiornato TIMESTAMPTZ NOT NULL DEFAULT now()
);
-- Nessuna policy: il server usa il ruolo proprietario delle tabelle, anon e
-- authenticated non devono poterla leggere dalla REST API di Supabase.
ALTER TABLE note_master ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON note_master FROM anon, authenticated;
REVOKE ALL ON SEQUENCE note_master_id_seq FROM anon, authenticated;
