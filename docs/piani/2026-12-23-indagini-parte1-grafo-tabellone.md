# Indagini, parte 1: grafo e tabellone — piano


**Obiettivo:** creare un'indagine a bivi e giocarla dalla regia, raccogliendo prove, piazzandole sui quesiti, segnando azioni e annullando le mosse.

**Architettura:** un motore di regole puro ricava lo stato rileggendo le mosse sul grafo. Sopra ci sono l'accesso a SQLite e un blueprint Flask con pagine Jinja e chiamate JSON. Il disegno del grafo è un componente JavaScript condiviso da editor e regia (e dalla live nella parte 2).

**Tecnologie:** Python, Flask, SQLite, Jinja, CSS e JavaScript senza librerie. Test con pytest; prova finale con Playwright.

**Spec:** `docs/progetto/2026-12-23-indagini-live-design.md`

## Vincoli generali

- Branch `versione-cri`; niente merge né PR verso `main`.
- Nessuna dipendenza nuova per l'app.
- `campagna.db` del repository non va modificato né committato. Test e prove usano `CAMPAGNA_DB`.
- L'app resta in ascolto solo su `127.0.0.1`.
- Testi dell'interfaccia in italiano, colori solo dalle variabili della palette.
- I testi dell'utente entrano nella pagina solo con `textContent` o con l'escape di Jinja.
- Quesiti da 1 a 6 spazi. Immagini PNG, JPEG, WebP, GIF fino a 15 MB, riconosciute dal contenuto.

## Punti da sorvegliare

1. Nodo eliminato a partita in corso: la partita si apre ancora, senza le mosse su quel nodo (compito 2 e 5).
2. Doppio clic su una mossa o su Annulla: conta una volta sola (compito 5).
3. Spazi ridotti con prove già piazzate: quelle in eccesso spariscono, nessun errore (compito 1).
4. Id inesistenti o di un'altra indagine: risposta 404 o 400, mai un errore 500 né collegamenti incrociati (compito 3).
5. Testi con `<script>`, virgolette, accenti: mostrati tali e quali (compito 7).

## File

| File | Compito |
|---|---|
| `indagini_motore.py` | Regole pure |
| `indagini_db.py` | Lettura e scrittura, validazione dei dati |
| `indagini_web.py` | Blueprint `indagini`, prefisso `/indagini` |
| `schema.sql`, `db.py`, `app.py`, `templates/base.html` | Tabelle nuove, `CAMPAGNA_DB`, registrazione, menu |
| `templates/indagini/{lista,editor,regia}.html` | Pagine |
| `static/indagini/{comune,grafo,editor,regia}.js`, `indagini.css` | Interfaccia |
| `tests/` | `conftest.py`, `test_motore.py`, `test_indagini_db.py`, `test_indagini_web.py` |

---

### Compito 1: motore delle regole

**File:** `indagini_motore.py`, `tests/test_motore.py`

**Produce:**

```python
# grafo = {"nodi": {id: {"id","tipo","titolo","spazi","segreta",...}},
#          "combinazioni": {id: {"id","quesito_id","testo","prove":[id]}},
#          "collegamenti": [{"id","da_nodo","da_combinazione","a_nodo","tipo"}]}
# mossa = {"id","tipo","nodo_id","combinazione_id"}
#   tipo: completa | risolvi | forza_apri | forza_blocca | forza_sblocca
@dataclass
class Stato:
    stati: dict[int, str]        # nascosto | aperto | completato | bloccato
    risolti: dict[int, int]      # quesito -> combinazione
    visti: set[int]              # quesiti che il gruppo ha visto aperti
    fili: set[int]               # collegamenti percorsi

def calcola_stato(grafo, mosse) -> Stato
def trova_combinazione(grafo, quesito_id, prove) -> int | None
def pulisci_piazzamenti(grafo, stato, piazzamenti) -> dict[int, list[int | None]]
def vicoli_ciechi(grafo, stato) -> list[int]
def avvisi(grafo) -> list[dict]  # {"nodo_id","codice","testo"}
```

