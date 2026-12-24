# Strumento Campagna DnD - Guida d'uso

Questo strumento fa da interfaccia per gestire lo stato della tua campagna. Hai **due modi equivalenti** di usarlo: una dashboard web con interfaccia grafica (consigliata, "Il Registro") oppure due script da terminale. Entrambi leggono e scrivono lo stesso database (in locale o in cloud), quindi puoi alternarli liberamente.

## Cosa contiene la cartella

Tutto il codice principale è stato raggruppato all'interno della cartella `Auresis/`:

```text
dnd_tool/
└── Auresis/
    ├── schema.sql              ← struttura del database locale (SQLite)
    ├── schema_postgres.sql     ← struttura del database cloud (Postgres)
    ├── db.py                   ← astrazione e connessione dinamica al database
    ├── copioni.py              ← motore di lettura e parsing dei copioni
    │
    ├── app.py                  ← DASHBOARD WEB: lancia questo per l'interfaccia grafica
    ├── auth.py                 ← chi è master e chi vede solo la vista giocatrice
    ├── blueprints/indagini.py  ← le pagine delle Indagini (editor, live, vista giocatrice)
    ├── templates/              ← le pagine HTML della dashboard
    ├── static/                 ← stile (CSS), script (JS) e risorse multimediali (audio, gif)
    ├── copioni/                ← i file testuali delle sessioni (.md), creati al primo uso
    ├── tests/                  ← test automatici (vedi "Test" più sotto)
    │
    ├── imposta_password.py     ← imposta la password master (da fare una volta)
    ├── popola_iniziale.py      ← dati di apertura della campagna (facoltativo)
    ├── seed_indagine_demo.py   ← un'indagine dimostrativa con tutti i casi della vista live
    └── aggiorna_sessione.py    ← ALTERNATIVA DA TERMINALE: registra eventi
```

## Setup iniziale (una volta sola)

1. Assicurati di avere Python 3 installato.
2. Entra nella cartella del progetto:
   ```bash
   cd Auresis
   ```
3. Installa le librerie necessarie:
   ```bash
   pip install -r requirements.txt
   ```
4. **Zero configurazioni per il locale**: l'app crea automaticamente un database SQLite (`campagna.db`) nel tuo computer per iniziare subito a giocare. 
   *(Opzionale)* Se intendi usare il progetto in **cloud** su piattaforme dal file system effimero (Render, Supabase), crea un file `.env` dentro la cartella `Auresis/` e inserisci il link al tuo database Postgres:
   ```env
   DATABASE_URL="postgresql://utente:password@host:porta/dbname"
   ```
   L'app rileverà il link e salverà copioni e immagini in cloud invece che in locale.
   Nello stesso `.env` puoi anche impostare una `SECRET_KEY` per firmare le sessioni; se non lo fai, l'app ne genera una al primo avvio e la salva nel database, quindi non è obbligatorio.
5. **Imposta la password master** (serve per poter scrivere, vedi sotto):
   ```bash
   python3 imposta_password.py
   ```

## Master e giocatrice

Chi apre il Registro senza password è in **vista giocatrice**: sola lettura, e solo di ciò che il master ha reso visibile. Personaggi, luoghi, incarichi e indagini nascono nascosti; li riveli uno alla volta dalla rispettiva lista (il pulsante *Nascosto / Mostrabile alla giocatrice* cambia stato sul posto, senza ricaricare la pagina). Una voce nascosta non compare da nessuna parte nella vista giocatrice: né nelle liste, né nella ricerca, né nella mappa, né tra i collegamenti delle schede visibili (i membri di una fazione, chi si trova in un luogo, i personaggi di un incarico).

Per lavorare come master clicca l'icona dell'occhio in fondo alla barra laterale e inserisci la password. Dalla stessa icona torni alla vista giocatrice, per controllare cosa vedrà lei. Dopo 5 password sbagliate lo sblocco si blocca per 15 minuti.

Cronaca, Verità accertate, Fazioni e Il Soggetto sono sempre visibili a entrambe.

## Uso: la dashboard web (consigliata)

Entra nella cartella `Auresis/` ed esegui:
```bash
python3 app.py
```

Poi apri il browser su **http://127.0.0.1:5000**. Lascia il terminale aperto in background mentre usi la dashboard (è il server che la fa funzionare); per chiuderla, torna al terminale e premi `Ctrl+C`. 

