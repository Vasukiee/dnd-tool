# Ritrovamenti — piano

**Spec:** `docs/progetto/2026-12-25-ritrovamenti-design.md`
**Vincoli:** nessuna dipendenza nuova, nessuna risorsa esterna, i test usano solo database temporanei.

## 1. Censura e testo — `fascicoli.py`, `tests/test_fascicoli.py`

- `oscura(testo) -> str`: ogni parte censurata diventa barre `█`; restano gli a capo.
- `html_fascicolo(testo, svelabile=None) -> Markup`, `html_riga(testo, svelabile=None) -> Markup`: Markdown senza
  HTML, link né immagini. `svelabile` è il nome del campo, quando le censure si possono togliere con un clic.
- `svela(testo, indice, atteso) -> str | None`: toglie una censura; None se il testo nel frattempo è cambiato.
- `per_vista(ritrovamento, giocatrice) -> dict | None`: None se nascosto, altrimenti campi già oscurati.
- Test: chiusa, non chiusa, su più righe, tra a capo di Windows, dentro grassetto/link/codice/HTML, vuota.

## 2. Dati — `schema.sql`, `db.py`, `indagini_db.py`, `indagini_web.py`

- Colonne di `ritrovamenti`: `descrizione_breve`, `classe`, `fascicolo`, `didascalia`, `immagine_id`,
  `visibile_giocatrice` (0; 1 per le righe che esistevano prima della colonna, una volta sola).
- La pulizia delle immagini orfane risparmia quelle dei ritrovamenti.
- `/indagini/immagini/<id>` non serve le foto usate solo da ritrovamenti.
- Test: conversione di un database vecchio, applicata due volte; foto che sopravvive alla pulizia.

## 3. Pagine — `ritrovamenti_web.py`, `templates/ritrovamenti/`, `static/ritrovamenti.js`, `static/style.css`

- Registro, fascicolo, foto, editor (nuovo e modifica), anteprima, svela, elimina, aggiunta rapida dalla cronaca.
- Barra, sommario e colonna della cronaca; tolte le pagine delle verità e la voce da terminale.
- Test: nessun segreto in alcuna pagina in vista giocatrice, permessi su ogni rotta, errori dell'editor.

## 4. Verifica

Test completi, prova nel browser su un database temporaneo, revisione indipendente.

## Punti da controllare in revisione

- Il segreto nel nome compare in titolo della pagina, etichette, conferme e messaggi.
- L'aggiunta e la modifica rapide dalla cronaca non cancellano il fascicolo.
- La vista cambia mentre l'editor è aperto: il testo scritto resta sullo schermo.
- Due schede aperte: un clic su una censura già cambiata non ne svela un'altra.
- Eventi senza episodio o senza luogo; cronaca ancora vuota.