Codici degli avvisi: `irraggiungibile`, `senza_combinazioni`, `combinazione_incompleta`, `combinazione_doppia`.

Dopo ogni mossa si applicano **tutti** gli effetti della sua origine, poi si completano gli esiti rimasti aperti, a ripetizione finché nulla cambia; solo allora si aggiorna `visti`. Un nodo aperto e bloccato nella stessa catena quindi non risulta mai visto. Lo stato iniziale conta come prima lettura.

- [ ] Scrivere i test, uno per regola:
  - nodo senza ingressi "apre" → `aperto`; con ingressi → `nascosto`; esito senza ingressi → `nascosto`
  - completare una prova apre la destinazione; con due ingressi ne basta uno
  - il blocco vince se arriva prima, dopo o insieme all'apertura
  - un nodo completato non si blocca
  - due combinazioni dello stesso quesito aprono nodi diversi, e si percorrono solo i fili di quella scelta
  - esito → esito → quesito si completa in catena; un ciclo di esiti termina
  - `forza_apri`, `forza_blocca`, `forza_sblocca`: vince l'ultima, anche su effetti successivi
  - `completa` su un nodo bloccato vale (mossa già registrata)
  - mosse meno l'ultima = stato precedente
  - mossa con nodo inesistente ignorata
  - `trova_combinazione`: ordine indifferente; numero sbagliato, prova doppia o combinazione incompleta → `None`
  - `pulisci_piazzamenti`: taglia gli spazi in eccesso, toglie prove non raccolte e doppioni, scarta quesiti non aperti, riempie con `None`
  - `vicoli_ciechi`: solo se ogni combinazione completa ha una prova bloccata; una prova raccolta non conta
  - `avvisi`: un caso per codice; un'indagine corretta non ne ha
- [ ] Eseguirli e vederli fallire: `pytest tests/test_motore.py`
- [ ] Implementare
- [ ] Vederli passare, commit

### Compito 2: dati

**File:** `schema.sql`, `db.py` (`DB_PATH = os.environ.get("CAMPAGNA_DB") or ...`), `indagini_db.py`, `tests/conftest.py`, `tests/test_indagini_db.py`

Tabelle: `indagini`, `nodi`, `combinazioni`, `combinazioni_prove`, `collegamenti`, `partite`, `mosse`, `immagini`. Eliminazioni a cascata da indagine, nodo, combinazione e partita. `partite` ha già `piazzamenti` e `live` (JSON), così la parte 2 non deve modificare la tabella. Le dimensioni delle immagini non si salvano: le legge il browser.

**Produce:** (errori: `NonTrovato`, `DatiNonValidi`, entrambi con messaggio in italiano)

```python
def crea_indagine(titolo, descrizione="") -> int
def aggiorna_indagine(id, titolo, descrizione); def elimina_indagine(id)
def elenca_indagini() -> list[dict]          # con partite e numero di nodi
def get_indagine(id) -> dict
def get_grafo(indagine_id) -> dict           # formato del motore
def crea_nodo(indagine_id, tipo, titolo="", x=0, y=0) -> int
def aggiorna_nodo(id, **campi)               # titolo, testo, spazi, esito_tipo, segreta, x, y
def conta_mosse_nodo(id) -> int; def elimina_nodo(id)
def crea_combinazione(quesito_id) -> int
def aggiorna_combinazione(id, testo=None, prove=None); def elimina_combinazione(id)
def collega(indagine_id, a_nodo, tipo, da_nodo=None, da_combinazione=None) -> int
def aggiorna_collegamento(id, tipo); def elimina_collegamento(id)
def imposta_immagine_nodo(nodo_id, dati: bytes | None) -> int | None
def get_immagine(id) -> dict | None          # {"mime","dati"}
def crea_partita(indagine_id, nome) -> int   # diventa l'attiva
def attiva_partita(id); def rinomina_partita(id, nome); def elimina_partita(id)
def get_partita(id) -> dict                  # piazzamenti già in dict[int, list]
def get_mosse(partita_id) -> list[dict]
def aggiungi_mossa(partita_id, tipo, nodo_id=None, combinazione_id=None) -> int
def elimina_mossa(id); def azzera_partita(id)
def salva_piazzamenti(partita_id, piazzamenti)
```

