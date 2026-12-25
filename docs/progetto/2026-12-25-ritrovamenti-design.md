# Ritrovamenti — design

Branch: `versione-cri`. Approvato il 25/12/2026. **[scelta mia]** = proposta da correggere se non convince.

## A cosa serve

Dare alla giocatrice un registro degli oggetti trovati, bello da sfogliare e con segreti che si
intravedono. Prende il posto di *Verità accertate*.

## Cosa fa

- **Registro** (`/ritrovamenti`): voci dalla più recente, con anteprima a sinistra, numero (`RIT-007`),
  episodio, sessione, luogo, nome e descrizione breve. Senza foto: riquadro "Nessuna immagine".
- **Fascicolo** (`/ritrovamenti/7`): scheda da terminale, come il resto del tool, con numero, classe a testo libero, stato,
  foto con didascalia, dati del ritrovamento e testo lungo a sezioni.
  Stato **[scelta mia]**: "Riservato" se c'è almeno una censura, "In analisi" se il testo manca,
  altrimenti "Declassificato".
- **Editor**: campi, testo e anteprima dal vivo, sia come la vede la Master sia come la vede la giocatrice.
  Pulsanti: grassetto, corsivo, titolo, elenco, nota (`> `), Censura (Ctrl+M), sezioni pronte.
  La foto si carica o si incolla. Un errore di salvataggio non fa mai perdere il testo.
- **Censura**: `||testo||`, in ogni campo di testo, nome compreso. In vista Master si legge e un clic la toglie.
- **Visibilità**: interruttore per oggetto. I nuovi nascono nascosti; quelli già in Cronaca restano visibili.
  Vale anche per la colonna della Cronaca, dove il nome porta al fascicolo.
- Scrivere, modificare, svelare ed eliminare: solo in vista Master.
- La pagina *Verità* sparisce; la tabella `fatti_accertati` e i suoi dati restano.

## Regole di sicurezza

1. Il testo censurato non lascia il server in vista giocatrice: si sostituisce nei dati, prima dei template.
2. Una censura non chiusa copre tutto fino alla fine del testo.
3. Le barre hanno solo quattro lunghezze (4, 8, 16, 32), così non suggeriscono la parola.
4. Un oggetto nascosto risponde come uno che non esiste; la sua foto non si apre da nessun indirizzo.
   Eccezione: se la stessa immagine è usata anche in un'indagine, resta aperta come tutte quelle delle indagini.
5. Registro, fascicolo, editor, cronaca e foto non restano nella memoria del browser (`no-store`).
6. La chiave che firma lo sblocco Master si genera al primo avvio in `dati/`: scritta nel codice, si poteva falsificare.
7. Il pulsante Censura non annida mai due censure; tre o più `|` di fila non ne chiudono una.
8. Nei messaggi a comparsa non finisce mai il nome di un oggetto: viaggiano in un cookie leggibile.
9. Nel testo non si può scrivere HTML, né link o immagini.

Limite: la vista Master o giocatrice vale per tutta l'app, non per il singolo browser. Mentre è attiva la vista
Master, chi guarda quello schermo o si collega a quell'app legge tutto. E chi può aprire `dati/campagna.db`
legge ogni cosa.

## Approcci

- **A. Testo vero sotto le barre, filtrato dal server** (scelta): si svela con un clic.
- B. Barre solo grafiche: niente da rubare, ma per svelare si riscrive.
- Coprire con CSS o JavaScript: scartato, si toglie dal browser.
