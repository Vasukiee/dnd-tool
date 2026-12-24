/* Primo piano della vista giocatrice: l'indizio appena scoperto sale al centro
   dello schermo, si lascia leggere e poi vola al suo posto nel grafo. La
   rivelazione passa dallo stesso livello con una sequenza sua (buio, "!",
   stella), tarata sui 7 secondi del suono.

   Un solo livello e una coda. Finché un indizio è qui, il grafo tiene nascosta
   la sua carta: per questo l'unica fonte è attende(id), che dipende dalla coda
   e non da uno stile. L'avanzamento va a setTimeout e non a fotogrammi o fine
   animazione, che in una scheda rallentata possono non arrivare mai; se la
   scheda si nasconde si chiude tutto e le carte compaiono. */
window.IndaginiPrimoPiano = (function () {
    'use strict';

    const SVG_NS = 'http://www.w3.org/2000/svg';
    const MASSIMO = 3;            // fra in onda e in coda: gli altri vanno dritti nel grafo
    const SOSTA_MS = 5000;
    const SOSTA_IN_CODA_MS = 2200;
    const VOLO_MS = 700;
    const SFUMA_MS = 220;         // fine del volo: la scheda sfuma nella carta del grafo
    const ATTESA_IMMAGINE_MS = 800;
    // Rivelazione: buio, punto esclamativo, stella, volo
    const BUIO_MS = 600;
    const ESCLAMA_MS = 500;
    const STELLA_MS = 4500;
    const VOLO_RIVELAZIONE_MS = 900;

    /* opzioni:
       - arrivo(n): dove atterra, {x, y, larghezza} in px dentro il livello, o
         null se nel grafo non c'è (allora sfuma sul posto)
       - suInizio(n): va in onda adesso (il suono parte qui)
       - suArrivo(id): la carta del grafo può comparire */
    function crea(box, opzioni) {
        const grafo = box.parentElement;
        let coda = [];                // {n, breve}
        let corrente = null;          // {n, breve, el, inizio, fineVolo, arrivato}
        let timer = null;
        let liberoDa = 0;

        const eRivelazione = n => n.tipo_speciale === 'rivelazione';
        const movimentoRidotto = () => window.matchMedia('(prefers-reduced-motion: reduce)').matches;

        function dopo(ms, fn) {
            clearTimeout(timer);
            timer = setTimeout(() => {
                try { fn(); } catch (e) { console.warn('Primo piano:', e); chiudi(); }
            }, ms);
        }

        function attende(id) {
            return coda.some(v => v.n.id === id) ||
                (corrente !== null && !corrente.arrivato && corrente.n.id === id);
        }

        // Prende in carico i nodi che trova posto a mostrare e restituisce i loro
        // id. La rivelazione c'è sempre, e per ultima.
        function accoda(nodi) {
            const rivelazioni = nodi.filter(eRivelazione);
            const posti = MASSIMO - coda.length - (corrente ? 1 : 0) - rivelazioni.length;
            const presi = nodi.filter(n => !eRivelazione(n)).slice(0, Math.max(0, posti)).concat(rivelazioni);
            const breve = presi.length > 1 || corrente !== null;
            presi.forEach(n => coda.push({ n, breve }));
            if (corrente && presi.length) corrente.breve = true;
            return new Set(presi.map(n => n.id));
        }

        function avvia() {
            if (!corrente) prossimo();
            else if (corrente.sosta) programmaVolo();
        }

        // Qualcosa copre ancora la scena (sipario o lavagna che si aprono): si aspetta
        function attendi(ms) { liberoDa = Math.max(liberoDa, Date.now() + ms); }

        function prossimo() {
            clearTimeout(timer); // chi c'era poteva ancora aspettare la sua immagine
            corrente = coda.shift() || null;
            if (!corrente) { spegni(); return; }
            grafo.classList.add('primo-piano-aperto');
            dopo(0, prepara);
        }

        function prepara() {
            const c = corrente;
            const attesa = liberoDa - Date.now();
            if (attesa > 0) { dopo(attesa, prepara); return; }
            if (eRivelazione(c.n) || !c.n.immagine_url) { entra(c); return; }
            // L'immagine si carica prima, così la scheda nasce già della sua misura
            const parti = () => { if (corrente === c && !c.el) dopo(0, () => entra(c)); };
            const pre = new Image();
            pre.onload = parti;
            pre.onerror = () => { c.senzaImmagine = true; parti(); };
            pre.src = c.n.immagine_url;
            dopo(ATTESA_IMMAGINE_MS, () => entra(c));
        }

        function entra(c) {
            if (corrente !== c || c.el) return;
            const rivelazione = eRivelazione(c.n);
            const el = rivelazione ? creaRivelazione(c.n) : creaScheda(c.n, !c.senzaImmagine);
            box.appendChild(el);
            void box.offsetWidth; // fissa lo stato di partenza delle transizioni
            c.el = el;
            box.classList.toggle('primo-piano--rivelazione', rivelazione);
            box.classList.add('is-acceso');
            el.classList.add('is-entrata');
            opzioni.suInizio(c.n);
            if (rivelazione) {
                dopo(BUIO_MS, () => {
                    el.classList.add('is-esclamazione');
                    dopo(ESCLAMA_MS, () => {
                        el.classList.replace('is-esclamazione', 'is-stella');
                        dopo(STELLA_MS, vola);
                    });
                });
            } else {
                c.inizio = Date.now();
                c.sosta = true;
                programmaVolo();
            }
        }

        function programmaVolo() {
            const sosta = corrente.breve ? SOSTA_IN_CODA_MS : SOSTA_MS;
            dopo(Math.max(0, corrente.inizio + sosta - Date.now()), vola);
        }

        function vola() {
            const c = corrente;
            const durata = movimentoRidotto() ? SFUMA_MS :
                (eRivelazione(c.n) ? VOLO_RIVELAZIONE_MS : VOLO_MS);
            c.sosta = false;
            c.fineVolo = Date.now() + durata;
            if (!coda.length) spegni();
            punta(c);
            dopo(durata - SFUMA_MS, () => {
                arriva(c);
                dopo(SFUMA_MS, () => { c.el.remove(); prossimo(); });
            });
        }

        // L'arrivo si calcola dall'inquadratura di adesso; se cambia a metà volo
        // (nuovo indizio, finestra ridimensionata) riposiziona() corregge la rotta.
        function punta(c) {
            const resto = Math.max(SFUMA_MS, c.fineVolo - Date.now());
            const meta = movimentoRidotto() ? null : opzioni.arrivo(c.n);
            c.el.style.transition = `transform ${resto}ms cubic-bezier(0.5, 0, 0.2, 1), ` +
                `opacity ${SFUMA_MS}ms ease ${resto - SFUMA_MS}ms`;
            if (meta) {
                const dx = meta.x - (c.el.offsetLeft + c.el.offsetWidth / 2);
                const dy = meta.y - (c.el.offsetTop + c.el.offsetHeight / 2);
                c.el.style.transform = `translate(${dx}px, ${dy}px) scale(${meta.larghezza / c.el.offsetWidth})`;
            }
            c.el.style.opacity = '0';
        }

        function riposiziona() {
            if (corrente && corrente.fineVolo && !corrente.arrivato) punta(corrente);
        }

        function arriva(c) {
            if (c.arrivato) return;
            c.arrivato = true;
            opzioni.suArrivo(c.n.id);
        }

        function spegni() {
            box.classList.remove('is-acceso');
            grafo.classList.remove('primo-piano-aperto');
        }

        function dissolvi(el) {
            el.style.transform = getComputedStyle(el).transform;
            el.style.transition = 'opacity 0.2s ease';
            el.style.opacity = '0';
            setTimeout(() => el.remove(), 200);
        }

        // Un clic: via questo, avanti il prossimo. Il livello resta su ancora un
        // attimo, così un doppio clic non apre la carta che c'è sotto.
        function salta() {
            const c = corrente;
            if (!c || !c.el || c.saltato) return;
            c.saltato = true;
            c.sosta = false;
            dissolvi(c.el);
            arriva(c);
            dopo(300, prossimo);
        }

        // Via tutto subito: le carte in attesa compaiono nel grafo
        function chiudi() {
            if (!corrente && !coda.length) return;
            clearTimeout(timer);
            const c = corrente;
            const attesi = coda.map(v => v.n.id);
            if (c && !c.arrivato) attesi.push(c.n.id);
            corrente = null;
            coda = [];
            spegni();
            if (c && c.el) dissolvi(c.el);
            attesi.forEach(opzioni.suArrivo);
        }

        // Lascia solo gli indizi ancora scoperti (nuova partita, cronologia eliminata)
        function tieni(scoperti) {
            coda = coda.filter(v => scoperti.has(v.n.id));
            if (corrente && !scoperti.has(corrente.n.id)) {
                if (corrente.el) salta(); else prossimo();
            }
        }

        box.addEventListener('click', salta);
        document.addEventListener('visibilitychange', () => { if (document.hidden) chiudi(); });

        return { accoda, avvia, attende, attendi, riposiziona, chiudi, tieni };
    }

    function nodo(tag, classe, testo) {
        const el = document.createElement(tag);
        el.className = classe;
        if (testo) el.textContent = testo;
        return el;
    }

    function creaScheda(n, conImmagine) {
        const el = nodo('article', 'primo-piano__scheda');
        if (n.immagine_url && conImmagine) {
            const img = nodo('img', 'primo-piano__immagine');
            img.alt = '';
            img.onerror = () => img.remove();
            img.src = n.immagine_url;
            el.appendChild(img);
        }
        const testi = nodo('div', 'primo-piano__testi');
        testi.appendChild(nodo('p', 'primo-piano__occhiello', 'Nuovo indizio'));
        testi.appendChild(nodo('h2', 'primo-piano__titolo', n.titolo));
        if (n.descrizione) testi.appendChild(nodo('p', 'primo-piano__testo', n.descrizione));
        el.appendChild(testi);
        return el;
    }

    function creaRivelazione(n) {
        const el = nodo('article', 'primo-piano__rivelazione');
        el.appendChild(nodo('span', 'primo-piano__esclamazione', '!'));
        const stella = nodo('div', 'primo-piano__stella');
        // Stessa stella del grafo, col raggio della punta più lunga ai bordi del
        // riquadro: rimpicciolendo combaciano
        const svg = document.createElementNS(SVG_NS, 'svg');
        svg.setAttribute('viewBox', '-115 -115 230 230');
        const poligono = document.createElementNS(SVG_NS, 'polygon');
        poligono.setAttribute('points', window.IndaginiShared.stellaPunti(0, 0, 100, 42, 9));
        svg.appendChild(poligono);
        stella.appendChild(svg);
        stella.appendChild(nodo('h2', 'primo-piano__titolo', n.titolo));
        el.appendChild(stella);
        return el;
    }

    return { crea };
})();