- [ ] Scrivere i test:
  - applicare lo schema a una copia di `campagna.db` lascia identiche le righe di tutte le tabelle esistenti; rilanciarlo non dà errori
  - `get_grafo` restituisce ciò che si è creato, ed è accettato da `calcola_stato`
  - una sola partita attiva in tutta l'app
  - eliminare un nodo toglie collegamenti, mosse e presenza nelle combinazioni
  - collegamenti rifiutati: verso sé stesso, da una combinazione al proprio quesito, da un quesito senza combinazione, tra indagini diverse; ricollegare la stessa coppia aggiorna il tipo
  - combinazioni rifiutate: nodi che non sono prove, prove di altre indagini, doppione completo nello stesso quesito
  - `spazi` fuori da 1–6 rifiutato
  - immagini: formato riconosciuto dal contenuto, SVG e testo rifiutati, oltre 15 MB rifiutate, stessa immagine salvata una volta, immagini non più usate eliminate
- [ ] Vederli fallire, implementare, vederli passare, commit

### Compito 3: pagine e chiamate dell'editor

**File:** `indagini_web.py`, `app.py`, `templates/base.html`, `templates/indagini/lista.html`, `tests/test_indagini_web.py`

`app.py` applica lo schema all'avvio, registra il blueprint ed espone `app.config["MODALITA_GIOCATRICE"] = lambda: modalita_giocatrice_attiva` (non si può importare `app` dal blueprint: l'app parte come `__main__`). `base.html` riceve i blocchi `head` e `main_class`, e la voce **Indagini**.

| Metodo e percorso (sotto `/indagini`) | Corpo → risposta |
|---|---|
| `GET /` · `POST /nuova` · `POST /<id>/dati` · `POST /<id>/elimina` | pagine e moduli |
| `GET /<id>/editor` · `GET /<id>/grafo` | pagina · `{nodi, combinazioni, collegamenti, avvisi}` in liste |
| `POST /<id>/nodi` · `PATCH`/`DELETE /nodi/<id>` | `DELETE` senza `?conferma=1` risponde 409 `{mosse}` se il nodo ha mosse |
| `PUT`/`DELETE /nodi/<id>/immagine` | corpo: il file |
| `POST /nodi/<id>/combinazioni` · `PATCH`/`DELETE /combinazioni/<id>` | |
| `POST /<id>/collegamenti` · `PATCH`/`DELETE /collegamenti/<id>` | |
| `GET /immagini/<id>` | file, `nosniff`, cache lunga |

Ogni chiamata che modifica il grafo risponde con il grafo aggiornato, più `id` se crea qualcosa. Errori: `{"errore": testo}` con 400, 403, 404 o 409.

- [ ] Scrivere i test: vista giocatrice → le pagine rimandano a `/sblocca-modalita?next=...`, le chiamate danno 403; creazione e lettura complete; 404 per id inesistenti; 400 per JSON assente, malformato o con tipi sbagliati; 409 sull'eliminazione; immagine caricata e riletta identica
- [ ] Vederli fallire, implementare, vederli passare, commit

### Compito 4: editor del grafo

**File:** `templates/indagini/editor.html`, `static/indagini/{comune,grafo,editor}.js`, `indagini.css`

**Produce** (usato anche dal compito 6):

```js
// comune.js
Indagini.api(metodo, percorso, corpo) -> Promise<json>   // lancia Error con il testo del server
Indagini.crea(tag, attributi, ...figli) -> Element       // solo testo, mai HTML
// grafo.js
new VistaGrafo(contenitore, { modificabile, suNodo(id), suFilo(id), suSfondo(), suSposta(id,x,y), suCollega(origine, aNodo, evento) })
  .disegna({ nodi, combinazioni, collegamenti }, { stati, risolti, fili, vicoli, avvisi, selezionato })
  .inquadra()
```