La sidebar a sinistra ti porta tra:
- **Sommario**: i numeri della campagna a colpo d'occhio (NPC vivi, quest attive, sessioni giocate).
- **Personaggi**: schede NPC. Il bordo dorato a sinistra di ogni card si allarga in base al livello di Auris Cancer registrato.
- **Fazioni**, **Luoghi**, **Incarichi**: cataloghi con dettaglio e form di modifica.
- **Cronaca**: il log delle sessioni giocate (eventi) e dei Fatti Accertati.
- **Indagini**: pagine dinamiche (Editor e Live) per gestire puzzle e investigazioni, con mappe visive, sblocchi e sfondi scena animati (GIF). Nella live un clic su un indizio ancora bloccato apre testo e immagine da leggere prima, con Sblocca dentro; *← Indietro* e *Avanza →* cambiano scena senza perdere gli indizi scoperti (tornare alla scena 0 riapre il sipario, e lo chiede prima).
- **I Copioni**: dove puoi leggere le trascrizioni romanzate delle sessioni arricchite dall'audio ambientale in background.
- **Il Soggetto**: la scheda del tuo personaggio.

Qualche comodità mentre lavori:
- **Ctrl+K** apre la ricerca rapida da qualunque pagina.
- **Ctrl+S** salva la scheda che stai modificando; se provi a uscire con modifiche non salvate, il browser ti avvisa.
- **L'editor dei copioni** tiene anche una bozza nel browser: se esci senza salvare, alla riapertura la puoi recuperare (le immagini appena incollate vanno rimesse). Se il copione è cambiato altrove mentre lo scrivevi, *Salva* non copre niente: ti fa vedere la versione nuova e scegli tu se sovrascriverla.
- Cambiare il nome di una scheda la rinomina (collegamenti compresi); se il nome è già usato da un'altra voce, il Registro te lo dice invece di sovrascriverla.
- **Backup** (in fondo alla barra laterale) scarica tutta la campagna in un file JSON. Fallo prima di ogni sessione importante.

## Uso: gli script da terminale (alternativa)

Se preferisci non aprire il browser, assicurati di essere in `Auresis/` e lancia:

```bash
python3 aggiorna_sessione.py  # menu per registrare eventi/NPC/quest dopo aver giocato
```

## Note pratiche

- **Architettura Ibrida**: Se cloni il progetto e lo usi sul tuo computer, l'app usa `campagna.db` (SQLite) e salva copioni come file Markdown e immagini su disco in `static/scene_gifs`. Se usi il `.env` con un `DATABASE_URL` (es. Supabase), l'app si connette a Postgres e memorizza file e testo nel database per garantirne la persistenza in hosting come Render.
- **Multimedialità**: Puoi associare tracce audio e GIF di sfondo alle tue Indagini e Copioni. Il codice gestisce automaticamente il caching per un'esperienza fluida.
- **Colonna sonora sincronizzata**: in Audio → Nuova traccia puoi caricare un brano (MP3/OGG/M4A/WAV/FLAC, max 16 MB, salvato nel database). Da "Marcatori" segni i punti del brano (es. `climax`) e, se vuoi, un "loop da". Nel copione `@audio: Nome` avvia il brano e `@cue: climax` va sulla riga del dialogo. Il player mostra quanto manca al marcatore; se la musica ci arriva prima di te, ripete il pezzo d'attesa finché non premi *Prosegui* o il pulsante `@cue`. Il volume scelto a mano resta per i brani dopo; *Sfuma e ferma* porta al silenzio senza stacchi.
- **Soundboard**: nove effetti accanto al copione, sopra la musica: finché ne suona uno la musica si abbassa, poi risale. Un secondo clic sulla casella ferma l'effetto. Mentre musica o effetti suonano, menu, intestazione e Ctrl+K aprono le pagine in una scheda nuova.
- **Vista giocatrice da trasmettere**: un indizio appena sbloccato sale in primo piano al centro (immagine, titolo, testo) per circa 5 secondi e poi vola al suo posto nel grafo; la rivelazione ha una sequenza sua. Un clic lo chiude subito. A sipario chiuso, con la lavagna aperta e nelle scene "solo GIF" non compare. Se sposti o ingrandisci la vista, il doppio clic sullo sfondo la rimette a posto (succede da solo al prossimo indizio o cambio di scena). Il titolo in alto riporta alle indagini.
- **Spunti di conversazione**: un biglietto in alto a destra nella vista giocatrice, con il personaggio che ha davanti e gli argomenti di cui può parlargli. Suggerisce e basta: lei può chiedere qualunque altra cosa. Nel copione (pulsante 💬 dell'editor) si scrive così:
  ```text
  @spunti: 4-18 | Il carrettiere
  Il figlio di Berto.
  - Il suo lavoro
  - La visita
  @fine-spunti
  ```
  La riga sotto il nome è un promemoria facoltativo; il numero prima del trattino è l'indagine. Il biglietto compare solo quando premi *Mostra alla giocatrice*. Cliccando una voce nel copione la segni come già chiesta e sullo schermo si spegne. Un secondo blocco con lo stesso nome, più avanti, aggiunge argomenti al biglietto: serve per ciò che ha senso chiedere solo dopo una certa risposta. Il biglietto si chiude al cambio scena, con *Chiudi* o aprendo quello di un altro personaggio. Se manca `@fine-spunti` il blocco lo segnala nel copione e non si può mostrare. I blocchi non compaiono nel copione pubblico né nella ricerca della giocatrice, quindi scrivi nelle voci solo argomenti che non anticipano la risposta.
- **Marcatori per YouTube**: il server non scarica mai i video. Sul proprio computer `analisi_audio/.venv/bin/python analisi_audio/esporta.py --id N` analizza la traccia e scrive un file in `analisi_audio/out/youtube/`; nell'app si carica quel file da Audio → Marcatori. Il player del copione comanda il video (salti, loop d'attesa, `@cue`) e ha il volume fuori dal riquadro.
- **Auris Cancer**: ogni NPC ha un campo contaminazione (0-5) puramente narrativo, starà a te tracciarne il peso.

