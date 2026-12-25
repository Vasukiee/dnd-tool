/* Editor dei fascicoli. Censura e anteprima le calcola il server (fascicoli.py):
   qui non c'è una seconda versione delle regole che possa sbagliarsi. */
(function () {
    "use strict";
    const modulo = document.getElementById("rit-modulo");
    const riquadro = document.getElementById("anteprima"), stato = document.getElementById("stato");
    const campoFoto = modulo.elements.foto, togliFoto = modulo.elements.togli_foto;
    const testi = ["nome", "classe", "descrizione_breve", "didascalia", "fascicolo"].map((n) => modulo.elements[n]);
    let campo = modulo.elements.fascicolo;      // l'ultimo in cui si è scritto
    let vista = "giocatrice", viste = {}, foto = modulo.dataset.foto, daSalvare = false, inCorso = false, turno = 0, timer = null;

    function segnala(testo, errore) {
        stato.textContent = testo;
        stato.classList.toggle("editor-save-stato--err", Boolean(errore));
    }

    /* La risposta come oggetto; se qualcosa va storto lancia un messaggio leggibile */
    async function chiedi(indirizzo, opzioni) {
        let r, dati;
        try {
            r = await fetch(indirizzo, { method: "POST", ...opzioni });
            dati = await r.json();
        } catch (_) {
            throw new Error("L'app non risponde: controlla che sia ancora aperta. Il testo è ancora qui.");
        }
        if (!r.ok) throw new Error(dati.errore || "Qualcosa è andato storto.");
        return dati;
    }
    const json = (corpo) => ({ headers: { "Content-Type": "application/json" }, body: JSON.stringify(corpo) });

    // --- anteprima ---

    function disegna() {
        riquadro.innerHTML = viste[vista] || "";
        const img = riquadro.querySelector("[data-foto]");
        if (img) img.src = foto;
        document.getElementById("nascosto").hidden = vista !== "giocatrice" || modulo.elements.visibile_giocatrice.checked;
    }

    async function aggiorna() {
        const mio = ++turno;
        const corpo = { id: modulo.dataset.id, evento_id: modulo.elements.evento_id.value, con_foto: Boolean(foto && !togliFoto.checked) };
        testi.forEach((t) => { corpo[t.name] = t.value; });
        try {
            const risposta = await chiedi(modulo.dataset.anteprima, json(corpo));
            if (mio !== turno) return;
            viste = risposta;
            disegna();
            if (stato.dataset.anteprima) { segnala(""); delete stato.dataset.anteprima; }
        } catch (e) {
            if (mio !== turno) return;
            segnala(e.message, true);
            stato.dataset.anteprima = "1";
        }
    }

    function cambiato() {
        daSalvare = true;
        clearTimeout(timer);
        timer = setTimeout(aggiorna, 200);
    }

    // --- scrittura ---

    /* Passa dal browser, così Ctrl+Z annulla anche i pulsanti */
    function scrivi(da, a, testo, selDa, selA) {
        campo.focus();
        campo.setSelectionRange(da, a);
        const fatto = testo ? document.execCommand("insertText", false, testo) : da === a || document.execCommand("delete");
        if (!fatto) campo.setRangeText(testo, da, a);
        campo.setSelectionRange(selDa, selA);
        cambiato();
    }

    async function censura() {
        const qui = campo, prima = qui.value, da = qui.selectionStart, a = qui.selectionEnd;
        try {
            const { pezzi } = await chiedi(modulo.dataset.censura, json({
                prima: prima.slice(0, da), scelta: prima.slice(da, a), dopo: prima.slice(a),
            }));
            if (inCorso || qui.value !== prima) return;        // nel frattempo si è scritto altro
            const dopo = pezzi.join("");
            if (dopo === prima) return segnala("Seleziona prima il testo da coprire.");
            if (qui.maxLength > 0 && dopo.length > qui.maxLength) return segnala("Il campo è troppo lungo per aggiungere la censura.", true);
            // si riscrive solo la parte cambiata
            let i = 0, f = 0;
            while (i < prima.length && prima[i] === dopo[i]) i++;
            while (f < Math.min(prima.length, dopo.length) - i && prima[prima.length - 1 - f] === dopo[dopo.length - 1 - f]) f++;
            campo = qui;
            segnala("");
            scrivi(i, prima.length - f, dopo.slice(i, dopo.length - f), pezzi[0].length, pezzi[0].length + pezzi[1].length);
        } catch (e) {
            segnala(e.message, true);
        }
    }

    function attorno(segno) {
        const da = campo.selectionStart, a = campo.selectionEnd, scelto = campo.value.slice(da, a) || "testo";
        scrivi(da, a, segno + scelto + segno, da + segno.length, da + segno.length + scelto.length);
    }

    function aInizioRiga(segno) {
        campo = modulo.elements.fascicolo;
        const v = campo.value, da = v.lastIndexOf("\n", campo.selectionStart - 1) + 1;
        const nuovo = v.slice(da, campo.selectionEnd).split("\n").map((r) => segno + r).join("\n");
        scrivi(da, campo.selectionEnd, nuovo, da + nuovo.length, da + nuovo.length);
    }

    function blocco(testo) {
        campo = modulo.elements.fascicolo;
        const qui = campo.selectionEnd, prima = campo.value.slice(0, qui);
        const nuovo = (!prima || prima.endsWith("\n\n") ? "" : prima.endsWith("\n") ? "\n" : "\n\n") + testo + "\n";
        scrivi(qui, qui, nuovo, qui + nuovo.length, qui + nuovo.length);
    }

    // --- foto ---

    function scegliFoto() {
        const file = campoFoto.files[0];
        if (foto.startsWith("blob:")) URL.revokeObjectURL(foto);
        foto = file ? URL.createObjectURL(file) : modulo.dataset.foto;
        togliFoto.checked = false;
        document.getElementById("togli-foto").hidden = !modulo.dataset.foto || Boolean(file);
        cambiato();
    }

    document.addEventListener("paste", (e) => {
        const file = [...e.clipboardData.files].find((f) => f.type.startsWith("image/"));
        // Da Word o dal web arriva spesso testo con un'immagine di contorno: vince il testo
        if (inCorso || !file || e.clipboardData.types.includes("text/plain")) return;
        e.preventDefault();
        const scatola = new DataTransfer();
        scatola.items.add(file);
        campoFoto.files = scatola.files;
        scegliFoto();
    });

    // --- collegamenti ---

    testi.forEach((t) => t.addEventListener("focus", () => { campo = t; }));
    modulo.addEventListener("input", (e) => { if (e.target.id !== "sezioni" && e.target !== campoFoto) cambiato(); });
    campoFoto.addEventListener("change", scegliFoto);

    modulo.querySelector("[role=toolbar]").addEventListener("mousedown", (e) => {
        if (e.target.closest("button")) e.preventDefault();     // la selezione resta nel testo
    });
    modulo.querySelector("[role=toolbar]").addEventListener("click", (e) => {
        const b = e.target.closest("button");
        if (!b) return;
        if (b.dataset.fai) censura();
        else if (b.dataset.attorno) { campo = modulo.elements.fascicolo; attorno(b.dataset.attorno); }
        else if (b.dataset.riga) aInizioRiga(b.dataset.riga);
        else blocco(b.dataset.blocco);
    });
    document.getElementById("sezioni").addEventListener("change", (e) => {
        if (e.target.value) blocco("## " + e.target.value);
        e.target.value = "";
    });
    // A menu chiuso le frecce sceglierebbero subito la prima voce: lo si apre
    document.getElementById("sezioni").addEventListener("keydown", (e) => {
        if (e.ctrlKey || e.metaKey || ["Tab", "Shift", "Escape"].includes(e.key)) return;
        e.preventDefault();
        e.target.showPicker();
    });

    document.querySelectorAll("[data-vista]").forEach((b) => b.addEventListener("click", () => {
        vista = b.dataset.vista;
        document.querySelectorAll("[data-vista]").forEach((x) => {
            x.setAttribute("aria-pressed", x === b);
            x.classList.toggle("btn--ghost", x !== b);
        });
        disegna();
    }));

    document.addEventListener("keydown", (e) => {
        if (!(e.ctrlKey || e.metaKey) || e.altKey || e.shiftKey) return;
        const tasto = e.key.toLowerCase();
        if (tasto === "s") { e.preventDefault(); modulo.requestSubmit(); return; }
        if (!testi.includes(document.activeElement)) return;
        if (tasto === "m") { e.preventDefault(); censura(); }
        if ((tasto === "b" || tasto === "i") && campo.name === "fascicolo") { e.preventDefault(); attorno(tasto === "b" ? "**" : "*"); }
    });

    modulo.addEventListener("submit", async (e) => {
        e.preventDefault();
        if (inCorso) return;
        const corpo = new FormData(modulo);
        // Fino alla risposta non si scrive: quel testo non sarebbe nel salvataggio. Dopo
        // un salvataggio riuscito resta così finché la pagina cambia, o si salverebbe due volte
        inCorso = modulo.inert = true;
        segnala("Salvataggio…");
        try {
            const { vai } = await chiedi(location.pathname, { body: corpo });
            daSalvare = false;
            location.href = vai;
        } catch (errore) {
            segnala(errore.message, true);
            inCorso = modulo.inert = false;
            campo.focus();
        }
    });
    window.addEventListener("beforeunload", (e) => { if (daSalvare) e.preventDefault(); });

    aggiorna();
})();
