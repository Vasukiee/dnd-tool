-- ============================================================
-- SCHEMA DATABASE CAMPAGNA DND
-- ============================================================

-- FAZIONI
CREATE TABLE IF NOT EXISTS fazioni (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    nome TEXT NOT NULL UNIQUE,
    nome_popolare TEXT,
    ideologia TEXT,
    territorio TEXT,
    relazione_pg TEXT DEFAULT 'neutrale',
    stato_attuale TEXT,
    note TEXT,
    attiva INTEGER DEFAULT 1         -- 0 se la fazione è stata distrutta/sciolta
);

-- LOCATIONS
CREATE TABLE IF NOT EXISTS locations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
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
CREATE TABLE IF NOT EXISTS npc (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    nome TEXT NOT NULL,
    ruolo TEXT,
    fazione_id INTEGER,
    location_attuale_id INTEGER,
    stato TEXT DEFAULT 'vivo',       -- vivo / morto / disperso / sconosciuto
    relazione_pg TEXT,
    descrizione_breve TEXT,
    note_caratteriali TEXT,
    livello_contaminazione INTEGER DEFAULT 0,  -- 0-5, progressione Oripatia
    ultima_apparizione_sessione INTEGER,
    note TEXT,
    visibile_giocatrice INTEGER DEFAULT 0,
    FOREIGN KEY (fazione_id) REFERENCES fazioni(id),
    FOREIGN KEY (location_attuale_id) REFERENCES locations(id)
);

