# Indagini a bivi con live — design

Branch: `versione-cri` (versione a sé: niente merge né PR verso `main`).

Le voci segnate **[scelta mia]** non sono state chieste esplicitamente: sono proposte da confermare o correggere.

## 1. A cosa serve

La Master conduce campagne DnD per più persone, collegate via Discord. Vuole indagini in cui sia il gruppo a ragionare: trova prove esplorando un'immagine, le combina per rispondere a un quesito e apre così la strada successiva, che cambia secondo le scelte fatte. I riferimenti sono il tabellone delle prove di *Silver Palace* e il diagramma a bivi di *Detroit: Become Human*.

Solo la Master usa l'app, sul proprio computer. Chi gioca guarda una finestra trasmessa su Discord e dice a voce cosa vuole fare.

### Obiettivi

- Costruire un'indagine come grafo di prove, quesiti, azioni ed esiti, dove ogni nodo può aprirne o bloccarne altri.
- Costruire scene con uno sfondo fisso e immagini incollate sopra, cliccabili in gioco.
- Trasmettere una vista pulita, che non riveli mai ciò che il gruppo non ha ancora scoperto.
- Correggere al volo in diretta: annullare, forzare, azzerare.

### Fuori da questo lavoro

- Accesso di chi gioca dal proprio dispositivo, account, pubblicazione online.
- Integrazione con Discord: basta condividere la finestra.
- Importazione dei dati o del codice delle indagini del `main`.
- Collegamenti con NPC, luoghi e incarichi del Registro; audio; animazioni degli oggetti in scena.

### Cosa lo farebbe fallire

- Un segreto che appare in stream: un titolo, una strada non aperta, o un cursore che "si accende" sugli oggetti importanti.
- Un clic sbagliato in diretta che non si può riparare.
- Dover toccare file o codice per preparare una sessione.

## 2. Approcci valutati

| Approccio | Pro | Contro |
|---|---|---|
| **A. Due finestre: regia e live** (scelto) | I segreti restano in una pagina mai condivisa; la live contiene solo ciò che è già scoperto | Due finestre da tenere aperte |
| B. Una finestra sola | Più immediato, un solo punto in cui cliccare | Per vedere il grafo bisogna interrompere la condivisione, o rischiare |
| C. Riusare le indagini del `main` | Molto codice già scritto | È pensato per il contrario (è il Master a rivelare i nodi), richiede Supabase, non ha bivi né blocchi |

Scelta dell'utente: **A**. Con un solo schermo si può giocare anche direttamente dalla live, che resta comunque priva di segreti.

## 3. Le regole del gioco

### Nodi

| Tipo | Cos'è | Si completa quando |
|---|---|---|
| **Prova** | Un oggetto o un'informazione: nome, immagine, testo | Viene raccolta (clic sull'oggetto in scena, o dalla regia) |
| **Quesito** | Una domanda con un numero fisso di spazi, da 1 a 6 | Viene confermata una combinazione valida |
| **Azione** | Una scelta o un fatto: "hanno lasciato scappare il testimone" | La Master la segna come avvenuta, dalla regia o con un oggetto in scena |
| **Esito** | Un'**ipotesi** (tappa intermedia) o una **soluzione** (finale) | Appena viene aperto |

### Collegamenti

- Ogni collegamento **apre** o **blocca** un nodo. Parte da una prova, un'azione, un esito o da **una singola combinazione** di un quesito, e si attiva quando la sua origine si completa.
- Un nodo a cui non arriva nessun collegamento "apre" è disponibile dall'inizio, con un'eccezione: un esito senza ingressi non si raggiunge mai, e l'editor lo segnala.
- Se arrivano più collegamenti "apre", ne basta uno. **[scelta mia]** Per richiedere più cose insieme si usa un quesito.
- **Il blocco vince sempre** sull'apertura, in qualunque ordine arrivino.
- Un nodo già completato non si blocca più: una prova raccolta resta in archivio. **[scelta mia]**

### Quesiti

- Ogni quesito ha una o più combinazioni. Ciascuna contiene tante prove distinte quanti sono gli spazi, in qualsiasi ordine, più un **testo di deduzione** mostrato quando riesce. Due combinazioni uguali nello stesso quesito non sono ammesse.
- Le prove non si consumano: la stessa vale per più quesiti.
- La verifica parte con **Conferma**, non al riempimento dell'ultimo spazio, così il gruppo può discutere. **[scelta mia]**
- Combinazione sbagliata: la live mostra **"Non regge"**, senza indicare la prova che stona. Le prove restano al loro posto e non c'è penalità.
- La prima combinazione valida decide la strada; le altre dello stesso quesito non sono più tentabili, salvo annullamento.

### Partite

