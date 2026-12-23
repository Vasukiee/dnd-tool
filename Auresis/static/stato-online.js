/* Sessione dal PC (sessione_locale.py): dice al master se gli indizi sbloccati
   sono già sulla lavagna online. */
(function () {
    'use strict';
    const box = document.getElementById('statoOnline');
    if (!box) return;

    function mostra(stato) {
        const n = stato.in_attesa;
        const attesa = n === 1 ? '1 indizio in attesa' : `${n} indizi in attesa`;
        const fuori = stato.online === false;
        box.classList.toggle('stato-online--fuori', fuori);
        box.classList.toggle('stato-online--attesa', !fuori && n > 0);
        box.textContent = fuori
            ? 'Lavagna online non raggiungibile: riprovo da solo' + (n ? ` (${attesa})` : '')
            : n ? `Invio alla lavagna online: ${attesa}` : 'Lavagna online aggiornata';
        const avviso = stato.avvisi[stato.avvisi.length - 1];
        if (avviso) box.textContent += `. ${avviso}`;
        box.hidden = stato.online === null;
    }

    async function leggi() {
        if (document.hidden) return;
        try {
            const resp = await fetch('/sessione-locale/stato');
            if (resp.ok) mostra(await resp.json());
        } catch (err) { /* programma chiuso: resta l'ultimo stato noto */ }
    }
    leggi();
    setInterval(leggi, 1000);

    // Pagine di modifica: si leggono soltanto (il server rifiuta comunque)
    if (document.getElementById('solaLettura')) {
        document.querySelectorAll('.main form :is(input, textarea, select, button)').forEach(el => {
            el.disabled = true;
        });
    }
    document.querySelectorAll('[data-visibility-toggle] button').forEach(el => {
        el.disabled = true;
        el.title = 'Stai conducendo dal PC: la visibilità si cambia sul sito online';
    });
})();
