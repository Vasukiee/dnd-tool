/* Editor del grafo di un'indagine. */
(function () {
    "use strict";
    const { crea, nomeTipo, titolo, urlImmagine, perId, MAX_IMMAGINE, immagineIncollata, campiScadenza } = window.Indagini;

    const radice = document.getElementById("editor");
    const indagineId = Number(radice.dataset.indagine);
    const pannello = document.getElementById("pannello");

    let grafo = JSON.parse(document.getElementById("dati").textContent);
    let selezionato = null;     // { tipo: "nodo" | "filo", id }

    const vista = new VistaGrafo(document.getElementById("tela"), {
        modificabile: true,
        testoVuoto: "Aggiungi il primo nodo con i pulsanti qui sopra.",
        suNodo: (id) => seleziona("nodo", id),
        suFilo: (id) => seleziona("filo", id),
        suSfondo: () => { chiudiMenu(); seleziona(null); },
        suSposta: (id, x, y) => {
            Object.assign(nodo(id), { x, y });
            salvaDopo(`/nodi/${id}`, { x, y });
            disegnaGrafo();
        },
        suCollega: chiediTipoCollegamento,
    });

    const nodo = (id) => grafo.nodi.find((n) => n.id === id);
    const combinazione = (id) => grafo.combinazioni.find((c) => c.id === id);

    function disegnaGrafo() {
        vista.disegna(grafo, { avvisi: grafo.avvisi, selezionato });
    }

    function seleziona(tipo, id) {
        selezionato = tipo ? { tipo, id } : null;
        disegnaGrafo();
        disegnaPannello();
    }

    function ricevi(g) {
        grafo = g;
        salva.sovrapponi((tipo, id) => (tipo === "nodi" ? nodo(id) : combinazione(id)));
        const esiste = selezionato && (selezionato.tipo === "nodo"
            ? nodo(selezionato.id) : g.collegamenti.some((c) => c.id === selezionato.id));
        if (!esiste) selezionato = null;
        disegnaGrafo();
    }

    const salva = new Salvataggio({
        spia: document.getElementById("salvataggio"), rileggi: `/${indagineId}/grafo`, ricevi, ridisegna: disegnaPannello,
    });
    const salvaDopo = (percorso, campi) => salva.salvaDopo(percorso, campi);
    const modifica = (metodo, percorso, corpo) => salva.modifica(metodo, percorso, corpo);

    /* ------------------------------------------------------------------
       Pannello
       ------------------------------------------------------------------ */

    function disegnaPannello() {
        const fuoco = pannello.contains(document.activeElement) ? document.activeElement.id : "";
        const scorrimento = pannello.scrollTop;
        let contenuto;
        if (!selezionato) contenuto = pannelloVuoto();
        else if (selezionato.tipo === "nodo") contenuto = pannelloNodo(nodo(selezionato.id));
        else contenuto = pannelloFilo(grafo.collegamenti.find((c) => c.id === selezionato.id));
        pannello.replaceChildren(...contenuto.filter(Boolean));
        pannello.scrollTop = scorrimento;
        if (fuoco && document.getElementById(fuoco)) document.getElementById(fuoco).focus();
    }

    function campo(etichetta, controllo) {
        return crea("div", { class: "form-field" }, crea("label", { for: controllo.id }, etichetta), controllo);
    }

    function scelta(id, opzioni, valore, suCambio) {
        const el = crea("select", { id, onchange: () => suCambio(el.value) },
            opzioni.map(([v, testo, disabilitata]) => crea("option", { value: String(v), disabled: disabilitata }, testo)));
        el.value = String(valore);
        return el;
    }

    function pannelloVuoto() {
        const nodi = perId(grafo.nodi);
        return [
            crea("h2", { class: "ind-sottotitolo" }, "Come funziona"),
            crea("p", { class: "ind-aiuto" }, "Clicca un nodo per modificarlo. Trascina il pallino di un nodo su un altro "
                + "per decidere cosa apre o cosa blocca. Un nodo che nessuno apre è disponibile dall'inizio."),
            grafo.avvisi.length ? crea("h2", { class: "ind-sottotitolo" }, "Da completare") : null,
            ...grafo.avvisi.map((a) => crea("button", {
                type: "button", class: "ind-avviso", onclick: () => seleziona("nodo", a.nodo_id),
            }, crea("strong", {}, titolo(nodi.get(a.nodo_id))), " ", a.testo)),
        ];
    }

    const ETICHETTE_TESTO = {
        prova: "Descrizione", quesito: "Contesto (facoltativo)", azione: "Cosa succede (lo vedi solo tu)", esito: "Testo dell'esito",
    };

    function pannelloNodo(n) {
        const cambia = (campi) => {
            Object.assign(n, campi);
            // n può essere di una versione precedente del grafo
            Object.assign(nodo(n.id), campi);
            salvaDopo(`/nodi/${n.id}`, campi);
            disegnaGrafo();
        };
        const inputTitolo = crea("input", {
            id: "nodo-titolo", type: "text", value: n.titolo, autocomplete: "off",
            placeholder: n.tipo === "quesito" ? "Come è stata uccisa la vittima?" : "",
            oninput: () => cambia({ titolo: inputTitolo.value }),
        });
        const inputTesto = crea("textarea", { id: "nodo-testo", value: n.testo, oninput: () => cambia({ testo: inputTesto.value }) });

        return [
            crea("h2", { class: "ind-sottotitolo" }, nomeTipo(n)),
            ...grafo.avvisi.filter((a) => a.nodo_id === n.id).map((a) => crea("p", { class: "ind-avviso" }, "⚠ " + a.testo)),
            campo(n.tipo === "quesito" ? "Domanda" : "Titolo", inputTitolo),
            campo(ETICHETTE_TESTO[n.tipo], inputTesto),
            n.tipo === "esito" ? campo("Che esito è", scelta("nodo-esito",
                [["ipotesi", "Ipotesi (tappa intermedia)"], ["soluzione", "Soluzione (finale)"]], n.esito_tipo,
                (v) => { cambia({ esito_tipo: v }); disegnaPannello(); })) : null,
            n.tipo === "azione" ? crea("label", { class: "ind-spunta" },
                crea("input", { type: "checkbox", id: "nodo-segreta", checked: Boolean(n.segreta), onchange: (e) => cambia({ segreta: e.target.checked }) }),
                "Segreta: in live non compare nemmeno il titolo, solo le conseguenze") : null,
            bloccoImmagine(n),
            ...(n.tipo === "quesito" ? bloccoCombinazioni(n)
                : [bloccoCollegamenti({ da_nodo: n.id }, n.id, "Quando si completa")]),
            bloccoIngressi(n),
            crea("button", { type: "button", class: "btn btn--danger ind-btn", onclick: () => eliminaNodo(n) }, "Elimina nodo"),
        ];
    }

    function bloccoImmagine(n) {
        const file = crea("input", {
            type: "file", id: "nodo-file", accept: "image/png,image/jpeg,image/webp,image/gif", class: "ind-nascosto",
            onchange: () => file.files[0] && caricaImmagine(n.id, file.files[0]),
        });
        const zona = crea("div", {
            class: "ind-immagine",
            ondragover: (e) => { e.preventDefault(); zona.classList.add("ind-immagine--sopra"); },
            ondragleave: () => zona.classList.remove("ind-immagine--sopra"),
            ondrop: (e) => {
                e.preventDefault();
                zona.classList.remove("ind-immagine--sopra");
                if (e.dataTransfer.files[0]) caricaImmagine(n.id, e.dataTransfer.files[0]);
            },
        },
        n.immagine_id ? crea("img", { src: urlImmagine(n.immagine_id), alt: "Immagine del nodo" }) : null,
        crea("p", { class: "ind-aiuto" }, "Incolla con Ctrl+V, trascina qui un file oppure"),
        crea("div", { class: "actions-row" },
            file, crea("label", { for: "nodo-file", class: "btn btn--ghost ind-btn" }, n.immagine_id ? "Cambia" : "Scegli file"),
            n.immagine_id ? crea("button", {
                type: "button", class: "btn btn--ghost ind-btn", onclick: () => modifica("DELETE", `/nodi/${n.id}/immagine`),
            }, "Togli") : null));
        return crea("div", { class: "form-field" }, crea("span", { class: "ind-etichetta" }, "Immagine"), zona);
    }

    function caricaImmagine(nodoId, file) {
        if (file.size > MAX_IMMAGINE) salva.segnala("L'immagine supera i 15 MB.", true);
        else modifica("PUT", `/nodi/${nodoId}/immagine`, file);
    }

    document.addEventListener("paste", (e) => {
        if (!selezionato || selezionato.tipo !== "nodo") return;
        const file = immagineIncollata(e);
        if (file) caricaImmagine(selezionato.id, file);
    });

    function bloccoCombinazioni(n) {
        const prove = grafo.nodi.filter((x) => x.tipo === "prova");
        return [
            campo("Spazi per le prove", scelta("nodo-spazi", [1, 2, 3, 4, 5, 6].map((v) => [v, v]), n.spazi,
                (v) => modifica("PATCH", `/nodi/${n.id}`, { spazi: Number(v) }))),
            campo("Tentativi (in live si vedono)", scelta("nodo-tentativi",
                [[0, "Illimitati"], ...[1, 2, 3, 4, 5, 6, 7, 8, 9].map((v) => [v, v])], n.tentativi,
                (v) => modifica("PATCH", `/nodi/${n.id}`, { tentativi: Number(v) }))),
            n.tentativi ? campo("Se finiscono, la strada si chiude e…", scelta("nodo-fallimento",
                [["", "non succede altro"], ...grafo.nodi.filter((x) => x.tipo === "azione").map((x) => [x.id, `avviene «${titolo(x)}»`])],
                n.fallimento_id || "", (v) => modifica("PATCH", `/nodi/${n.id}`, { fallimento_id: v ? Number(v) : null }))) : null,
            ...campiScadenza("nodo", n, grafo.nodi.filter((x) => x.tipo === "azione"), "Si chiude dopo quante azioni (lo vedi solo tu)",
                (campi) => modifica("PATCH", `/nodi/${n.id}`, campi)),
            n.scadenza ? crea("p", { class: "ind-aiuto" }, "Il conto parte quando il quesito si apre. È un'azione ogni risposta a «Cosa fate?».") : null,
            crea("h2", { class: "ind-sottotitolo" }, "Combinazioni valide"),
            prove.length ? null : crea("p", { class: "ind-aiuto" }, "Prima crea qualche prova: qui potrai sceglierle."),
            ...grafo.combinazioni.filter((c) => c.quesito_id === n.id).map((c, i) => schedaCombinazione(n, c, i, prove)),
            crea("button", {
                type: "button", id: "aggiungi-combinazione", class: "btn btn--ghost ind-btn",
                onclick: () => modifica("POST", `/nodi/${n.id}/combinazioni`),
            }, "+ Combinazione"),
        ];
    }

    function schedaCombinazione(n, c, indice, prove) {
        const righe = Math.max(n.spazi, c.prove.length);
        const selezioni = Array.from({ length: righe }, (_, i) => scelta(`comb-${c.id}-${i}`,
            [["", "— scegli una prova —"], ...prove.map((p) => [p.id, titolo(p), c.prove.includes(p.id) && c.prove[i] !== p.id])],
            c.prove[i] || "",
            () => modifica("PATCH", `/combinazioni/${c.id}`, {
                prove: selezioni.map((s) => Number(s.value)).filter(Boolean),
            })));
        selezioni.forEach((s, i) => s.setAttribute("aria-label", `Combinazione ${indice + 1}, prova ${i + 1}`));
        const testo = crea("textarea", {
            id: `comb-${c.id}-testo`, value: c.testo, placeholder: "Cosa si capisce unendo queste prove",
            oninput: () => {
                combinazione(c.id).testo = testo.value;
                salvaDopo(`/combinazioni/${c.id}`, { testo: testo.value });
            },
        });
        return crea("fieldset", { class: "ind-combinazione" },
            crea("legend", {}, `Combinazione ${indice + 1}`),
            crea("div", { class: "form-field ind-selezioni" }, selezioni),
            campo("Deduzione", testo),
            bloccoCollegamenti({ da_combinazione: c.id }, n.id, "Se il gruppo sceglie questa"),
            crea("button", {
                type: "button", class: "btn btn--danger ind-btn",
                onclick: () => elimina(`/combinazioni/${c.id}`, `Eliminare la combinazione ${indice + 1}?`),
            }, "Elimina combinazione"));
    }

    const TIPI_FILO = [["apre", "Apre"], ["blocca", "Blocca"]];

    function bloccoCollegamenti(origine, nodoOrigine, testa) {
        const [campoOrigine, idOrigine] = Object.entries(origine)[0];
        const prefisso = `${campoOrigine}-${idOrigine}`;
        const nodi = perId(grafo.nodi);
        const uscite = grafo.collegamenti.filter((c) => c[campoOrigine] === idOrigine);
        const liberi = grafo.nodi.filter((n) => n.id !== nodoOrigine && !uscite.some((c) => c.a_nodo === n.id));

        const nuovoTipo = scelta(prefisso + "-tipo", TIPI_FILO, "apre", () => {});
        const nuovoNodo = scelta(prefisso + "-nodo",
            [["", "— quale nodo —"], ...liberi.map((n) => [n.id, `${titolo(n)} (${nomeTipo(n).toLowerCase()})`])], "",
            (v) => v && modifica("POST", `/${indagineId}/collegamenti`, { ...origine, a_nodo: Number(v), tipo: nuovoTipo.value }));
        nuovoTipo.setAttribute("aria-label", "Tipo del nuovo collegamento");
        nuovoNodo.setAttribute("aria-label", "Nodo da collegare");

        return crea("div", { class: "form-field ind-collegamenti" },
            crea("span", { class: "ind-etichetta" }, testa),
            uscite.map((c) => {
                const tipo = scelta(`filo-${c.id}`, TIPI_FILO, c.tipo, (v) => modifica("PATCH", `/collegamenti/${c.id}`, { tipo: v }));
                tipo.setAttribute("aria-label", "Tipo di collegamento");
                return crea("div", { class: "ind-filo" }, tipo,
                    crea("button", { type: "button", class: "ind-link", onclick: () => seleziona("nodo", c.a_nodo) }, titolo(nodi.get(c.a_nodo))),
                    crea("button", {
                        type: "button", class: "ind-togli", "aria-label": "Togli il collegamento",
                        onclick: () => modifica("DELETE", `/collegamenti/${c.id}`),
                    }, "×"));
            }),
            liberi.length ? crea("div", { class: "ind-filo" }, nuovoTipo, nuovoNodo) : null);
    }

    function descriviOrigine(c) {
        const nodi = perId(grafo.nodi);
        if (c.da_nodo) return { id: c.da_nodo, testo: titolo(nodi.get(c.da_nodo)) };
        const comb = combinazione(c.da_combinazione);
        const indice = grafo.combinazioni.filter((x) => x.quesito_id === comb.quesito_id).indexOf(comb) + 1;
        return { id: comb.quesito_id, testo: `${titolo(nodi.get(comb.quesito_id))} (combinazione ${indice})` };
    }

    function bloccoIngressi(n) {
        const ingressi = grafo.collegamenti.filter((c) => c.a_nodo === n.id);
        if (!ingressi.length) return null;
        return crea("div", { class: "form-field ind-collegamenti" },
            crea("span", { class: "ind-etichetta" }, "Ci si arriva da"),
            ingressi.map((c) => {
                const origine = descriviOrigine(c);
                return crea("div", { class: "ind-filo" },
                    crea("span", { class: `ind-segno ind-segno--${c.tipo}` }, c.tipo === "apre" ? "aperto da" : "bloccato da"),
                    crea("button", { type: "button", class: "ind-link", onclick: () => seleziona("nodo", origine.id) }, origine.testo));
            }));
    }

    function pannelloFilo(c) {
        return [
            crea("h2", { class: "ind-sottotitolo" }, "Collegamento"),
            crea("p", {}, descriviOrigine(c).testo, " → ", titolo(nodo(c.a_nodo))),
            campo("Cosa fa", scelta("filo-tipo", TIPI_FILO, c.tipo, (v) => modifica("PATCH", `/collegamenti/${c.id}`, { tipo: v }))),
            crea("button", {
                type: "button", class: "btn btn--danger ind-btn", onclick: () => modifica("DELETE", `/collegamenti/${c.id}`),
            }, "Elimina collegamento"),
        ];
    }

    /* ------------------------------------------------------------------
       Azioni
       ------------------------------------------------------------------ */

    async function elimina(percorso, domanda) {
        if (!window.confirm(domanda)) return;
        try {
            await modifica("DELETE", percorso);
        } catch (e) {
            const quante = e.dati.mosse === 1 ? "una mossa già giocata" : `${e.dati.mosse} mosse già giocate`;
            salva.segnala("Salvato");
            if (window.confirm(`Attenzione: sparirebbe anche ${quante} nelle partite in corso. Eliminare lo stesso?`)) {
                await modifica("DELETE", percorso + "?conferma=1");
            }
        }
    }

    function eliminaNodo(n) {
        return elimina(`/nodi/${n.id}`, `Eliminare «${titolo(nodo(n.id))}» e i suoi collegamenti?`);
    }

    document.querySelectorAll("[data-aggiungi]").forEach((b) => b.addEventListener("click", async () => {
        const g = await modifica("POST", `/${indagineId}/nodi`, { tipo: b.dataset.aggiungi, ...vista.centroLibero() });
        if (!g) return;
        seleziona("nodo", g.id);
        document.getElementById("nodo-titolo").focus();
    }));

    let menu = null;

    function chiudiMenu() {
        if (menu) menu.remove();
        menu = null;
    }

    function chiediTipoCollegamento(origine, aNodo, punto) {
        chiudiMenu();
        const voce = (tipo, testo) => crea("button", {
            type: "button", class: "btn btn--ghost ind-btn",
            onclick: () => { chiudiMenu(); modifica("POST", `/${indagineId}/collegamenti`, { ...origine, a_nodo: aNodo, tipo }); },
        }, testo);
        menu = crea("div", { class: "ind-scelta", role: "dialog", "aria-label": "Tipo di collegamento" },
            voce("apre", "Lo apre"), voce("blocca", "Lo blocca"),
            crea("button", { type: "button", class: "ind-togli", "aria-label": "Annulla", onclick: chiudiMenu }, "×"));
        document.body.append(menu);
        menu.style.left = Math.min(punto.x, innerWidth - menu.offsetWidth - 8) + "px";
        menu.style.top = Math.min(punto.y, innerHeight - menu.offsetHeight - 8) + "px";
        menu.firstChild.focus();
    }

    document.addEventListener("keydown", (e) => { if (e.key === "Escape") chiudiMenu(); });
    document.addEventListener("pointerdown", (e) => { if (menu && !menu.contains(e.target)) chiudiMenu(); });
    document.getElementById("inquadra").addEventListener("click", () => vista.inquadra());

    disegnaGrafo();
    disegnaPannello();
    vista.inquadra();
})();
