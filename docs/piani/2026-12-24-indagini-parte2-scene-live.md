# Indagini, parte 2: scene e live — piano


**Obiettivo:** preparare scene con immagini cliccabili e trasmettere su Discord una finestra che mostra solo ciò che il gruppo ha scoperto.

**Architettura:** `indagini_live.py` è una funzione pura che, da grafo, stato e scene, produce ciò che la live può mostrare: è l'unico punto da cui passano i dati verso la finestra condivisa. La logica di gioco esce da `indagini_web.py` ed entra in `indagini_partita.py`, così regia e live usano le stesse mosse. Il disegno della scena è un componente condiviso da editor, regia e live.

**Tecnologie:** come nella parte 1. **Spec:** `docs/progetto/2026-12-23-indagini-live-design.md`

## Vincoli generali

Quelli della parte 1, più:

- La live non riceve mai titoli, testi, immagini, posizioni o collegamenti di ciò che non è ancora scoperto, né quali oggetti siano cliccabili.
- In live nessuna reazione al passaggio del mouse; cursore sempre uguale.
- La live funziona anche in vista giocatrice; tutto il resto resta riservato alla Master.

## Decisioni prese scrivendo il piano

- **Azioni in live:** compare solo il titolo. Il testo "Cosa succede" resta alla regia, perché è facile scriverci appunti da Master.
- **Oggetti sovrapposti:** la live manda al server tutti gli oggetti sotto il cursore, dal più alto; il server sceglie il primo che fa qualcosa. Una nebbia decorativa non copre il cassetto, e la pagina non sa quali oggetti contano. Le parti trasparenti di un'immagine non si cliccano.
- **Prove sul tabellone:** stanno nell'archivio; tra le carte compaiono solo se da loro parte un filo percorso.
- **Schede in evidenza:** una mossa può produrne più d'una (deduzione, esito, strada chiusa): si vedono in fila. Con il sipario chiuso non se ne accumulano.
- **Prima immagine incollata in una scena senza sfondo:** si chiede se è lo sfondo o un oggetto.
- **Prova fuori da ogni scena:** l'avviso compare solo se l'indagine ha almeno una scena.

## Punti da sorvegliare

1. Scena mostrata in live e poi eliminata: la live passa a un'altra scena o al sipario.
2. Scheda aperta in live e mossa annullata: la scheda sparisce.
3. Clic doppio su un oggetto: una mossa sola, nessun messaggio in live.
4. Immagini molto grandi, con trasparenza o proporzioni estreme: entrano nella tela e si selezionano sulla parte visibile.
5. Server riavviato durante lo stream: la live tiene l'ultima immagine e si riprende da sola.

## Compiti

### 1. Dati e regole
`schema.sql`, `indagini_scene_db.py`, `indagini_db.py` (immagini orfane), `indagini_motore.py` (`novita`, avviso `fuori_scena`), `indagini_live.py`

```python
# indagini_scene_db.py
def get_scene(indagine_id) -> list[dict]     # in ordine, ognuna con "oggetti" dal più basso al più alto
def crea_scena(indagine_id, nome) -> int; def aggiorna_scena(id, **campi)   # nome, adattamento
def elimina_scena(id); def riordina_scene(indagine_id, ids)
def imposta_sfondo(scena_id, dati | None)
def crea_oggetto(scena_id, dati, x, y, larghezza, altezza) -> int
def aggiorna_oggetto(id, **campi); def elimina_oggetto(id); def duplica_oggetto(id) -> int
def riordina_oggetti(scena_id, ids); def oggetto_come_sfondo(id); def prova_da_oggetto(id) -> int
# indagini_motore.py
def novita(grafo, prima, dopo) -> list[dict]  # {"tipo": prova|deduzione|esito|chiusa, "nodo_id"}
# indagini_live.py
def oggetto_presente(oggetto, stato) -> bool
def vista_live(titolo, grafo, stato, piazzamenti, scene, live) -> dict
```

Posizione (centro) e dimensioni sono frazioni della tela. Test: dati validi e rifiutati, collegamento solo a prove e azioni della stessa indagine, nodo eliminato → oggetto decorativo, immagini orfane, `novita` per ogni tipo, `vista_live` senza alcuna traccia dei testi segreti in ogni inquadratura.

### 2. Partita condivisa e chiamate
`indagini_partita.py`, `indagini_web.py`, `indagini_web_scene.py`, `indagini_web_live.py`

- Scene: `GET /<id>/scene` · `POST /<id>/scene` · `/ordine-scene` · `PATCH`/`DELETE /scene/<id>` · `PUT`/`DELETE /scene/<id>/sfondo` · `POST /scene/<id>/oggetti?x=&y=&larghezza=&altezza=` · `/scene/<id>/livelli` · `PATCH`/`DELETE /oggetti/<id>` · `POST /oggetti/<id>/{duplica,sfondo,prova}`
- Regia: `POST /partite/<id>/{clic,live}`; lo stato aggiunge `scene`, `live`, `attiva`
- Live: `GET /live` · `GET /live/stato` · `POST /live/{clic,piazza,conferma,vista,chiudi}`; rispondono sempre con la vista live, il motivo di un clic a vuoto va solo alla regia

Test: accesso nelle due viste, clic con ogni esito, schede, annullo, partita non attiva, scena eliminata, segreti assenti da pagina e dati.

### 3. Editor delle scene
`static/indagini/{salvataggio,scena,scene-editor}.js`, `templates/indagini/scene.html`. La coda di salvataggio esce da `editor.js` e diventa condivisa.

### 4. Live e regia
`static/indagini/live.{js,css}`, `templates/indagini/live.html`, `regia.js`

### 5. Prova completa
Due finestre nel browser: incolla immagini, clic su un oggetto, combinazione sbagliata e giusta, strada chiusa, annulla, gioco dalla sola live, riavvio del server. README con i consigli per Discord.
