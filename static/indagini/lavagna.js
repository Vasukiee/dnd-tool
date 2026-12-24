/* La lavagna trasmessa in live. Il ragionamento si legge da sinistra a destra:

     quesito ── prove usate ── deduzione ── altri quesiti…

   Un quesito irrisolto finisce con un riquadro di "?" e un +, che apre la vista
   in cui piazzare le prove. Qui si disegna soltanto: ogni gesto passa a chi usa
   la lavagna tramite le funzioni in opzioni.

   opzioni: { suApri(quesito), suLeggi(voce), suPiazza(quesito, spazio, prova), suConferma(quesito) } */
window.Lavagna = (function () {
    "use strict";
    const { crea, figurina, titolo, urlImmagine, perId } = window.Indagini;

    const SVG = "http://www.w3.org/2000/svg";
    const PASSO = 84;           // spazio orizzontale tra due voci, dove corre il filo
    const STACCO = 46;          // spazio verticale tra due rami
    const ZOOM_MIN = 0.3, ZOOM_MAX = 2.4;
    const LEGGIBILE = 0.82;     // sotto questo zoom non si scende da soli: si segue l'ultima novità
    const PRIMO_PIANO = 1.5;

    const NOMI = { quesito: "Quesito", azione: "È successo", deduzione: "Deduzione", prova: "Prova" };

    function nomeVoce(v) {
        if (v.tipo === "esito") return v.esito_tipo === "soluzione" ? "Soluzione" : "Ipotesi";
        return NOMI[v.tipo];
    }

    class Lavagna {
        constructor(contenitore, opzioni) {
            this.el = contenitore;
            this.op = opzioni;
            this.cam = { x: 0, y: 0, k: 1 };
            this.note = new Set();      // chiavi già viste, per accorgersi delle novità
            this.voci = [];
            this.fili = document.createElementNS(SVG, "svg");
            this.fili.setAttribute("class", "lav__fili");
            this.strato = crea("div", { class: "lav__strato" });
            this.mondo = crea("div", { class: "lav__mondo" }, this.fili, this.strato);
            contenitore.append(this.mondo);
            contenitore.addEventListener("pointerdown", (e) => this._trascina(e));
            // Lasciare la presa sopra una nota non deve contare come un clic
            contenitore.addEventListener("click", (e) => {
                if (this.appenaMossa) e.stopPropagation();
                this.appenaMossa = false;
            }, true);
            contenitore.addEventListener("wheel", (e) => {
                e.preventDefault();
                this.zoom(Math.exp(-e.deltaY * 0.0015), e.clientX, e.clientY);
            }, { passive: false });
        }

        /* t: la parte "tabellone" di ciò che manda il server (vedi indagini_live.py) */
        disegna(t) {
            this.prove = perId(t.archivio);
            this.fuoco = t.fuoco;
            const radici = this._albero(t);
            this.voci = [];
            const raccogli = (v) => { this.voci.push(v); v.figli.forEach(raccogli); };
            radici.forEach(raccogli);

            const prima = this.voci.length && !this.note.size;
            // Anche una strada che si chiude è una novità da inquadrare
            this.voci.forEach((v) => { if (v.stato === "chiuso") v.chiave += "-chiusa"; });
            const nuove = this.voci.filter((v) => !this.note.has(v.chiave));
            this.voci.forEach((v) => { v.el = this._elemento(v); });
            this.strato.replaceChildren(...this.voci.map((v) => v.el));
            this._disponi(radici);
            this._annoda();
            if (!prima) nuove.forEach((v) => v.el.classList.add("voce--nuova"));
            this.note = new Set(this.voci.map((v) => v.chiave));

            // Piazzare una prova non sposta l'inquadratura; cambiare struttura o vista sì
            const forma = JSON.stringify([this.fuoco, this.voci.map((v) => v.chiave)]);
            if (forma !== this.forma) {
                this.novita = nuove.filter((v) => v.tipo !== "ignoto");
                this.forma = forma;
                this.inquadra(!prima);
            }
        }

        /* --- struttura --- */

        _albero(t) {
            const nodi = perId(t.nodi);
            const ordine = (a, b) => a.y - b.y || a.x - b.x || a.id - b.id;
            const genitore = new Map(), foto = new Map();
            for (const f of t.collegamenti) {
                if (!nodi.has(f.da_nodo)) foto.set(f.a_nodo, [...(foto.get(f.a_nodo) || []), f.da_nodo]);
                else if (!genitore.has(f.a_nodo)) genitore.set(f.a_nodo, f.da_nodo);
            }
            const figliDi = (id) => t.nodi.filter((n) => genitore.get(n.id) === id).sort(ordine);
            const fatti = new Set();

            const ramo = (n) => {
                fatti.add(n.id);
                const nota = { ...n, chiave: "nota" + n.id, figli: [] };
                let coda = nota;
                const appendi = (v) => { coda.figli.push(v); coda = v; };
                if (n.tipo === "quesito" && n.stato === "aperto") {
                    appendi({ tipo: "ignoto", chiave: "ignoto" + n.id, quesito: n, figli: [] });
                } else if (n.tipo === "quesito" && n.stato === "risolto") {
                    appendi({ tipo: "foto", chiave: "foto" + n.id, prove: n.spazi, figli: [] });
                    if (n.deduzione) appendi({ tipo: "deduzione", chiave: "deduzione" + n.id, titolo: "", testo: n.deduzione, figli: [] });
                }
                for (const f of figliDi(n.id)) if (!fatti.has(f.id)) coda.figli.push(ramo(f));
                // Un quesito nato da una prova la mostra appesa prima di sé
                if (genitore.has(n.id) || !foto.has(n.id)) return nota;
                return { tipo: "foto", chiave: "origine" + n.id, prove: foto.get(n.id), figli: [nota] };
            };

            const radici = t.nodi.filter((n) => !genitore.has(n.id)).sort(ordine).map(ramo);
            // Nodi che si aprono in cerchio non hanno un inizio: si parte dal primo rimasto
            for (const n of [...t.nodi].sort(ordine)) if (!fatti.has(n.id)) radici.push(ramo(n));
            return radici;
        }

        /* Ogni ramo occupa la sua fascia; chi genera sta al centro dei generati */
        _disponi(radici) {
            const somma = (figli) => figli.reduce((h, f) => h + f.fascia, STACCO * (figli.length - 1));
            const pesa = (v) => {
                v.w = v.el.offsetWidth;
                v.h = v.el.offsetHeight;
                v.figli.forEach(pesa);
                v.fascia = Math.max(v.h, v.figli.length ? somma(v.figli) : 0);
            };
            const posa = (v, x, alto) => {
                v.x = x;
                v.y = alto + (v.fascia - v.h) / 2;
                v.el.style.left = v.x + "px";
                v.el.style.top = v.y + "px";
                let y = alto + (v.fascia - (v.figli.length ? somma(v.figli) : 0)) / 2;
                for (const f of v.figli) {
                    // Il riquadro dei "?" sta attaccato alla sua nota: il + fa da ponte
                    posa(f, x + v.w + (f.tipo === "ignoto" ? 18 : PASSO), y);
                    y += f.fascia + STACCO;
                }
            };
            let y = 0;
            for (const r of radici) {
                pesa(r);
                posa(r, 0, y);
                y += r.fascia + STACCO * 1.4;
            }
        }

        /* --- tracciati, con un nodo a ogni capo --- */

        _annoda() {
            const corde = [], anelli = [];
            const corda = (x1, y1, x2, y2) => corde.push(`M${x1} ${y1} L${x2} ${y2}`);
            const anello = (x, y) => anelli.push([x, y]);
            const centro = (v) => v.y + v.h / 2;
            // Con più foto in colonna la corda le abbraccia; ritorna la x a cui agganciarsi
            const abbraccia = (v, x) => {
                const foto = v.tipo === "foto" ? [...v.el.children] : [];
                const righe = [...new Set(foto.map((f) => v.y + f.offsetTop + f.offsetHeight / 2))];
                if (righe.length > 1) {
                    corda(x, righe[0], x, righe[righe.length - 1]);
                    righe.forEach((r) => anello(x, r));
                }
            };
            for (const v of this.voci) {
                const figli = v.figli.filter((f) => f.tipo !== "ignoto");
                if (!figli.length) continue;
                const da = v.x + v.w + 14, y = centro(v);
                abbraccia(v, da);
                anello(da, y);
                if (figli.length === 1) {
                    corda(da, y, figli[0].x - 14, centro(figli[0]));
                } else {
                    const meta = da + (PASSO - 28) / 2;
                    corda(da, y, meta, y);
                    corda(meta, centro(figli[0]), meta, centro(figli[figli.length - 1]));
                    figli.forEach((f) => corda(meta, centro(f), f.x - 14, centro(f)));
                }
                figli.forEach((f) => { abbraccia(f, f.x - 14); anello(f.x - 14, centro(f)); });
            }
            const svg = (tag, attributi) => {
                const el = document.createElementNS(SVG, tag);
                Object.entries(attributi).forEach(([n, x]) => el.setAttribute(n, x));
                return el;
            };
            this.fili.replaceChildren(
                svg("path", { class: "lav__tracciato-ombra", d: corde.join(" ") }), svg("path", { class: "lav__tracciato", d: corde.join(" ") }),
                ...anelli.map(([cx, cy]) => svg("rect", { class: "lav__nodo", x: cx - 4.5, y: cy - 4.5, width: 9, height: 9 })));
        }

        /* --- voci --- */

        _elemento(v) {
            if (v.tipo === "foto") return crea("div", { class: "voce voce--foto" + (v.prove.length > 3 ? " voce--larga" : "") }, v.prove.map((p) => this._foto(p)));
            if (v.tipo === "ignoto") return this._ignoto(v.quesito);
            const grande = v.immagine_id && (v.tipo === "esito" || v.tipo === "quesito");
            const conTitolo = v.titolo || v.tipo !== "deduzione";
            return crea("article", {
                class: `voce nota nota--${v.tipo} nota--${v.stato || "ferma"}` + (grande ? " nota--grande" : "") + (v.esito_tipo === "soluzione" ? " nota--soluzione" : ""),
                onclick: () => this.op.suLeggi(v),
            },
            v.esito_tipo === "soluzione" ? crea("span", { class: "nota__fascetta" }, "Caso chiuso") : null,
            crea("p", { class: "nota__tipo" }, nomeVoce(v)),
            grande ? crea("img", { class: "nota__img", src: urlImmagine(v.immagine_id), alt: "", draggable: false }) : null,
            conTitolo ? crea("h2", { class: "nota__titolo" }, titolo(v)) : null,
            v.testo ? crea("p", { class: "nota__testo" }, v.testo) : null,
            v.stato === "chiuso" ? crea("p", { class: "nota__timbro" }, "Strada chiusa") : null,
            v.causa ? crea("p", { class: "nota__causa" }, v.causa) : null);
        }

        _foto(id) {
            const p = this.prove.get(id);
            if (!p) return crea("div", { class: "foto foto--ignota" }, "?");
            return crea("figure", { class: "foto", onclick: () => this.op.suLeggi(p) }, crea("div", { class: "foto__quadro" }, figurina(p)), crea("figcaption", {}, titolo(p)));
        }

        _ignoto(q) {
            const aperto = this.fuoco === q.id;
            const pieno = !q.spazi.includes(null);
            return crea("section", { class: "voce ignoto" + (aperto ? " ignoto--aperto" : "") },
                crea("button", { type: "button", tabindex: "-1", class: "ignoto__piu", "aria-label": "Piazza le prove", onclick: () => this.op.suApri(q.id) }, "+"),
                crea("div", { class: "ignoto__riquadro" },
                    crea("p", { class: "ignoto__testa" }, aperto ? "Metti qui le prove" : "Ramo sconosciuto"),
                    q.tentativi ? crea("p", { class: "ignoto__tacche", "aria-label": `Tentativi rimasti: ${q.rimasti} su ${q.tentativi}` },
                        Array.from({ length: q.tentativi }, (_, i) => crea("span", { class: i < q.rimasti ? "tacca" : "tacca tacca--persa" }))) : null,
                    crea("div", { class: "ignoto__spazi" + (q.spazi.length > 3 ? " ignoto__spazi--larghi" : "") }, q.spazi.map((p, i) => this._spazio(q, p, i, aperto))),
                    aperto ? crea("button", { type: "button", tabindex: "-1", class: "ignoto__conferma", disabled: !pieno, onclick: () => this.op.suConferma(q.id) }, "Conferma") : null));
        }

        _spazio(q, id, indice, aperto) {
            const p = id && this.prove.get(id);
            const el = crea("div", {
                class: "spazio" + (p ? " spazio--pieno" : ""),
                onclick: () => {
                    if (!aperto) this.op.suApri(q.id);
                    else if (p) this.op.suPiazza(q.id, indice, null);
                },
                ondragover: (e) => e.preventDefault(),
                ondrop: (e) => {
                    e.preventDefault();
                    const prova = Number(e.dataTransfer.getData("text/plain"));
                    if (this.prove.has(prova)) this.op.suPiazza(q.id, indice, prova);
                },
            }, p ? [crea("div", { class: "foto__quadro" }, figurina(p)), crea("figcaption", {}, titolo(p)), aperto ? crea("span", { class: "spazio__togli" }, "↩") : null] : "?");
            return el;
        }

        /* --- inquadratura --- */

        _limiti(voci) {
            const x = Math.min(...voci.map((v) => v.x)), y = Math.min(...voci.map((v) => v.y));
            return { x, y, w: Math.max(...voci.map((v) => v.x + v.w)) - x, h: Math.max(...voci.map((v) => v.y + v.h)) - y };
        }

        _inquadraRettangolo(r, k, area) {
            this.cam = { k, x: area.x + area.w / 2 - (r.x + r.w / 2) * k, y: area.y + area.h / 2 - (r.y + r.h / 2) * k };
        }

        /* tutto: mostra l'insieme anche se diventa piccolo */
        inquadra(dolce, tutto) {
            if (!this.voci.length) return;
            const W = this.el.clientWidth, H = this.el.clientHeight, base = W / 1280;
            const area = { x: W * 0.03, y: H * 0.12, w: W * 0.94, h: H * 0.76 };
            const entra = (r) => Math.min(area.w / r.w, area.h / r.h);
            this.mondo.classList.toggle("lav__mondo--dolce", Boolean(dolce));

            const aFuoco = this.voci.filter((v) => (v.quesito && v.quesito.id === this.fuoco) || (this.fuoco && v.chiave === "nota" + this.fuoco));
            if (aFuoco.length && !tutto) {
                area.w = W * 0.66;      // a destra c'è l'archivio
                const r = this._limiti(aFuoco);
                this._inquadraRettangolo(r, Math.min(entra(r), PRIMO_PIANO * base), area);
            } else {
                const r = this._limiti(this.voci), k = Math.min(entra(r), 1.25 * base);
                if (tutto || k >= LEGGIBILE * base) {
                    this._inquadraRettangolo(r, k, area);
                } else {
                    // Non ci sta tutto: si segue l'ultima novità, o i quesiti ancora aperti
                    const aperti = this.voci.filter((v) => v.tipo === "ignoto");
                    const scelte = this.novita.length ? this.novita : aperti.length ? aperti : this.voci.slice(-1);
                    const con = scelte.flatMap((v) => [v, ...v.figli.filter((f) => f.tipo === "ignoto")]);
                    const m = this._limiti(con);
                    this._inquadraRettangolo(m, Math.max(ZOOM_MIN * base, Math.min(LEGGIBILE * base, entra(m))), area);
                    this._accosta(r, area);
                }
            }
            this._applica();
        }

        /* Niente vuoto da un lato se dall'altro c'è ancora lavagna da mostrare */
        _accosta(r, area) {
            for (const [asse, lato] of [["x", "w"], ["y", "h"]]) {
                const inizio = area[asse] - r[asse] * this.cam.k, fine = area[asse] + area[lato] - (r[asse] + r[lato]) * this.cam.k;
                this.cam[asse] = r[lato] * this.cam.k <= area[lato] ? (inizio + fine) / 2 : Math.min(inizio, Math.max(fine, this.cam[asse]));
            }
        }

        _applica() {
            const { x, y, k } = this.cam;
            this.mondo.style.transform = `translate(${x}px, ${y}px) scale(${k})`;
        }

        /* fattore: quanto ingrandire; senza un punto, attorno al centro */
        zoom(fattore, clientX, clientY) {
            const r = this.el.getBoundingClientRect(), base = r.width / 1280;
            const px = clientX === undefined ? r.width / 2 : clientX - r.left, py = clientY === undefined ? r.height / 2 : clientY - r.top;
            const k = Math.min(ZOOM_MAX * base, Math.max(ZOOM_MIN * base, this.cam.k * fattore)), f = k / this.cam.k;
            this.cam = { k, x: px - (px - this.cam.x) * f, y: py - (py - this.cam.y) * f };
            this.mondo.classList.toggle("lav__mondo--dolce", clientX === undefined);
            this._applica();
        }

        _trascina(e) {
            if (e.button !== 0) return;
            const inizio = { ...this.cam };
            let mosso = false;
            const muovi = (ev) => {
                const dx = ev.clientX - e.clientX, dy = ev.clientY - e.clientY;
                if (!mosso && Math.hypot(dx, dy) < 5) return;
                mosso = true;
                this.mondo.classList.remove("lav__mondo--dolce");
                Object.assign(this.cam, { x: inizio.x + dx, y: inizio.y + dy });
                this._applica();
            };
            const fine = () => {
                window.removeEventListener("pointermove", muovi);
                window.removeEventListener("pointerup", fine);
                window.removeEventListener("pointercancel", fine);
                this.appenaMossa = mosso;
            };
            window.addEventListener("pointermove", muovi);
            window.addEventListener("pointerup", fine);
            window.addEventListener("pointercancel", fine);
        }
    }

    Lavagna.nomeVoce = nomeVoce;
    return Lavagna;
})();