- [ ] Tela: spostamento, zoom con la rotella, "Inquadra tutto"; carte trascinabili; fili dalla maniglia, con scelta *Apre/Blocca* al rilascio; *apre* continuo, *blocca* tratteggiato
- [ ] Pannello: campi per tipo, immagine da incolla/trascina/scegli, combinazioni con prove e deduzione, elenco dei collegamenti con aggiunta da menu (alternativa al trascinamento), avvisi, elimina
- [ ] Salvataggio automatico in coda, con "Salvataggio…", "Salvato" ed errore con "Riprova"; le modifiche in sospeso partono prima di cambiare nodo o pagina
- [ ] Prova nel browser: creare due bivi solo con il mouse, ricaricare, ritrovare tutto; commit

### Compito 5: partite e regia, lato server

**File:** `indagini_web.py`, `tests/test_indagini_web.py`

| Percorso | Corpo |
|---|---|
| `POST /<id>/partite` (modulo `nome`) · `POST /partite/<id>/gioca` · `/elimina` · `/rinomina` | rimandano a regia o elenco |
| `GET /partite/<id>/regia` · `GET /partite/<id>/stato` | |
| `POST /partite/<id>/mossa` | `{tipo, nodo_id, combinazione_id, forza}` |
| `POST /partite/<id>/piazza` | `{quesito_id, spazio, prova_id \| null}` |
| `POST /partite/<id>/conferma` | `{quesito_id}` |
| `POST /partite/<id>/annulla` | `{mossa_id}`: l'ultima vista da chi clicca; se non coincide, 409 |
| `POST /partite/<id>/azzera` | |

Stato: `{partita, nodi, combinazioni, collegamenti, stati, risolti, fili, vicoli, piazzamenti, ultima_mossa: {id, testo} | null}`. `conferma` aggiunge `esito: "regge" | "non_regge"` e la `deduzione`. Lettura, controllo e scrittura di una mossa avvengono sotto un unico lock.

- [ ] Scrivere i test: raccolta → apertura; prova non aperta rifiutata senza `forza`, accettata con `forza`; quesito forzato con la combinazione scelta; piazzare una prova già presente la sposta; conferma con spazi vuoti → 400; "non regge" non crea mosse e conserva i piazzamenti; doppia raccolta → una mossa e 409; doppio annulla → una mossa tolta; azzera lascia il grafo; nodo eliminato a partita in corso → stato leggibile
- [ ] Vederli fallire, implementare, vederli passare, commit

### Compito 6: regia

**File:** `templates/indagini/regia.html`, `static/indagini/regia.js`, `indagini.css`

- [ ] Barra: partita, Annulla (con il nome dell'ultima mossa), Azzera con conferma
- [ ] Grafo con lo stato di ogni nodo, indicato da testo e non solo da colore; pannello del nodo con dettagli, azione principale e forzature
- [ ] Fascia bassa: archivio prove, scelta del quesito aperto, spazi (trascinamento, oppure clic su prova e spazio), Conferma, "Non regge", deduzione
- [ ] Avviso di vicolo cieco sul nodo e nel pannello; commit

### Compito 7: prova completa e documentazione

**File:** `README.md`

- [ ] Playwright su database temporaneo: indagine con un bivio costruita dall'interfaccia, partita con combinazione sbagliata, giusta, strada bloccata, annulla, azzera; un titolo con `<script>` e accenti mostrato tale e quale; nessun errore in console; controllo degli screenshot, anche con la palette attuale di `campagna.db`
- [ ] README: sezione Indagini, `CAMPAGNA_DB`, come lanciare i test
- [ ] `pytest`, `git status` senza modifiche a `campagna.db`, commit e push
