/* Biglietto "Spunti di conversazione" della vista giocatrice: chi ha davanti e
   di cosa può parlargli. Suggerisce e basta: non si clicca, non conta le voci e
   non dice quante ne mancano. Riceve dal server solo ciò che il master ha già
   mostrato ({nome, promemoria, voci: [{testo, chiesto}]} oppure null).
   Entrate e uscite sono transizioni, non animazioni: queste ultime sono spente
   di default nel sito (html.motion-disabled). */
window.IndaginiSpunti = (function () {
    'use strict';

    const USCITA_MS = 450;

    function crea(box) {
        const nomeEl = box.querySelector('.player-spunti__nome');
        const promemoriaEl = box.querySelector('.player-spunti__promemoria');
        const lista = box.querySelector('.player-spunti__lista');
        const righe = new Map(); // testo -> li
        let nomeCorrente = null;
        let timer = null;
        // suCambio: chiamata quando il biglietto compare, cresce o se ne va
        const api = { aggiorna, ingombro, suCambio: null };

        // Rettangolo occupato sullo schermo, o null se non si vede
        function ingombro() {
            return nomeCorrente !== null && box.offsetWidth ? box.getBoundingClientRect() : null;
        }

        function aggiornaVoci(voci) {
            const testi = new Set(voci.map(v => v.testo));
            righe.forEach((li, testo) => {
                if (!testi.has(testo)) { li.remove(); righe.delete(testo); }
            });
            const nuove = [];
            voci.forEach((v, i) => {
                let li = righe.get(v.testo);
                if (!li) {
                    li = document.createElement('li');
                    li.className = 'player-spunti__voce player-spunti__voce--fuori';
                    li.textContent = v.testo;
                    li.style.transitionDelay = `${150 + nuove.length * 80}ms`;
                    righe.set(v.testo, li);
                    nuove.push(li);
                }
                li.classList.toggle('player-spunti__voce--chiesta', v.chiesto);
                // Si sposta solo chi è fuori posto: reinserire una riga ne
                // interromperebbe la dissolvenza
                if (lista.children[i] !== li) lista.insertBefore(li, lista.children[i] || null);
            });
            box.classList.toggle('player-spunti--fitto', voci.length > 6);
            if (!nuove.length) return;
            void box.offsetWidth; // fissa lo stato di partenza della transizione
            nuove.forEach(li => {
                li.classList.remove('player-spunti__voce--fuori');
                // Il ritardo vale solo per l'entrata, non per quando si spegne
                setTimeout(() => { li.style.transitionDelay = ''; }, 1500);
            });
        }

        function apri(dati) {
            nomeCorrente = dati.nome;
            nomeEl.textContent = dati.nome;
            lista.textContent = '';
            righe.clear();
            box.hidden = false;
            void box.offsetWidth;
            box.classList.add('player-spunti--aperto');
            riempi(dati, true);
        }

        function riempi(dati, appenaAperto) {
            promemoriaEl.textContent = dati.promemoria || '';
            promemoriaEl.hidden = !dati.promemoria;
            lista.hidden = dati.voci.length === 0;
            const prima = box.offsetHeight;
            aggiornaVoci(dati.voci);
            if (api.suCambio && (appenaAperto || box.offsetHeight !== prima)) api.suCambio();
        }

        function aggiorna(dati) {
            if (dati && dati.nome === nomeCorrente) { riempi(dati); return; }
            clearTimeout(timer);
            if (nomeCorrente === null && box.hidden) {
                if (dati) apri(dati);
                return;
            }
            // Prima esce il biglietto vecchio, poi entra (se c'è) quello nuovo
            nomeCorrente = null;
            box.classList.remove('player-spunti--aperto');
            timer = setTimeout(() => {
                box.hidden = true;
                if (dati) apri(dati);
                else if (api.suCambio) api.suCambio();
            }, USCITA_MS);
        }

        return api;
    }

    return { crea };
})();
