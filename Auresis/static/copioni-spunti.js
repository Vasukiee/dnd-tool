/* Spunti di conversazione nel copione (blocchi @spunti), solo per il master.
   Il pulsante mostra il biglietto alla giocatrice, o gli aggiunge le voci del
   blocco se quel personaggio è già sullo schermo; un click su una voce la segna
   come già chiesta, un altro click la riaccende. Lo stato vero sta sul server:
   qui si ridisegna e basta, su tutti i blocchi dello stesso personaggio e
   sulle copie che ne fa la "Lettura a Scene". */
(function () {
    'use strict';

    const stati = {}; // indagine -> biglietto aperto | null
    const code = {};    // indagine -> comandi in fila, uno dopo l'altro
    const comandi = {}; // indagine -> quanti comandi sono partiti finora

    const norma = t => (t || '').trim().replace(/\s+/g, ' ').toLowerCase();
    const blocchi = () => document.querySelectorAll('.copione-spunti[data-indagine-id]');

    function disegna() {
        blocchi().forEach(blocco => {
            const aperto = stati[blocco.dataset.indagineId];
            const mio = Boolean(aperto) && norma(aperto.nome) === norma(blocco.dataset.nome);
            const sulBiglietto = new Map(mio ? aperto.voci.map(v => [norma(v.testo), v.chiesto]) : []);
            let daAggiungere = 0;
            blocco.querySelectorAll('.copione-spunti__voce').forEach(b => {
                const chiesto = sulBiglietto.get(norma(b.dataset.voce));
                if (chiesto === undefined) daAggiungere += 1;
                b.disabled = chiesto === undefined;
                b.setAttribute('aria-pressed', String(chiesto === true));
                b.title = chiesto === undefined ? ''
                    : chiesto ? 'Già chiesto: clicca per riaccenderlo' : 'Segna come già chiesto';
            });
            blocco.classList.toggle('copione-spunti--aperto', mio);
            const mostra = blocco.querySelector('[data-spunti="mostra"]');
            const altroPromemoria = mio && norma(blocco.dataset.promemoria) !== ''
                && norma(blocco.dataset.promemoria) !== norma(aperto.promemoria);
            mostra.disabled = mio && daAggiungere === 0 && !altroPromemoria;
            mostra.textContent = !mio ? 'Mostra alla giocatrice'
                : daAggiungere ? 'Aggiungi al biglietto'
                : altroPromemoria ? 'Usa questo promemoria' : 'Sullo schermo';
            blocco.querySelector('[data-spunti="chiudi"]').hidden = !mio;
        });
    }

    async function leggi() {
        if (document.hidden) return;
        const indagini = new Set(Array.from(blocchi(), b => b.dataset.indagineId));
        await Promise.all(Array.from(indagini, async id => {
            const prima = comandi[id];
            try {
                const resp = await fetch(`/indagini/${id}/spunti`);
                if (!resp.ok) return;
                const dati = await resp.json();
                // Un comando partito nel frattempo ha una risposta più fresca
                if (comandi[id] === prima) stati[id] = dati.spunti;
            } catch (err) { /* rete assente: resta l'ultimo stato noto */ }
        }));
        disegna();
    }

    // I comandi si mettono in fila: due click ravvicinati partono entrambi
    function manda(blocco, dati) {
        const id = blocco.dataset.indagineId;
        comandi[id] = (comandi[id] || 0) + 1;
        code[id] = (code[id] || Promise.resolve()).then(() => esegui(blocco, id, dati));
    }

    async function esegui(blocco, id, dati) {
        const esito = blocco.querySelector('.copione-spunti__stato');
        esito.textContent = '';
        try {
            const resp = await fetch(`/indagini/${id}/spunti`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ nome: blocco.dataset.nome, ...dati })
            });
            const risposta = await resp.json().catch(() => ({}));
            if (resp.ok) stati[id] = risposta.spunti;
            else esito.textContent = risposta.error || 'Non riuscito: riprova.';
        } catch (err) {
            console.error('Errore:', err);
            esito.textContent = 'Errore di rete: riprova.';
        }
        disegna();
    }

    document.addEventListener('click', e => {
        const btn = e.target.closest('.copione-spunti button');
        const blocco = btn && btn.closest('.copione-spunti[data-indagine-id]');
        if (!blocco) return;
        if (btn.dataset.spunti === 'mostra') {
            manda(blocco, {
                azione: 'mostra',
                promemoria: blocco.dataset.promemoria,
                voci: Array.from(blocco.querySelectorAll('.copione-spunti__voce'), b => b.dataset.voce)
            });
        } else if (btn.dataset.spunti === 'chiudi') {
            manda(blocco, { azione: 'chiudi' });
        } else if (btn.classList.contains('copione-spunti__voce')) {
            manda(blocco, {
                azione: 'chiesto', voce: btn.dataset.voce,
                chiesto: btn.getAttribute('aria-pressed') !== 'true'
            });
        }
    });

    // Il cambio scena dal copione chiude il biglietto: ci si riallinea subito
    document.addEventListener('click', e => {
        if (e.target.closest('.btn-inline-scena')) setTimeout(leggi, 1500);
    });

    if (blocchi().length) {
        leggi();
        setInterval(leggi, 10000);
        document.addEventListener('visibilitychange', leggi);
    }
})();