## Se qualcosa non funziona

- **La dashboard non si apre**: verifica che il terminale mostri `Running on http://127.0.0.1:5000`. Se stai usando Supabase in cloud e ti dà errore di connessione, verifica che la variabile `DATABASE_URL` nel `.env` sia corretta.
- **Una pagina dà errore**: il messaggio nel terminale di solito indica la riga esatta in cui l'app si è bloccata.
- **"Sblocca la modalità master"**: non hai ancora inserito la password, o non l'hai mai impostata (`python3 imposta_password.py`).


## Variabili d'ambiente

Tutte facoltative; vanno nel file `Auresis/.env` o nelle impostazioni dell'hosting.

| Variabile | A cosa serve |
|---|---|
| `DATABASE_URL` | Collegamento a Postgres. Se manca, si usa SQLite in locale. |
| `SECRET_KEY` | Chiave che firma le sessioni. Se manca, viene generata e salvata nel database. |
| `STORAGE_MODE` | `disk` o `db`: dove salvare copioni e immagini. Di default `disk` con SQLite, `db` con Postgres. |
| `SQLITE_PATH` | Percorso alternativo per il file SQLite (di default `Auresis/campagna.db`). |
| `SESSION_COOKIE_SECURE` | `1` per inviare il cookie solo su HTTPS (su Render è automatico). |
| `SUPABASE_URL`, `SUPABASE_BUCKET` | Per elencare gli effetti sonori caricati su Supabase Storage. |
| `REGISTRO_URL` | Indirizzo del sito online. Serve a `sessione_locale.py`, che lo visita ogni 5 minuti perché non si addormenti mentre giocate e lo usa per i collegamenti «Apri online». Se manca, all'avvio te lo ricorda. |
| `FLASK_DEBUG` | `1` per il debugger di Flask. Solo in locale. |
| `DEBUG_TIMING` | `1` per stampare nel log, per ogni richiesta, tempo totale, CPU, numero di query e tempo passato sul database. |

## Test

```bash
cd Auresis
pip install -r requirements-dev.txt
python3 -m pytest tests
```

I test girano su un database SQLite temporaneo: non toccano `campagna.db` né il database in cloud, anche se hai un `.env` configurato. Controllano i permessi (chi non è master non scrive), la modifica delle schede e soprattutto che nella vista giocatrice non trapeli nulla di nascosto. Su GitHub partono da soli a ogni push e pull request.

## Condurre la sessione dal PC, senza ritardi

Il sito online ha un ritardo inevitabile tra il click nel copione e ciò che appare sullo schermo. Se la giocatrice segue la partita in streaming, puoi condurre dal tuo PC e lasciare online solo la sua lavagna. Nella cartella `Auresis/`, con `DATABASE_URL` del database online (più `SUPABASE_URL`, per la soundboard, e `REGISTRO_URL`, perché il sito non si addormenti) nel `.env`:

```bash
python3 sessione_locale.py
```

Copia la campagna sul PC (copioni, immagini, musica caricata, effetti della soundboard) e apre il Registro su **http://127.0.0.1:5000**: da lì usi copione e live view, e trasmetti la vista giocatrice. I brani di YouTube arrivano sempre da YouTube.

