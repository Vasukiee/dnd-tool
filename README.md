# Campaign Tool — Gestionale per campagne RPG single-player

Strumento locale per gestire lo stato di una campagna di gioco di ruolo
single-player: NPC, location, fazioni, quest, log di sessione e copioni.
Gira interamente sul tuo computer, senza connessioni esterne.

## Requisiti

- Python 3.8+
- Nessuna dipendenza esterna: il database è SQLite, incluso nella libreria standard di Python.

## Installazione

1. Estrai il progetto in una cartella locale.

2. Installa le dipendenze Python:
   ```
   pip install -r requirements.txt
   ```
   Su Arch e altre distribuzioni che bloccano `pip`, usa un ambiente virtuale:
   ```
   python -m venv .venv
   .venv/bin/pip install -r requirements.txt
   ```
   e poi avvia tutto con `.venv/bin/python` al posto di `python3`.

3. Inizializza il database (crea `dati/campagna.db` con tutte le tabelle):
   ```
   python3 db.py
   ```

4. (Opzionale) Popola il database con dati demo di esempio:
   ```
   python3 popola_iniziale.py
   ```
   Puoi usare lo script come punto di partenza e modificarlo con i dati
   della tua campagna, oppure inserire tutto direttamente dalla dashboard.

## Avvio

```
python3 app.py
```

Apri il browser su **http://127.0.0.1:5000**. Lascia il terminale aperto
finché usi la dashboard; per chiuderla, `Ctrl+C`.

Tutti i dati stanno in `dati/campagna.db`. La cartella `dati/` non finisce mai
su GitHub e gli aggiornamenti non la toccano. Un `campagna.db` di prima, accanto
ad `app.py`, viene spostato lì da solo al primo avvio.

## Struttura della cartella

```
campaign_tool/
├── schema.sql           ← struttura del database (SQLite)
├── db.py                ← accesso al database
│
├── app.py               ← dashboard web (lancia questo)
├── templates/           ← pagine HTML della dashboard
├── static/style.css     ← stile visivo
│
├── aggiorna_sessione.py ← alternativa da terminale: aggiorna dati post-sessione
│
├── dati/                ← database e copie di sicurezza (solo sul tuo computer)
└── copioni/             ← script delle sessioni in markdown (solo sul tuo computer)
```

## Usare la dashboard

La sidebar sinistra dà accesso a:

- **Sommario** — statistiche rapide e ultimi eventi
- **Personaggi** — schede NPC con tutti i campi (incluso livello Oripatia)
- **Fazioni**, **Luoghi**, **Incarichi** — cataloghi con form di modifica. Un luogo ha le fazioni
  presenti; un incarico i soggetti coinvolti e gli episodi in cui si svolge
- **Indagini** — prove, quesiti e bivi da giocare con il gruppo (vedi sotto)
- **Cronaca** — log delle sessioni
- **Ritrovamenti** — gli oggetti trovati, ognuno con il suo fascicolo (vedi sotto)
- **Soggetti** — schede dei personaggi giocanti, con le fazioni di appartenenza
- **Copioni** — script delle sessioni in markdown
- **Audio** — tracce YouTube collegate a location e quest

## Indagini

Un'indagine è un grafo di quattro tipi di nodo:

- **Prova** — si raccoglie e finisce in archivio
- **Quesito** — una domanda con da 1 a 6 spazi, dove piazzare le prove
- **Azione** — una scelta o un fatto del gruppo ("hanno lasciato scappare il testimone")
- **Esito** — un'ipotesi (tappa intermedia) o una soluzione (finale)

Ogni nodo può **aprirne** o **bloccarne** altri; nei quesiti è la singola
combinazione di prove a decidere la strada. Un nodo che nessuno apre è
disponibile dall'inizio. Il blocco vince sempre sull'apertura.

Un quesito può avere **tentativi limitati**: ogni "Non regge" ne consuma uno, e quando
finiscono la strada si chiude. Puoi far avvenire anche un'azione, che apre o blocca
altro ("arriva l'alba").