- Un'indagine si prepara una volta e si gioca in più **partite**, una per gruppo. Una sola partita alla volta è attiva in tutta l'app, ed è quella che va in live.
- Ogni mossa (prova raccolta, azione, quesito risolto, forzatura) finisce in un registro ordinato. **Annulla** toglie l'ultima mossa e tutte le sue conseguenze, e si può ripetere fino all'inizio. Piazzare o togliere una prova da uno spazio non è una mossa.
- **Azzera** cancella le mosse della partita, dopo conferma, e lascia intatta l'indagine.
- La Master può **forzare** ogni nodo: aprirlo, completarlo, bloccarlo o sbloccarlo. Per completare un quesito sceglie quale combinazione vale. Tra effetti e forzature sullo stesso nodo vince l'ultima forzatura.
- Se si modifica il grafo a partita in corso, lo stato si ricalcola rileggendo le mosse sul grafo nuovo. Una mossa già fatta resta valida; quelle su nodi eliminati spariscono, e l'eliminazione avvisa se succede.

## 4. Le pagine

Nuova voce di menu: **Indagini**. Elenco, editor e regia sono riservati alla vista Master; in vista giocatrice rimandano allo sblocco con password, come già avviene altrove. La live funziona in entrambe le viste.

### 4.1 Editor del grafo

- Tela con zoom e spostamento. I nodi si creano da pulsante, si trascinano, e si collegano tirando un filo dall'uno all'altro e scegliendo *apre* o *blocca*. I due tipi si distinguono per colore **e** per tratto (continuo o tratteggiato).
- Un pannello laterale modifica il nodo scelto. Per i quesiti elenca le combinazioni; ognuna ha il proprio punto di partenza per i fili.
- Le azioni hanno l'opzione **segreta**: non compaiono mai in live, ma i loro effetti sì. **[scelta mia]**
- Gli avvisi non impediscono di salvare: esito irraggiungibile, quesito senza combinazioni, combinazione incompleta, prova non ottenibile da nessuna scena.
- Salvataggio automatico, con indicatore "Salvato" o errore visibile.

### 4.2 Editor delle scene

- Tela 16:9. Un'indagine ha quante scene servono, riordinabili.
- Le immagini, sfondo compreso, si aggiungono **incollando con Ctrl+V**, trascinando un file o scegliendolo. Formati PNG, JPEG, WebP e GIF, fino a 15 MB.
- Lo sfondo può *riempire* o *adattarsi* alla tela.
- Per ogni immagine: posizione, dimensione (proporzioni mantenute, Maiusc per deformare), rotazione libera, specchiatura orizzontale e verticale, opacità, avanti/indietro, duplica, blocca, elimina. Frecce della tastiera per i piccoli spostamenti.
- Ogni immagine può essere collegata a una prova o a un'azione, oppure restare decorativa. **"Crea prova da questa immagine"** crea la prova e il collegamento in un clic.
- Due opzioni per le immagini collegate **[scelta mia]**:
  - *Compare*: sempre (predefinito), oppure solo quando il suo nodo è disponibile (la chiave che appare aprendo il cassetto);
  - *Dopo il clic*: resta (predefinito), oppure sparisce.

### 4.3 Regia

```
┌ Partita: Gruppo del giovedì ▾   LIVE: [Scena][Tabellone][Sipario]   [Annulla] ┐
│ Scena: Studio ▾                 │ Grafo completo, con lo stato di ogni nodo   │
│  scena cliccabile, con il nome  │  completato · aperto · nascosto · bloccato  │
│  del nodo su ogni oggetto       │  clic su un nodo → dettagli e forzature     │
├─────────────────────────────────┴─────────────────────────────────────────────┤
│ Archivio prove  →  spazi del quesito scelto                       [Conferma]  │
└───────────────────────────────────────────────────────────────────────────────┘
```

- Le prove si trascinano negli spazi, oppure si clicca la prova e poi lo spazio.
- Se in onda c'è una scena, sceglierne un'altra in regia la cambia subito anche in live. Con tabellone o sipario in onda la scelta resta in regia, finché non si preme *Scena*. I piazzamenti si vedono subito se il tabellone è in onda.
- **Avviso di vicolo cieco**: segnala un quesito aperto quando ogni sua combinazione contiene almeno una prova non raccolta e ormai bloccata. **[scelta mia]**
- Un pulsante apre la live in una finestra nuova.

### 4.4 Live

Pagina senza menu, pulsanti di gestione o messaggi dell'app, con proporzioni 16:9 a qualunque dimensione. Segue sempre la partita attiva. Ha tre inquadrature:

