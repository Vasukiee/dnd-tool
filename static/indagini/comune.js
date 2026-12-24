/* Funzioni condivise da editor e regia delle indagini. */
window.Indagini = (function () {
    "use strict";

    /* Chiama il server e ritorna il JSON. Se qualcosa va storto lancia un
       Error con un messaggio leggibile; e.codice e e.dati per i casi speciali. */
    async function api(metodo, percorso, corpo, opzioni) {
        const richiesta = { method: metodo, ...opzioni };
        if (corpo instanceof Blob) {
            richiesta.body = corpo;
        } else if (corpo !== undefined) {
            richiesta.body = JSON.stringify(corpo);
            richiesta.headers = { "Content-Type": "application/json" };
        }
        let risposta;
        try {
            risposta = await fetch("/indagini" + percorso, richiesta);
        } catch (_) {
            throw errore("Il Registro non risponde: controlla che sia ancora acceso.", 0, {});
        }
        const dati = await risposta.json().catch(() => ({}));
        if (!risposta.ok) {
            throw errore(dati.errore || "Qualcosa è andato storto.", risposta.status, dati);
        }
        return dati;
    }

    function errore(testo, codice, dati) {
        return Object.assign(new Error(testo), { codice, dati });
    }

    /* crea("button", { class: "btn", onclick: f }, "Testo", altroElemento)
       I testi diventano sempre nodi di testo, mai HTML. */
    function crea(tag, attributi, ...figli) {
        const el = document.createElement(tag);
        for (const [nome, valore] of Object.entries(attributi || {})) {
            if (valore === null || valore === undefined || valore === false) continue;
            if (nome.startsWith("on")) el.addEventListener(nome.slice(2), valore);
            else if (nome === "value" || nome === "checked" || nome === "draggable") el[nome] = valore;
            else el.setAttribute(nome, valore === true ? "" : valore);
        }
        el.append(...figli.flat().filter((f) => f !== null && f !== undefined && f !== false));
        return el;
    }

    const NOMI_TIPO = { prova: "Prova", quesito: "Quesito", azione: "Azione", esito: "Esito" };

    function nomeTipo(nodo) {
        if (nodo.tipo !== "esito") return NOMI_TIPO[nodo.tipo];
        return nodo.esito_tipo === "soluzione" ? "Soluzione" : "Ipotesi";
    }

    function titolo(nodo) {
        return nodo.titolo.trim() || "Senza titolo";
    }

    function urlImmagine(id) {
        return "/indagini/immagini/" + id;
    }

    function perId(lista) {
        return new Map(lista.map((x) => [x.id, x]));
    }

    const MAX_IMMAGINE = 15 * 1024 * 1024;

    /* L'immagine di un evento "paste", o null. Copiando da un documento
       arrivano testo e immagine insieme: in un campo vince il testo. */
    function immagineIncollata(e) {
        const file = [...e.clipboardData.files].find((f) => f.type.startsWith("image/"));
        const inCampo = e.target.matches && e.target.matches("input, textarea");
        if (!file || (inCampo && e.clipboardData.getData("text/plain"))) return null;
        e.preventDefault();
        return file;
    }

    /* Il segnaposto di una prova: la sua immagine, o l'iniziale */
    function figurina(n) {
        return n.immagine_id
            ? crea("img", { src: urlImmagine(n.immagine_id), alt: "", draggable: false })
            : crea("span", { class: "ind-senza-img", "aria-hidden": "true" }, titolo(n).slice(0, 1).toUpperCase());
    }

    /* I due campi di ciò che sparisce col tempo: dopo quante azioni e cosa succede.
       voce: quesito o oggetto; azioni: i nodi tra cui scegliere; suCambio(campi) */
    function campiScadenza(prefisso, voce, azioni, testo, suCambio) {
        const quante = crea("input", {
            type: "number", id: prefisso + "-scadenza", min: "1", max: "99", placeholder: "mai", value: voce.scadenza || "",
            onchange: () => suCambio({ scadenza: Math.min(99, Math.max(0, Math.trunc(quante.valueAsNumber) || 0)) }),
        });
        const cosa = crea("select", { id: prefisso + "-scadenza-id", onchange: () => suCambio({ scadenza_id: cosa.value ? Number(cosa.value) : null }) },
            crea("option", { value: "" }, "non succede altro"), azioni.map((a) => crea("option", { value: String(a.id) }, `avviene «${titolo(a)}»`)));
        cosa.value = String(voce.scadenza_id || "");
        const campo = (etichetta, el) => crea("div", { class: "form-field" }, crea("label", { for: el.id }, etichetta), el);
        return [campo(testo, quante), voce.scadenza ? campo("Quando succede…", cosa) : null];
    }

    return { campiScadenza, api, crea, nomeTipo, titolo, urlImmagine, perId, MAX_IMMAGINE, immagineIncollata, figurina };
})();