Prove e testimoni possono **sparire** dopo un certo numero di azioni: la lettera brucia,
un testimone se ne va. Si imposta sull'oggetto in scena o sul quesito, e solo la regia
vede il conto. È un'azione ogni risposta a "Cosa fate?"; aprire un oggetto e richiuderlo
no. Il conto parte quando il gruppo lo vede, e ciò che è già stato preso resta loro.

Per due testimonianze contrastanti, di cui solo una porta avanti: fai aprire alla
stessa combinazione due quesiti, e collega a qualcos'altro solo uno dei due. L'altro
si può risolvere lo stesso: la sua deduzione resta sulla lavagna, senza seguito.

1. **Editor** — aggiungi i nodi e trascina il pallino di una carta su un'altra
   per collegarle. Le immagini si incollano con Ctrl+V. Il salvataggio è automatico.
2. **Scene** — uno sfondo fisso e le immagini che ci incolli sopra, da spostare,
   ridimensionare, ruotare e specchiare. Dai a ogni oggetto un nome e una
   descrizione neutra, poi aggiungi gli **esami**: cosa devono chiedere, cosa
   scoprono e quale prova ottengono, se ce n'è una.
3. **Nuova partita** — una per gruppo: la stessa indagine si può rigiocare.
4. **Regia** — cliccare un oggetto lo mostra soltanto: il gruppo deve dire cosa fa.
   *Concedi* l'esame giusto, oppure rispondi *Niente di utile* se guardano nel
   posto sbagliato. Poi piazza le prove negli spazi e premi *Conferma*.
   *Annulla* toglie una mossa alla volta con tutte le sue conseguenze; da ogni
   nodo puoi forzare un'apertura, un blocco o una risposta.

Grafo, scene e regia si aprono solo in vista Master.

Per vedere subito un esempio completo, con due scene e cinque finali:

```
python crea_demo.py
```

Aggiunge l'indagine "DEMO — Il brindisi di mezzanotte" senza toccare le altre. Con
`--rifai` elimina la demo che c'è già e la ricrea.

### Trasmettere su Discord

Dalla regia premi **Apri la live**: si apre una finestra che mostra solo ciò che
il gruppo ha scoperto. Su Discord condividi **quella finestra**, mai la regia né
lo schermo intero.