- **Gli indizi che sblocchi** arrivano da soli sul sito online, dove la giocatrice apre la sua lavagna e la riordina quando vuole, anche a PC spento. Le sue modifiche si vedono nel tuo stream, e le tue sulla sua lavagna.
- **Se cade la rete** continui a giocare: indizi e scene partono da soli quando torna. Solo la lavagna non si può spostare dal PC finché manca il collegamento, e le pagine è meglio averle già aperte. L'avviso in basso a destra, che nella vista giocatrice non compare, dice se la lavagna online è aggiornata.
- **A fine sessione** premi `Ctrl+C` nel terminale e aspetta "Tutto online": partono anche orologio, alba, spunti e liste. Se il programma si chiude di colpo non perdi niente: parte tutto al prossimo avvio.
- **Se la copia nuova non riesce** (rete, disco pieno, un errore) il programma dice perché e parte da quella che c'è già sul PC, anche se è di una versione precedente dell'app. La sostituisce solo quando ciò che contiene è arrivato online o è stato messo da parte in un file `non-inviata-….db`.
- **Copioni e schede** in questa modalità si leggono soltanto: si modificano sul sito online, e valgono dalla copia successiva.
- **Appena parte tocca già il sito online:** nelle partite attive con almeno un indizio sbloccato apre il sipario, e se serve torna a una scena che lei ha già visto, perché possa usare la lavagna. Vale anche per una prova.
- Sipario chiuso e scene "solo GIF" non arrivano online, perché le nasconderebbero la lavagna. Una scena preparata a sipario chiuso arriva quando lo apri.
- **L'indagine deve essere visibile alla giocatrice** sul sito online, altrimenti non può aprire la lavagna: l'avviso te lo ricorda.
- **Se una cosa è cambiata sia sul PC sia online** (scena, orologio, partita attiva) resta quella online, con un avviso nel terminale. Gli indizi si sommano sempre.
- Gli slot della soundboard si ricordano nel browser per ogni indirizzo: la prima volta sul PC vanno riassegnati.

`python3 sessione_locale.py --senza-copia` riparte subito dalla copia già sul PC (utile se il programma si è chiuso a metà sessione). La copia sta in `Auresis/sessione_locale_dati/`, contiene l'intera campagna e non va condivisa.

## Deploy su Render (free)

Root directory `Auresis/`, start command:

```bash
gunicorn app:app
```

Worker, thread, timeout e formato del log (con la durata di ogni richiesta, `%(D)s`, in microsecondi) stanno in `Auresis/gunicorn.conf.py`, che gunicorn legge da solo: 2 worker da 4 thread. Senza quel file il comando qui sopra avvierebbe un solo worker che serve una richiesta alla volta.

Il ping keep-alive (`heartbeat.js`) gira solo sulla pagina del copione: live view e player view non lo caricano.

### Limiti del piano gratuito, e cosa aspettarsi

- **Render** spegne il servizio dopo 15 minuti senza visite; la prima pagina dopo lo spegnimento impiega circa un minuto. Se conduci dal sito, durante la sessione non succede (live view e player view interrogano il server di continuo). Se conduci dal PC quelle pagine parlano con il PC: il sito resta sveglio solo con `REGISTRO_URL` nel `.env`. Fuori sessione si addormenta comunque: apri il sito un minuto prima che le serva.
- **Supabase** mette in pausa il progetto dopo una settimana senza attività sul database, e da lì l'app non funziona finché non lo riattivi dalla dashboard di Supabase. Per evitarlo c'è `.github/workflows/keepalive.yml`, che visita `/salute` una volta al giorno: si attiva impostando nel repository la variabile `REGISTRO_URL` con l'indirizzo del sito.
- **La distanza tra server e database** è ciò che decide la velocità: ogni query è un viaggio di rete, e una pagina ne fa da 1 a 13. Crea il servizio Render nella regione più vicina a quella del progetto Supabase (per un progetto in Irlanda, Francoforte). Per misurarla apri `/salute`: `db_ms` è il tempo di una query minima. Sotto i 30 ms va tutto bene; sopra i 100 ms le azioni della live view superano il secondo.

Note di performance: la vista giocatrice ridisegna solo quando `stato-player` cambia (ETag + confronto del contenuto), gli sfondi caricati vengono ridimensionati a max 1920px e salvati in WebP (le GIF animate diventano statiche) e le route sfondo servono `Cache-Control` + `ETag`.
