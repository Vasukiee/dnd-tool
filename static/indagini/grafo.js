/* Disegna il grafo di un'indagine: carte, fili, spostamento e zoom.
   Non parla con il server: avvisa chi lo usa tramite le funzioni in opzioni.

   opzioni: { modificabile, suNodo(id), suFilo(id), suSfondo(), suSposta(id, x, y),
              suCollega(origine, aNodo, puntoSchermo) }
   origine: { da_nodo } oppure { da_combinazione } */
window.VistaGrafo = (function () {
    "use strict";
    const { crea, nomeTipo, titolo, urlImmagine, perId } = window.Indagini;

    const SVG = "http://www.w3.org/2000/svg";
    const ZOOM_MIN = 0.2, ZOOM_MAX = 2;
    const SOGLIA = 4;   // pixel oltre i quali un clic diventa trascinamento
    const NOMI_STATO = { nascosto: "Nascosto", aperto: "Aperto", completato: "Completato", bloccato: "Bloccato" };

    function svg(tag, attributi) {
        const el = document.createElementNS(SVG, tag);
        for (const [n, v] of Object.entries(attributi)) el.setAttribute(n, v);
        return el;
    }

    class VistaGrafo {
        constructor(contenitore, opzioni) {
            this.contenitore = contenitore;
            this.op = opzioni;
            this.vista = { x: 40, y: 40, k: 1 };
            this.carte = new Map();
            this.dati = { nodi: [], combinazioni: [], collegamenti: [] };
            this.extra = {};

            this.fili = svg("svg", { class: "grafo__fili", "aria-hidden": "true" });
            this.strato = crea("div", { class: "grafo__strato" });
            this.mondo = crea("div", { class: "grafo__mondo" }, this.fili, this.strato);
            this.vuoto = crea("p", { class: "grafo__vuoto" }, opzioni.testoVuoto || "Nessun nodo.");
            contenitore.classList.add("grafo");
            contenitore.append(this.mondo, this.vuoto);

            contenitore.addEventListener("pointerdown", (e) => this._premi(e));
            contenitore.addEventListener("wheel", (e) => this._rotella(e), { passive: false });
            this._applicaVista();
            // I caratteri arrivano dopo e cambiano l'altezza delle carte
            document.fonts.ready.then(() => { if (!this.inUso) this._disegnaFili(); });
        }

        /* extra: { stati, risolti, fili, vicoli, avvisi, rimasti, restano, selezionato: {tipo, id} } */
        disegna(dati, extra) {
            if (this.inUso) {
                // Una carta è in mano: ridisegnare ora la farebbe sparire
                this.rimandato = [dati, extra];
                return;
            }
            this.rimandato = null;
            this.dati = dati;
            this.extra = extra || {};
            this.vuoto.hidden = dati.nodi.length > 0;
            const combinazioni = new Map(dati.nodi.map((n) => [n.id, []]));
            dati.combinazioni.forEach((c) => combinazioni.get(c.quesito_id).push(c));
            this.nodi = perId(dati.nodi);

            // Ridisegnare toglierebbe il fuoco alla carta su cui si è con la tastiera
            const fuoco = this.strato.contains(document.activeElement)
                ? Number(document.activeElement.dataset.nodo) : null;
            this.carte.clear();
            this.strato.replaceChildren(...dati.nodi.map((n) => {
                const carta = this._carta(n, combinazioni.get(n.id));
                this.carte.set(n.id, carta);
                return carta;
            }));
            if (fuoco && this.carte.has(fuoco)) this.carte.get(fuoco).focus({ preventScroll: true });
            this._disegnaFili();
        }

        _carta(n, combinazioni) {
            const { stati, risolti, vicoli, avvisi, selezionato, rimasti, restano } = this.extra;
            const stato = stati && stati[n.id];
            // "Fuori scena" è un'informazione, non qualcosa da completare
            const conAvviso = (avvisi || []).filter((a) => a.nodo_id === n.id && a.codice !== "fuori_scena");
            const vicolo = (vicoli || []).includes(n.id);
            const scelta = risolti && risolti[n.id];

            const carta = crea("div", {
                class: ["carta", `carta--${n.tipo}`, stato && `carta--${stato}`,
                    selezionato && selezionato.tipo === "nodo" && selezionato.id === n.id && "carta--selezionata",
                ].filter(Boolean).join(" "),
                "data-nodo": n.id, tabindex: "0", role: "button",
                onkeydown: (e) => {
                    if (e.target === carta && (e.key === "Enter" || e.key === " ")) {
                        e.preventDefault();
                        this.op.suNodo(n.id);
                    }
                },
            },
            crea("div", { class: "carta__testa" },
                crea("span", { class: "carta__tipo" }, nomeTipo(n)),
                n.tipo === "azione" && n.segreta ? crea("span", { class: "carta__nota" }, "segreta") : null,
                n.tentativi ? crea("span", { class: "carta__nota", title: "Tentativi" },
                    rimasti && n.id in rimasti ? `${rimasti[n.id]}/${n.tentativi} tent.` : `${n.tentativi} tent.`) : null,
                n.scadenza && (!stato || (restano && n.id in restano))
                    ? crea("span", { class: "carta__nota", title: "Azioni prima che si chiuda" }, `⏳${restano ? restano[n.id] : n.scadenza}`) : null,
                stato ? crea("span", { class: "carta__stato" }, NOMI_STATO[stato]) : null),
            n.immagine_id
                ? crea("img", { class: "carta__img", src: urlImmagine(n.immagine_id), alt: "", draggable: false })
                : null,
            crea("div", { class: "carta__titolo" }, titolo(n)),
            conAvviso.length
                ? crea("div", { class: "carta__avviso", title: conAvviso.map((a) => a.testo).join("\n") }, "⚠ Da completare")
                : null,
            vicolo ? crea("div", { class: "carta__avviso" }, "⚠ Vicolo cieco") : null);

            if (n.tipo === "quesito") {
                combinazioni.forEach((c, i) => {
                    const prove = c.prove.map((p) => titolo(this.nodi.get(p))).join(" + ") || "nessuna prova";
                    carta.append(crea("div", {
                        class: "carta__combinazione" + (scelta === c.id ? " carta__combinazione--scelta" : ""),
                        "data-combinazione": c.id,
                    }, crea("span", {}, `${i + 1}. ${prove}`), this._maniglia()));
                });
            } else {
                carta.append(this._maniglia());
            }
            carta.style.left = n.x + "px";
            carta.style.top = n.y + "px";
            return carta;
        }

        _maniglia() {
            return crea("span", {
                class: "maniglia" + (this.op.modificabile ? " maniglia--attiva" : ""),
                title: this.op.modificabile ? "Trascina su un altro nodo per collegarlo" : null,
            });
        }

        /* --- fili --- */

        _partenza(filo) {
            const carta = filo.da_combinazione
                ? this.strato.querySelector(`[data-combinazione="${filo.da_combinazione}"]`)
                : this.carte.get(filo.da_nodo);
            return this._centro(carta.querySelector(":scope > .maniglia"));
        }

        _centro(el) {
            const r = el.getBoundingClientRect();
            return this._nelMondo(r.left + r.width / 2, r.top + r.height / 2);
        }

        _nelMondo(clientX, clientY) {
            const r = this.contenitore.getBoundingClientRect();
            return { x: (clientX - r.left - this.vista.x) / this.vista.k, y: (clientY - r.top - this.vista.y) / this.vista.k };
        }

        /* verso: 1 se il filo entra nella carta da sinistra, -1 se da destra */
        _curva(a, b, verso = 1) {
            const d = Math.max(50, Math.abs(b.x - a.x) / 2);
            return `M${a.x} ${a.y} C${a.x + d} ${a.y} ${b.x - d * verso} ${b.y} ${b.x} ${b.y}`;
        }

        _disegnaFili() {
            const { fili, selezionato } = this.extra;
            const percorsi = new Set(fili || []);
            this.fili.replaceChildren(...this.dati.collegamenti.map((c) => {
                const carta = this.carte.get(c.a_nodo);
                const a = this._partenza(c);
                // Se la carta sta dietro o sotto la partenza, il filo entra da destra
                const verso = a.x > carta.offsetLeft ? -1 : 1;
                const b = { x: carta.offsetLeft + (verso < 0 ? carta.offsetWidth : 0), y: carta.offsetTop + 22 };
                const d = this._curva(a, b, verso);
                const g = svg("g", {
                    class: ["filo", `filo--${c.tipo}`, fili && (percorsi.has(c.id) ? "filo--percorso" : "filo--spento"),
                        selezionato && selezionato.tipo === "filo" && selezionato.id === c.id && "filo--selezionato",
                    ].filter(Boolean).join(" "),
                    "data-filo": c.id,
                });
                g.append(svg("path", { class: "filo__presa", d }), svg("path", { class: "filo__linea", d }));
                g.append(c.tipo === "apre"
                    ? svg("path", { class: "filo__punta", d: `M${b.x} ${b.y} l${-9 * verso} -5 v10 z` })
                    : svg("path", { class: "filo__croce", d: `M${b.x - 7 * verso - 5} ${b.y - 6} l10 12 m0 -12 l-10 12` }));
                return g;
            }));
        }

        /* --- vista --- */

        _applicaVista() {
            const { x, y, k } = this.vista;
            this.mondo.style.transform = `translate(${x}px, ${y}px) scale(${k})`;
            this.contenitore.style.setProperty("--grafo-x", x + "px");
            this.contenitore.style.setProperty("--grafo-y", y + "px");
            this.contenitore.style.setProperty("--grafo-passo", 28 * k + "px");
        }

        inquadra() {
            if (!this.carte.size) return;
            let x1 = Infinity, y1 = Infinity, x2 = -Infinity, y2 = -Infinity;
            for (const c of this.carte.values()) {
                x1 = Math.min(x1, c.offsetLeft);
                y1 = Math.min(y1, c.offsetTop);
                x2 = Math.max(x2, c.offsetLeft + c.offsetWidth);
                y2 = Math.max(y2, c.offsetTop + c.offsetHeight);
            }
            const { clientWidth: w, clientHeight: h } = this.contenitore;
            const k = Math.max(ZOOM_MIN, Math.min(1, (w - 60) / (x2 - x1), (h - 60) / (y2 - y1)));
            this.vista = { k, x: (w - (x1 + x2) * k) / 2, y: (h - (y1 + y2) * k) / 2 };
            this._applicaVista();
        }

        /* Punto libero al centro della vista, per i nodi nuovi */
        centroLibero() {
            const r = this.contenitore.getBoundingClientRect();
            const p = this._nelMondo(r.left + r.width / 2 - 110 * this.vista.k, r.top + r.height / 3);
            const occupato = () => this.dati.nodi.some((n) => Math.abs(n.x - p.x) < 24 && Math.abs(n.y - p.y) < 24);
            while (occupato()) { p.x += 32; p.y += 32; }
            return { x: Math.round(p.x), y: Math.round(p.y) };
        }

        _rotella(e) {
            e.preventDefault();
            const r = this.contenitore.getBoundingClientRect();
            const px = e.clientX - r.left, py = e.clientY - r.top;
            const k = Math.min(ZOOM_MAX, Math.max(ZOOM_MIN, this.vista.k * Math.exp(-e.deltaY * 0.0015)));
            const f = k / this.vista.k;
            this.vista = { k, x: px - (px - this.vista.x) * f, y: py - (py - this.vista.y) * f };
            this._applicaVista();
        }

        /* --- puntatore --- */

        _premi(e) {
            if (e.button !== 0) return;
            const carta = e.target.closest(".carta");
            const maniglia = e.target.closest(".maniglia--attiva");
            const filo = e.target.closest("[data-filo]");
            if (maniglia) this._tiraFilo(e, maniglia);
            else if (carta) this._premiCarta(e, carta);
            else this._premiSfondo(e, filo);
        }

        /* Segue il puntatore fino al rilascio. alFine(mosso, evento) */
        _segui(e, alMovimento, alFine) {
            let mosso = false;
            this.inUso = true;
            const muovi = (ev) => {
                if (ev.pointerId !== e.pointerId) return;
                if (!mosso && Math.hypot(ev.clientX - e.clientX, ev.clientY - e.clientY) < SOGLIA) return;
                mosso = true;
                alMovimento(ev);
            };
            const fine = (ev) => {
                if (ev.pointerId !== e.pointerId) return;
                window.removeEventListener("pointermove", muovi);
                window.removeEventListener("pointerup", fine);
                window.removeEventListener("pointercancel", fine);
                this.inUso = false;
                alFine(mosso, ev);
                if (this.rimandato) this.disegna(...this.rimandato);
            };
            window.addEventListener("pointermove", muovi);
            window.addEventListener("pointerup", fine);
            window.addEventListener("pointercancel", fine);
        }

        _premiSfondo(e, filo) {
            const inizio = { ...this.vista };
            this._segui(e, (ev) => {
                this.vista.x = inizio.x + ev.clientX - e.clientX;
                this.vista.y = inizio.y + ev.clientY - e.clientY;
                this._applicaVista();
            }, (mosso) => {
                if (mosso) return;
                if (filo && this.op.suFilo) this.op.suFilo(Number(filo.dataset.filo));
                else this.op.suSfondo();
            });
        }

        _premiCarta(e, carta) {
            const id = Number(carta.dataset.nodo);
            const x0 = carta.offsetLeft, y0 = carta.offsetTop;
            const pos = { x: x0, y: y0 };
            this._segui(e, (ev) => {
                if (!this.op.modificabile) return;
                pos.x = Math.round(x0 + (ev.clientX - e.clientX) / this.vista.k);
                pos.y = Math.round(y0 + (ev.clientY - e.clientY) / this.vista.k);
                carta.style.left = pos.x + "px";
                carta.style.top = pos.y + "px";
                carta.classList.add("carta--in-mano");
                this._disegnaFili();
            }, (mosso) => {
                carta.classList.remove("carta--in-mano");
                if (mosso && this.op.modificabile) this.op.suSposta(id, pos.x, pos.y);
                else if (!mosso) this.op.suNodo(id);
            });
        }

        _tiraFilo(e, maniglia) {
            e.preventDefault();
            const combinazione = maniglia.closest("[data-combinazione]");
            const daNodo = Number(maniglia.closest(".carta").dataset.nodo);
            const origine = combinazione
                ? { da_combinazione: Number(combinazione.dataset.combinazione) } : { da_nodo: daNodo };
            const a = this._centro(maniglia);
            const linea = svg("path", { class: "filo__linea filo__linea--bozza", d: "" });
            this.fili.append(linea);
            const sotto = (ev) => {
                const el = document.elementFromPoint(ev.clientX, ev.clientY);
                const carta = el && el.closest(".carta");
                return carta && this.strato.contains(carta) && Number(carta.dataset.nodo) !== daNodo ? carta : null;
            };
            let bersaglio = null;
            const segna = (carta) => {
                if (bersaglio) bersaglio.classList.remove("carta--bersaglio");
                bersaglio = carta;
                if (bersaglio) bersaglio.classList.add("carta--bersaglio");
            };
            this._segui(e, (ev) => {
                linea.setAttribute("d", this._curva(a, this._nelMondo(ev.clientX, ev.clientY)));
                segna(sotto(ev));
            }, (mosso, ev) => {
                linea.remove();
                const carta = mosso && ev.type === "pointerup" ? sotto(ev) : null;
                segna(null);
                if (carta) this.op.suCollega(origine, Number(carta.dataset.nodo), { x: ev.clientX, y: ev.clientY });
            });
        }
    }

    return VistaGrafo;
})();