-- QUEST
CREATE TABLE IF NOT EXISTS quest (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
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

-- Non più usata: agli incarichi si collegano i soggetti (quest_pg). I dati di prima restano
CREATE TABLE IF NOT EXISTS quest_npc (
    quest_id INTEGER NOT NULL,
    npc_id INTEGER NOT NULL,
    ruolo_nella_quest TEXT,           -- es. "obiettivo", "alleato", "informatore"
    PRIMARY KEY (quest_id, npc_id),
    FOREIGN KEY (quest_id) REFERENCES quest(id),
    FOREIGN KEY (npc_id) REFERENCES npc(id)
);

-- EVENTI (log di sessione, append-only)
CREATE TABLE IF NOT EXISTS episodi (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    numero INTEGER NOT NULL UNIQUE,
    titolo TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS eventi (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    sessione INTEGER NOT NULL,
    riassunto TEXT NOT NULL,
    conseguenze_attive TEXT,
    location_id INTEGER,
    data_inserimento TEXT DEFAULT (datetime('now')),
    episodio_id INTEGER REFERENCES episodi(id) ON DELETE SET NULL,
    FOREIGN KEY (location_id) REFERENCES locations(id)
);

-- RITROVAMENTI: oggetti trovati dal gruppo. Sessione e luogo sono quelli dell'evento
CREATE TABLE IF NOT EXISTS ritrovamenti (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    nome TEXT NOT NULL,
    evento_id INTEGER NOT NULL REFERENCES eventi(id),
    descrizione_breve TEXT NOT NULL DEFAULT '',
    classe TEXT NOT NULL DEFAULT '',
    fascicolo TEXT NOT NULL DEFAULT '',             -- Markdown; ||così|| è censurato (vedi fascicoli.py)
    didascalia TEXT NOT NULL DEFAULT '',
    immagine_id INTEGER REFERENCES immagini(id),
    visibile_giocatrice INTEGER NOT NULL DEFAULT 0
);

-- STATO DEI PERSONAGGI (una riga per personaggio giocante)
CREATE TABLE IF NOT EXISTS pg_stato (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    nome TEXT,
    classe TEXT,
    razza TEXT,
    condizione_fisica TEXT,
    ferite_attive TEXT,
    equipaggiamento TEXT,
    risorse TEXT,
    abilita_acquisite TEXT,
    sessione_corrente INTEGER DEFAULT 0,
    location_attuale_id INTEGER,
    note TEXT,
    hp_correnti            INTEGER,
    hp_massimi             INTEGER,
    background             TEXT,
    stadio_oripatia        INTEGER DEFAULT 0,
    oripatia_agente        TEXT,
    oripatia_vettore       TEXT,
    oripatia_progressione  TEXT,
    oripatia_risposta_arti TEXT,
    oripatia_prognosi      TEXT,
    oripatia_note          TEXT,
    stato                  TEXT DEFAULT 'sconosciuto',
    FOREIGN KEY (location_attuale_id) REFERENCES locations(id)
);

-- STATISTICHE DEI PERSONAGGI (valori liberi 1-10, N per PG)
CREATE TABLE IF NOT EXISTS pg_statistiche (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    pg_id           INTEGER NOT NULL,
    nome_statistica TEXT    NOT NULL,
    valore          INTEGER NOT NULL DEFAULT 5,
    posizione       INTEGER NOT NULL DEFAULT 0,
    FOREIGN KEY (pg_id) REFERENCES pg_stato(id) ON DELETE CASCADE
);

-- ABILITÀ SPECIALI DEI PERSONAGGI (N per PG, nome + descrizione libera)
CREATE TABLE IF NOT EXISTS pg_abilita (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    pg_id       INTEGER NOT NULL,
    nome        TEXT NOT NULL,
    descrizione TEXT,
    FOREIGN KEY (pg_id) REFERENCES pg_stato(id) ON DELETE CASCADE
);

-- COLLEGAMENTI molti a molti (vedi _PONTI in db.py)
CREATE TABLE IF NOT EXISTS locations_fazioni (      -- fazioni presenti in un luogo
    location_id INTEGER NOT NULL REFERENCES locations(id) ON DELETE CASCADE,
    fazione_id INTEGER NOT NULL REFERENCES fazioni(id),
    PRIMARY KEY (location_id, fazione_id)
);

CREATE TABLE IF NOT EXISTS pg_fazioni (             -- fazioni di appartenenza di un soggetto
    pg_id INTEGER NOT NULL REFERENCES pg_stato(id) ON DELETE CASCADE,
    fazione_id INTEGER NOT NULL REFERENCES fazioni(id),
    PRIMARY KEY (pg_id, fazione_id)
);

CREATE TABLE IF NOT EXISTS quest_pg (               -- soggetti coinvolti in un incarico
    quest_id INTEGER NOT NULL REFERENCES quest(id) ON DELETE CASCADE,
    pg_id INTEGER NOT NULL REFERENCES pg_stato(id) ON DELETE CASCADE,
    PRIMARY KEY (quest_id, pg_id)
);

CREATE TABLE IF NOT EXISTS quest_episodi (          -- episodi in cui si svolge un incarico
    quest_id INTEGER NOT NULL REFERENCES quest(id) ON DELETE CASCADE,
    episodio_id INTEGER NOT NULL REFERENCES episodi(id) ON DELETE CASCADE,
    PRIMARY KEY (quest_id, episodio_id)
);

-- FATTI ACCERTATI: non più usati, sostituiti dai ritrovamenti. I dati di prima restano
CREATE TABLE IF NOT EXISTS fatti_accertati (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    descrizione TEXT NOT NULL,
    sessione INTEGER,
    rilevanza TEXT DEFAULT 'media',
    note TEXT
);

-- Indici utili per le query di filtraggio più comuni
CREATE INDEX IF NOT EXISTS idx_npc_location ON npc(location_attuale_id);
CREATE INDEX IF NOT EXISTS idx_npc_stato ON npc(stato);
CREATE INDEX IF NOT EXISTS idx_quest_stato ON quest(stato);
CREATE INDEX IF NOT EXISTS idx_quest_location ON quest(location_id);
CREATE INDEX IF NOT EXISTS idx_eventi_sessione ON eventi(sessione);
CREATE INDEX IF NOT EXISTS idx_ritrovamenti_evento ON ritrovamenti(evento_id);

-- ============================================================
-- YOUTUBE
-- ============================================================

CREATE TABLE IF NOT EXISTS tracce_audio (
                                            id INTEGER PRIMARY KEY AUTOINCREMENT,
                                            nome TEXT NOT NULL,
                                            categoria TEXT NOT NULL,
                                            youtube_id TEXT NOT NULL,            -- solo l'ID del video, non l'URL intero (es. "P1rgc5FBPOM")
                                            timestamp_inizio INTEGER DEFAULT 0,
                                            note TEXT,
                                            location_id INTEGER,
                                            quest_id INTEGER,
                                            FOREIGN KEY (location_id) REFERENCES locations(id),
    FOREIGN KEY (quest_id) REFERENCES quest(id)
    );

CREATE INDEX IF NOT EXISTS idx_audio_categoria ON tracce_audio(categoria);
CREATE INDEX IF NOT EXISTS idx_audio_location ON tracce_audio(location_id);
CREATE INDEX IF NOT EXISTS idx_audio_quest ON tracce_audio(quest_id);

-- ============================================================
-- COPIONI CHECKED
-- ============================================================

CREATE TABLE IF NOT EXISTS sessioni_copioni (
                                                numero_sessione INTEGER PRIMARY KEY,
                                                completata INTEGER DEFAULT 0  -- 0 = bozza, 1 = visibile
);

CREATE TABLE IF NOT EXISTS palette_personalizzata (
    variabile TEXT PRIMARY KEY,
    valore    TEXT NOT NULL
);

-- PASSWORD MASTER per il toggle modalità giocatrice
CREATE TABLE IF NOT EXISTS impostazioni_sicurezza (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    password_master TEXT
);


-- ============================================================
-- INDAGINI A BIVI
-- Lo stato di una partita non è salvato: si ricava dalle mosse
-- (vedi indagini_motore.py).
-- ============================================================

-- Le immagini stanno qui dentro, così il backup resta un solo file.
CREATE TABLE IF NOT EXISTS immagini (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    impronta TEXT NOT NULL UNIQUE,       -- sha256: la stessa immagine si salva una volta
    mime TEXT NOT NULL,
    dati BLOB NOT NULL
);

CREATE TABLE IF NOT EXISTS indagini (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    titolo TEXT NOT NULL,
    descrizione TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS nodi (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    indagine_id INTEGER NOT NULL REFERENCES indagini(id) ON DELETE CASCADE,
    tipo TEXT NOT NULL CHECK (tipo IN ('prova', 'quesito', 'azione', 'esito')),
    titolo TEXT NOT NULL DEFAULT '',
    testo TEXT NOT NULL DEFAULT '',
    immagine_id INTEGER REFERENCES immagini(id),
    spazi INTEGER NOT NULL DEFAULT 2 CHECK (spazi BETWEEN 1 AND 6),   -- solo quesiti
    esito_tipo TEXT NOT NULL DEFAULT 'ipotesi' CHECK (esito_tipo IN ('ipotesi', 'soluzione')),
    segreta INTEGER NOT NULL DEFAULT 0,                               -- solo azioni: mai in live
    tentativi INTEGER NOT NULL DEFAULT 0,                             -- solo quesiti: 0 = illimitati
    fallimento_id INTEGER REFERENCES nodi(id) ON DELETE SET NULL,     -- azione che avviene quando finiscono
    scadenza INTEGER NOT NULL DEFAULT 0,                              -- solo quesiti: dopo quante azioni si chiude, 0 = mai
    scadenza_id INTEGER REFERENCES nodi(id) ON DELETE SET NULL,       -- azione che avviene alla scadenza
    x REAL NOT NULL DEFAULT 0,
    y REAL NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS combinazioni (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    quesito_id INTEGER NOT NULL REFERENCES nodi(id) ON DELETE CASCADE,
    testo TEXT NOT NULL DEFAULT ''       -- deduzione mostrata quando riesce
);

CREATE TABLE IF NOT EXISTS combinazioni_prove (
    combinazione_id INTEGER NOT NULL REFERENCES combinazioni(id) ON DELETE CASCADE,
    prova_id INTEGER NOT NULL REFERENCES nodi(id) ON DELETE CASCADE,
    PRIMARY KEY (combinazione_id, prova_id)
);

-- L'origine è un nodo oppure una singola combinazione di un quesito
CREATE TABLE IF NOT EXISTS collegamenti (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    indagine_id INTEGER NOT NULL REFERENCES indagini(id) ON DELETE CASCADE,
    da_nodo INTEGER REFERENCES nodi(id) ON DELETE CASCADE,
    da_combinazione INTEGER REFERENCES combinazioni(id) ON DELETE CASCADE,
    a_nodo INTEGER NOT NULL REFERENCES nodi(id) ON DELETE CASCADE,
    tipo TEXT NOT NULL CHECK (tipo IN ('apre', 'blocca')),
    CHECK ((da_nodo IS NULL) <> (da_combinazione IS NULL))
);

CREATE TABLE IF NOT EXISTS partite (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    indagine_id INTEGER NOT NULL REFERENCES indagini(id) ON DELETE CASCADE,
    nome TEXT NOT NULL,
    attiva INTEGER NOT NULL DEFAULT 0,          -- una sola in tutta l'app
    piazzamenti TEXT NOT NULL DEFAULT '{}',     -- JSON {quesito: [prova o null]}
    live TEXT NOT NULL DEFAULT '{}'             -- JSON: cosa mostra la finestra live
);

CREATE TABLE IF NOT EXISTS mosse (
    id INTEGER PRIMARY KEY AUTOINCREMENT,       -- l'id crescente è anche l'ordine
    partita_id INTEGER NOT NULL REFERENCES partite(id) ON DELETE CASCADE,
    tipo TEXT NOT NULL CHECK (tipo IN ('completa', 'risolvi', 'forza_apri', 'forza_blocca', 'forza_sblocca',
                                    'fallito', 'esame')),
    nodo_id INTEGER REFERENCES nodi(id) ON DELETE CASCADE,          -- assente negli esami che non danno nulla
    combinazione_id INTEGER REFERENCES combinazioni(id) ON DELETE CASCADE,
    oggetto_id INTEGER REFERENCES oggetti_scena(id) ON DELETE SET NULL    -- solo esami: cosa hanno esaminato
);

CREATE INDEX IF NOT EXISTS idx_nodi_indagine ON nodi(indagine_id);
CREATE INDEX IF NOT EXISTS idx_nodi_immagine ON nodi(immagine_id);
CREATE INDEX IF NOT EXISTS idx_combinazioni_quesito ON combinazioni(quesito_id);
CREATE INDEX IF NOT EXISTS idx_collegamenti_indagine ON collegamenti(indagine_id);
CREATE INDEX IF NOT EXISTS idx_partite_indagine ON partite(indagine_id);
CREATE INDEX IF NOT EXISTS idx_mosse_partita ON mosse(partita_id);
CREATE UNIQUE INDEX IF NOT EXISTS idx_partita_attiva ON partite(attiva) WHERE attiva = 1;

-- Scene: uno sfondo e gli oggetti incollati sopra. Posizione (del centro) e
-- dimensioni sono frazioni della tela, che è sempre 16:9.
CREATE TABLE IF NOT EXISTS scene (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    indagine_id INTEGER NOT NULL REFERENCES indagini(id) ON DELETE CASCADE,
    nome TEXT NOT NULL,
    ordine INTEGER NOT NULL DEFAULT 0,
    sfondo_id INTEGER REFERENCES immagini(id),
    adattamento TEXT NOT NULL DEFAULT 'riempi' CHECK (adattamento IN ('riempi', 'adatta'))
);

CREATE TABLE IF NOT EXISTS oggetti_scena (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    scena_id INTEGER NOT NULL REFERENCES scene(id) ON DELETE CASCADE,
    immagine_id INTEGER NOT NULL REFERENCES immagini(id),
    x REAL NOT NULL,
    y REAL NOT NULL,
    larghezza REAL NOT NULL,
    altezza REAL NOT NULL,
    rotazione REAL NOT NULL DEFAULT 0,          -- gradi
    specchio_x INTEGER NOT NULL DEFAULT 0,
    specchio_y INTEGER NOT NULL DEFAULT 0,
    opacita REAL NOT NULL DEFAULT 1,
    livello INTEGER NOT NULL DEFAULT 0,         -- più alto = più avanti
    bloccato INTEGER NOT NULL DEFAULT 0,        -- non si sposta per sbaglio nell'editor
    nome TEXT NOT NULL DEFAULT '',              -- nome e descrizione si vedono in live
    descrizione TEXT NOT NULL DEFAULT '',
    esaminabile INTEGER NOT NULL DEFAULT 1,
    scadenza INTEGER NOT NULL DEFAULT 0,        -- dopo quante azioni sparisce, 0 = mai
    scadenza_id INTEGER REFERENCES nodi(id) ON DELETE SET NULL,   -- azione che avviene allora
    nodo_id INTEGER REFERENCES nodi(id) ON DELETE SET NULL,   -- non più usato: vedi esami
    compare TEXT NOT NULL DEFAULT 'sempre' CHECK (compare IN ('sempre', 'disponibile')),
    dopo TEXT NOT NULL DEFAULT 'resta' CHECK (dopo IN ('resta', 'sparisce'))
);

-- Cosa si ottiene esaminando un oggetto, se il gruppo chiede la cosa giusta
CREATE TABLE IF NOT EXISTS esami (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    oggetto_id INTEGER NOT NULL REFERENCES oggetti_scena(id) ON DELETE CASCADE,
    richiesta TEXT NOT NULL DEFAULT '',         -- cosa devono dire di fare: solo per la Master
    nota TEXT NOT NULL DEFAULT '',              -- prova di caratteristica, CD…: solo per la Master
    risultato TEXT NOT NULL DEFAULT '',         -- cosa legge il gruppo
    nodo_id INTEGER REFERENCES nodi(id) ON DELETE SET NULL
);

CREATE INDEX IF NOT EXISTS idx_esami_oggetto ON esami(oggetto_id);
CREATE INDEX IF NOT EXISTS idx_scene_indagine ON scene(indagine_id);
CREATE INDEX IF NOT EXISTS idx_oggetti_scena ON oggetti_scena(scena_id);