- In regia scegli cosa va in onda: *Scena*, *Tabellone* o *Sipario* (il titolo,
  per l'attesa e le pause).
- Dalla live puoi cliccare gli oggetti, piazzare le prove e confermare. Gli esami si
  concedono solo dalla regia, perché lì si legge cosa c'è da scoprire.
  Tasti: `1` scena, `2` tabellone, `0` sipario, `Esc` chiude ciò che è aperto.
- La lavagna si legge da sinistra a destra: quesito, prove usate, deduzione, nuovi
  quesiti. Un quesito irrisolto finisce con un riquadro di "?": il **+** apre
  l'archivio e lì un clic mette o toglie una prova.
- Un clic su una nota o su una foto ne apre il testo completo. Trascina lo sfondo e
  usa la rotella per muoverti; *Tutto* mostra la lavagna intera.
- **Tieni la live almeno in parte visibile.** Se è tutta coperta o ridotta a icona
  il browser può sospenderla e lo stream si blocca.
- Il titolo dell'indagine si vede sul sipario: niente spoiler lì.

## Ritrovamenti

Un registro di oggetti: anteprima, nome e descrizione breve. Aprendone uno si legge il suo
fascicolo. In vista Master *Nuovo ritrovamento* e *Modifica* aprono l'editor, con l'anteprima
di ciò che vedono i giocatori e di ciò che vedi tu.

- **Censurare**: seleziona il testo, in qualunque campo, e premi *Censura* o `Ctrl+M`. Di nuovo
  per scoprirlo. Nel testo la censura si scrive `||così||`; se dimentichi di chiuderla resta
  coperto tutto fino alla fine.
- **Svelare**: nel fascicolo, in vista Master, un clic sulla barra la toglie per sempre.
- In vista giocatori il testo coperto non arriva al browser: non si recupera dal codice della
  pagina. La vista però vale per tutta l'app: finché è attiva quella Master, chiunque guardi lo
  schermo legge tutto. Per scrivere o svelare, non condividere questa finestra.
- **Visibile ai giocatori**: un oggetto nuovo nasce nascosto. Finché lo è non compare in
  elenco, in cronaca né nel conto del sommario.

## Usare lo script da terminale

Se preferisci non aprire il browser per aggiornare il database dopo una sessione:

```
python3 aggiorna_sessione.py
```

## Note

- **Backup**: il primo avvio di ogni giorno lascia una copia in `dati/copie/`; restano
  le ultime dieci. Per tornare indietro, ad app chiusa, copiane una al posto di
  `dati/campagna.db`. Ogni tanto conservane una anche fuori da questo computer.
- **Cronaca**: ogni evento sta in un episodio (facoltativo) e in una sessione. Si
  legge come un rapporto post-operazione: a sinistra si sceglie l'episodio, o *Tutte
  le sessioni*; dentro una sessione gli eventi vanno dal primo all'ultimo. A destra ci sono i
  *Ritrovamenti*: gli oggetti trovati, ciascuno legato al suo evento; il nome apre il fascicolo. Il conto delle sessioni può continuare o
  ripartire da 1 a ogni episodio. *Sposta sessione* cambia episodio o numero a tutti
  gli eventi di una sessione; eliminare un episodio non elimina i suoi eventi.
- **Vista giocatori**: la dashboard ha un toggle che nasconde NPC, location
  e quest non ancora sbloccate — utile se i giocatori possono vedere lo schermo.
  Imposta la password master con `python3 imposta_password.py`. Il caricamento dopo
  la password è solo scenico: un clic o un tasto qualsiasi lo saltano.
- **Colori**: la voce *Colori* in alto a destra offre tre temi pronti (Terminale,
  Abisso, Originium) e la scelta di ogni singolo colore, compreso il *Segnale*: la
  barretta che indica cosa è in corso. Un tema sostituisce i colori scelti a mano.
  Tutto si salva nel database e vale anche per la live.
- **Ingresso PRTS**: la prima volta che si apre il sommario dopo un avvio compare la
  schermata PRTS, e *ENTRA* fa partire un accesso di scena. Non protegge nulla: la
  vera password è quella della vista Master. Il nome si cambia in `app.py`, alla riga
  `OPERATORE`.
- **Movimento del sommario**: *Ferma il menu*, in alto, blocca le tessere che seguono
  il mouse. La scelta resta salvata nel browser.
- **Rete dei personaggi**: nella scheda di un personaggio compare chi ha in comune
  con lui fazione o luogo, fino a nove nomi. Si aggiorna da sola; fermati
  su un nome per leggere il motivo, cliccalo per aprirne la scheda. In vista
  giocatori mostra solo i personaggi già visibili.
- **Senza rete**: caratteri e immagini sono dentro il progetto. Servono internet
  solo i video di YouTube della pagina Audio.
- **Copioni ed episodi**: ce n'è uno per sessione, raggruppati per episodio. *Nuovo
  copione* crea il file e lo apre; *Sposta* cambia episodio o numero rinominando i
  file e, se c'è, il numero nel titolo. Se un episodio cambia numero i suoi copioni lo
  seguono. I file si chiamano `episodio_02_sessione_01.md`, oppure `sessione_01.md`
  se non hanno episodio; `…_scena_00.md`, `…_scena_01.md` se una sessione è in più file.
- **Aggiornare**: su Windows, con l'app chiusa, doppio clic su `aggiorna.bat`. Altrove
  `git pull --ff-only`. Serve una cartella scaricata con `git clone`.
- **Copioni**: i file `.md` in `copioni/` seguono una formattazione specifica;
  apri `copioni/sessione_00_showcase.md` per vedere il formato.

## Test

```
pip install pytest
pytest
```

I test usano un database temporaneo. Per avviare l'app su un file diverso da
`dati/campagna.db`, imposta la variabile d'ambiente `CAMPAGNA_DB` con il suo percorso.