- **Scena**: sfondo e immagini.
- **Tabellone** (rivisto il 24/12 sugli esempi dell'utente): una lavagna che si legge da sinistra a destra, *quesito → prove usate → deduzione → nuovi quesiti*.
  - Le prove stanno solo tra un quesito e ciò che ne nasce, o prima del quesito che hanno aperto. Se la combinazione non ha una deduzione, il filo va diretto al nodo successivo.
  - Una deduzione può aprire più quesiti. Quello che non porta da nessuna parte finisce con la propria deduzione.
  - Un quesito irrisolto termina con il riquadro "Ramo sconosciuto", con tanti "?" quanti sono gli spazi, e un **+**. Il + mette il quesito *a fuoco*: riquadro ingrandito, archivio a lato, descrizione della prova in basso quando la si piazza. Piazzare dalla regia lo mette a fuoco da solo.
  - Un clic su note e foto apre il testo completo in un fascicolo a destra.
  - Una strada chiusa resta sulla lavagna con il timbro e, se non è segreta, l'azione che l'ha causata. Le altre azioni compaiono solo se hanno aperto qualcosa di visibile.
  - L'inquadratura segue l'ultima novità quando la lavagna non ci sta tutta. Si sposta e si ingrandisce a mano.
- **Sipario**: schermata neutra con il titolo dell'indagine, per l'attesa e le pause. È quella iniziale.

Momenti in evidenza: "Nuova prova" con immagine e testo, la deduzione riuscita, "Non regge", la strada chiusa, l'esito raggiunto. La Master può richiamare in primo piano una prova già raccolta. Le schede restano finché lei non le chiude, da regia o live; "Non regge" svanisce da solo.

**Si può giocare anche da qui**: gli oggetti si cliccano, le prove si piazzano e si confermano. Tasti: `1` scena, `2` tabellone, `0` sipario, `Esc` chiude la scheda.

**Protezione dei segreti**

- La live riceve dal programma solo ciò che può mostrare. Titoli, numero e posizione dei nodi nascosti non arrivano alla pagina, neppure nel suo sorgente.
- Nessun oggetto reagisce al passaggio del mouse e il cursore non cambia. Un clic a vuoto non mostra nulla in live; il motivo compare solo in regia.
- Se viene bloccato un quesito che era già aperto, si vede **"Strada chiusa"**. Se era nascosto, o se si tratta di una prova o azione non ancora trovata, lo sa solo la regia.

### 4.5 Esami e tentativi (aggiunti il 24/12)

Obiettivo: niente prove trovate cliccando a caso. Il gruppo deve dire cosa fa.

**Esami**

- Cliccare un oggetto non dà mai una prova: lo apre in primo piano in live, con nome, descrizione a prima vista e la domanda "Cosa fate?". Vale per tutti gli oggetti, anche inutili: la live non distingue. Fanno eccezione quelli segnati come non esaminabili (nebbia, cornici).
- Ogni oggetto ha zero o più **esami**: cosa deve chiedere il gruppo, una nota per la Master (una prova di caratteristica, una CD), cosa trovano, e la prova o l'azione che ne deriva, se c'è. Un esame può anche non dare nulla: è un dettaglio, o una falsa pista.
- La regia mostra gli esami dell'oggetto aperto. La Master **concede** quello giusto, oppure risponde **niente di utile** se guardano nel posto sbagliato, oppure scrive una risposta sul momento. Il gruppo vede solo il risultato, mai l'elenco degli esami.
- Un esame la cui prova non è ancora disponibile, o è bloccata, non si può concedere.
- "Compare solo quando si può ottenere" e "sparisce dopo" si riferiscono alle prove e azioni degli esami dell'oggetto.

**Tentativi**

- Un quesito può avere un numero massimo di tentativi (predefinito: illimitati). In live si vedono le tacche rimaste.
- Ogni "Non regge" ne consuma uno ed è una mossa, quindi si annulla. Finiti i tentativi la strada si chiude e, se scelta, avviene un'**azione**, che come tutte può aprire o bloccare altro. Quell'azione resta nascosta fino ad allora.
- Riaprire a mano il quesito restituisce tutti i tentativi.

### 4.6 Cose che spariscono (aggiunto il 24/12)

- Un oggetto in scena o un quesito (un testimone) può avere una **scadenza**: sparisce dopo un certo numero di azioni.
- È un'**azione** ogni risposta a "Cosa fate?": esame concesso, "niente di utile", risposta sul momento. Aprire un oggetto e richiuderlo non conta, e nemmeno ciò che la Master segna dal grafo.
- Il conto parte quando il gruppo può vederlo: per un oggetto quando la sua scena va in onda (e l'oggetto è comparso), per un quesito quando si apre. L'azione in corso ha effetto prima che il tempo passi: se la lettera sta per bruciare e la prendono, è loro.
- Alla scadenza l'oggetto sparisce dalla scena e ciò che poteva ancora dare si blocca, salvo che lo dia anche un altro oggetto. Un quesito si chiude. Se scelta, avviene un'azione, come per i tentativi. Una prova già raccolta resta in archivio.
- **Solo la regia** vede i conti alla rovescia e l'avviso di ciò che è sparito. In live non c'è nessun segno prima; dopo, l'oggetto semplicemente non c'è più.
- Ogni azione è una mossa: annullarla restituisce il tempo.

## 5. Come è fatto

Si resta su ciò che c'è: Flask, SQLite, pagine Jinja, CSS e JavaScript semplici, nessuna libreria nuova. L'app resta in ascolto solo sul computer locale.

### Componenti

| Parte | Compito |
|---|---|
| `indagini_motore.py` | Regole pure, senza database né web: da grafo e mosse ricava lo stato; dice se una mossa è ammessa; produce la versione per la live |
| `indagini_db.py` | Lettura e scrittura delle nuove tabelle |
| `indagini_web.py` | Pagine e chiamate (blueprint Flask), registrato in `app.py` |
| `static/indagini/`, `templates/indagini/` | Editor del grafo, editor delle scene, regia, live. Tabellone e scena sono componenti condivisi tra regia e live |

**Lo stato non si salva mai: si ricalcola** dalle mosse. Così annullare è semplicemente togliere l'ultima, e non restano conseguenze orfane.

### Dati

- `indagini`: titolo, descrizione.
- `nodi`: indagine, tipo, titolo, testo, immagine, numero di spazi, tipo di esito, segreta, posizione nel grafo.
- `combinazioni`: quesito, testo di deduzione. `combinazioni_prove`: combinazione, prova.
- `collegamenti`: origine (un nodo **oppure** una combinazione), destinazione, tipo (*apre*/*blocca*).
- `scene`: indagine, nome, ordine, sfondo, adattamento.
- `oggetti_scena`: scena, immagine, posizione e dimensioni in frazioni della tela, rotazione, specchiature, opacità, livello, bloccato, nodo collegato, compare, dopo il clic.
- `partite`: indagine, nome, attiva, piazzamenti correnti, inquadratura in live (vista, scena, scheda in primo piano, ultimo avviso).
- `mosse`: partita, ordine, tipo, nodo o combinazione.
- `immagini`: contenuto, formato, dimensioni, impronta per non salvare doppioni.

Le immagini stanno **dentro `campagna.db`**, così il backup resta la copia di un solo file.

Le tabelle nuove si creano da sole all'avvio, senza toccare quelle esistenti. `campagna.db` del repository non va modificato né committato da questo lavoro: i test usano un database temporaneo.

### Aggiornamento della live

Regia e live chiedono lo stato circa due volte al secondo e ridisegnano solo se è cambiato. Tutto gira sullo stesso computer, quindi basta questo. Se l'app si ferma, la live tiene l'ultima immagine senza mostrare errori, e l'avviso compare in regia.

### Controlli ed errori

- Il server ricontrolla ogni mossa: disponibilità del nodo, prove raccolte, spazi pieni. Un doppio clic non registra due volte la stessa mossa.
- Le immagini si riconoscono dal contenuto, non dal nome del file. Quelle non valide o troppo grandi danno un messaggio chiaro.
- I testi inseriti sono sempre trattati come testo, mai come codice della pagina.

### Limite noto

I browser possono sospendere una finestra del tutto coperta o ridotta a icona, e la condivisione si blocca. La live va lasciata almeno in parte visibile, oppure si gioca direttamente da lì. Va scritto nella regia e nel README.

## 6. Verifica

- **Motore**: test per aperture, blocchi, precedenza del blocco, bivi, catene di esiti, cicli nel grafo, forzature, annullamento, modifiche a partita in corso, vicolo cieco.
- **Segreti**: test che costruiscono un'indagine con testi riconoscibili nei nodi nascosti e controllano che non compaiano mai nella pagina live né nei suoi dati.
- **Dati**: test che le tabelle nuove si aggiungano a una copia di un database esistente senza alterarlo.
- **Nel browser**: una sessione completa con due finestre (incolla immagini, clic su un oggetto, combinazione sbagliata, combinazione giusta, strada bloccata, annulla).

## 7. Ordine dei lavori

1. **Grafo e tabellone**: regole, dati, editor del grafo, partite, regia con grafo, archivio e quesiti. A fine parte si gioca già un'indagine, raccogliendo le prove dalla regia.
2. **Scene e live**: editor delle scene, immagini incollate, finestra live, oggetti cliccabili.

Ogni parte ha il proprio piano e si consegna funzionante e provata.

## 8. Lasciato a chi costruisce

Dettagli grafici entro lo stile del Registro (tabellone scuro, foto appuntate, fili, colori della palette personalizzata), animazioni, forma delle chiamate interne, disposizione fine dei pannelli.
