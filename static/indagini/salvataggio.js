/* Coda di salvataggio degli editor. Le modifiche ai campi si accumulano e
   partono dopo una pausa; tutto il resto parte subito, ma sempre in fila e
   dopo di loro.

   opzioni: { spia, ricevi(risposta), rileggi, ridisegna() }
   spia: elemento che mostra "Salvato"; rileggi: percorso da cui ripartire
   quando il server rifiuta una modifica. */
window.Salvataggio = (function () {
    "use strict";
    const { api, crea } = window.Indagini;

    class Salvataggio {
        constructor(opzioni) {
            this.op = opzioni;
            this.attesa = new Map();    // percorso -> campi da salvare
            this.coda = Promise.resolve();
            this.timer = null;

            window.addEventListener("pagehide", () => {
                for (const [percorso, campi] of this.attesa) {
                    api("PATCH", percorso, campi, { keepalive: true }).catch(() => {});
                }
            });
            window.addEventListener("beforeunload", (e) => {
                if (this.op.spia.classList.contains("ind-salvataggio--errore") && this.attesa.size) e.preventDefault();
            });
        }

        segnala(testo, errore, riprova) {
            this.op.spia.classList.toggle("ind-salvataggio--errore", Boolean(errore));
            this.op.spia.replaceChildren(testo, riprova
                ? crea("button", { type: "button", class: "btn ind-btn", onclick: () => this.svuota() }, "Riprova") : "");
        }

        salvaDopo(percorso, campi) {
            this.attesa.set(percorso, { ...this.attesa.get(percorso), ...campi });
            this.segnala("Salvataggio…");
            clearTimeout(this.timer);
            this.timer = setTimeout(() => this.svuota(), 500);
        }

        svuota() {
            return this._inFila().catch((e) => this._gestisci(e));
        }

        /* Modifica della struttura. Ritorna la risposta, o null se è fallita;
           lancia solo il 409 che chiede conferma (e.dati.mosse). */
        async modifica(metodo, percorso, corpo) {
            try {
                return await this._inFila(async () => {
                    const r = await api(metodo, percorso, corpo);
                    this._ricevi(r);
                    this.op.ridisegna();
                    return r;
                });
            } catch (e) {
                if (e.codice === 409 && e.dati.mosse) throw e;
                await this._gestisci(e);
                return null;
            }
        }

        /* Ciò che si sta ancora scrivendo è più recente di ogni risposta:
           trova(tipo, id) ritorna l'elemento su cui rimetterlo. */
        sovrapponi(trova) {
            for (const [percorso, campi] of this.attesa) {
                const [, tipo, id] = percorso.split("/");
                const el = trova(tipo, Number(id));
                if (el) Object.assign(el, campi);
            }
        }

        _ricevi(r) {
            this.op.ricevi(r);
        }

        async _inviaAttesa() {
            clearTimeout(this.timer);
            for (const [percorso, campi] of [...this.attesa]) {
                this.attesa.delete(percorso);
                try {
                    this._ricevi(await api("PATCH", percorso, campi));
                } catch (e) {
                    // Server spento o vista cambiata: le modifiche restano qui, pronte a ripartire
                    if (e.codice === 0 || e.codice === 403 || e.codice >= 500) {
                        this.attesa.set(percorso, { ...campi, ...this.attesa.get(percorso) });
                    }
                    throw e;
                }
            }
        }

        _inFila(operazione) {
            const esito = this.coda.then(async () => {
                this.segnala("Salvataggio…");
                await this._inviaAttesa();
                const risultato = operazione ? await operazione() : null;
                if (!this.attesa.size) this.segnala("Salvato");
                return risultato;
            });
            this.coda = esito.catch(() => {});
            return esito;
        }

        async _gestisci(e) {
            if (this.attesa.size) {
                this.segnala("Non salvato. " + e.message, true, true);
                return;
            }
            this.segnala(e.message, true);
            if (e.codice === 0) return;
            // La modifica è stata rifiutata: si riparte da ciò che c'è davvero
            try {
                this._ricevi(await api("GET", this.op.rileggi));
                this.op.ridisegna();
            } catch (_) { /* il messaggio d'errore è già a schermo */ }
        }
    }

    return Salvataggio;
})();
