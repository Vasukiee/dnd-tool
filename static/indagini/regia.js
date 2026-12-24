/* Regia: la Master gioca l'indagine per il gruppo. Lo stato arriva sempre
   intero dal server dopo ogni mossa; qui si tiene solo cosa è selezionato. */
(function () {
    "use strict";
    const { api, crea, nomeTipo, titolo, urlImmagine, perId, figurina } = window.Indagini;
    const OGNI = 600;   // millisecondi tra due letture dello stato

    const partitaId = Number(document.getElementById("regia").dataset.partita);
    const pannello = document.getElementById("pannello");
    const archivio = document.getElementById("archivio");
    const areaQuesito = document.getElementById("quesito");
    const messaggio = document.getElementById("messaggio");
    const btnAnnulla = document.getElementById("annulla");

    let s = JSON.parse(document.getElementById("dati").textContent);
    let nodi = perId(s.nodi);
    let nodoScelto = null;
    let quesitoScelto = null;
    let provaInMano = null;     // scelta con un clic, in attesa dello spazio
    let responso = null;        // { regge, titolo, testo } dell'ultima conferma
    let esameVisto = s.live.esame;      // per portare in vista il pannello quando si apre un oggetto
    let rispostaLibera = "";
    let spariti = new Set(s.scaduti);   // per avvisare quando qualcosa sparisce
    let occupata = false, invii = 0;
    let trascina = false;       // una prova è in mano: ridisegnare la farebbe cadere
    let ultimo = "";            // ultimo stato disegnato dopo una lettura
    let scenaScelta = s.live.scena_id;
    let notaVista = s.live.nota ? s.live.nota.n : 0;

    const vista = new VistaGrafo(document.getElementById("tela"), {
        modificabile: false,
        testoVuoto: "Questa indagine è ancora vuota: aggiungi i nodi dall'editor.",
        suNodo: scegliNodo,
        suSfondo: () => scegliNodo(null),
    });

    const sceltaScena = document.getElementById("scelta-scena");
    const palco = new Palco(document.getElementById("palco"), () => disegnaEtichette());
    const etichette = crea("div", { class: "palco__etichette" });
    document.getElementById("palco").append(etichette);

    function scegliNodo(id) {
        nodoScelto = id;
        if (id && s.piazzamenti[id]) quesitoScelto = id;
        disegna();
    }

    /* Una richiesta alla volta: un doppio clic non fa due mosse */
    async function chiama(azione, corpo) {
        if (occupata) return null;
        occupata = true;
        invii++;
        segnala("");
        try {
            s = await api("POST", `/partite/${partitaId}/${azione}`, corpo || {});
            return s;
        } catch (e) {
            segnala(e.message);
            if (e.codice === 409 || e.codice === 404) {
                s = await api("GET", `/partite/${partitaId}/stato`).catch(() => s);
            }
            return null;
        } finally {
            occupata = false;
            nodi = perId(s.nodi);
            disegna();
        }
    }

    function segnala(testo) {
        messaggio.textContent = testo;
        messaggio.classList.toggle("ind-salvataggio--errore", Boolean(testo));
    }

    /* Le mosse si possono fare anche dalla live: qui si vedono poco dopo */
    let scollegata = false;
    async function ascolta() {
        const allInizio = invii;
        try {
            const nuovo = await api("GET", `/partite/${partitaId}/stato`);
            if (scollegata) segnala("");
            scollegata = false;
            if (!occupata && !trascina && invii === allInizio) {
                const testo = JSON.stringify(nuovo);
                if (testo !== ultimo) {
                    ultimo = testo;
                    s = nuovo;
                    nodi = perId(s.nodi);
                    disegna();
                }
                const nota = s.live.nota;
                if (nota && nota.n !== notaVista) {
                    notaVista = nota.n;
                    segnala("Dalla live: " + nota.testo);
                }
            }
        } catch (e) {
            scollegata = true;
            segnala(e.message);
        }
        setTimeout(ascolta, OGNI);
    }

    function mossa(tipo, nodoId, extra) {
        responso = null;
        return chiama("mossa", { tipo, nodo_id: nodoId, ...extra });
    }

    /* --- disegno --- */

    function disegna() {
        if (nodoScelto && !nodi.has(nodoScelto)) nodoScelto = null;
        const aperti = Object.keys(s.piazzamenti).map(Number);
        if (!aperti.includes(quesitoScelto)) quesitoScelto = aperti[0] || null;
        const appena = s.scaduti.filter((id) => !spariti.has(id));
        spariti = new Set(s.scaduti);
        if (appena.length) segnala("È sparito: " + appena.map((id) => nomeOggetto(oggetti().find((o) => o.id === id))).join(", "));
        if (s.live.esame !== esameVisto) {
            esameVisto = s.live.esame;
            rispostaLibera = "";
            if (esameVisto) nodoScelto = null;
        }
        if (provaInMano && s.stati[provaInMano] !== "completato") provaInMano = null;

        const fuoco = document.activeElement && document.activeElement.id;
        vista.disegna(s, {
            stati: s.stati, risolti: s.risolti, fili: s.fili, vicoli: s.vicoli, rimasti: s.rimasti, restano: s.restano.quesiti,
            selezionato: nodoScelto && { tipo: "nodo", id: nodoScelto },
        });
        disegnaScena();
        disegnaInOnda();
        btnAnnulla.disabled = !s.ultima_mossa;
        btnAnnulla.textContent = s.ultima_mossa ? `↶ Annulla «${s.ultima_mossa.testo}»` : "↶ Niente da annullare";
        disegnaArchivio();
        disegnaQuesito(aperti);
        const oggetto = oggetti().find((o) => o.id === s.live.esame);
        pannello.replaceChildren(...(nodoScelto ? pannelloNodo(nodi.get(nodoScelto)) : oggetto ? pannelloEsame(oggetto) : pannelloVuoto()).flat().filter(Boolean));
        const daRimettere = fuoco && document.getElementById(fuoco);
        if (daRimettere && daRimettere !== document.activeElement) daRimettere.focus({ preventScroll: true });
    }

    /* --- scena e live --- */

    const scenaVista = () => s.scene.find((x) => x.id === scenaScelta) || s.scene[0] || null;

    function disegnaScena() {
        const scena = scenaVista();
        document.getElementById("scena-regia").hidden = !scena;
        document.getElementById("corpo").classList.toggle("ind-corpo--senza-scene", !scena);
        if (!scena) return;
        scenaScelta = scena.id;
        const chiave = JSON.stringify(s.scene.map((x) => [x.id, x.nome]));
        if (sceltaScena.dataset.chiave !== chiave) {
            sceltaScena.dataset.chiave = chiave;
            sceltaScena.replaceChildren(...s.scene.map((x) => crea("option", { value: String(x.id) }, x.nome)));
        }
        sceltaScena.value = String(scena.id);
        palco.disegna(scena, (o) => (o.presente ? "" : "palco__oggetto--assente"));
        disegnaEtichette();
    }

    const oggetti = () => s.scene.flatMap((x) => x.oggetti);
    const nomeOggetto = (o) => o.nome.trim() || nodiDi(o).map((n) => titolo(nodi.get(n))).join(", ") || "Oggetto senza nome";
    const quanteAzioni = (n) => (n === 1 ? "ancora 1 azione" : `ancora ${n} azioni`);
    const nodiDi = (o) => o.esami.filter((e) => e.nodo_id).map((e) => e.nodo_id);

    /* Lo stato più utile tra ciò che l'oggetto può dare */
    function statoOggetto(o) {
        const stati = nodiDi(o).map((n) => s.stati[n]);
        return ["aperto", "nascosto", "bloccato", "completato"].find((x) => stati.includes(x));
    }

    /* Cosa nasconde ogni oggetto: solo qui, mai in live */
    function disegnaEtichette() {
        const scena = scenaVista();
        if (!scena) return;
        const r = palco.el.getBoundingClientRect(), t = etichette.parentElement.getBoundingClientRect();
        Object.assign(etichette.style, {
            left: r.left - t.left + "px", top: r.top - t.top + "px", width: r.width + "px", height: r.height + "px",
        });
        const limita = (v) => Math.min(0.84, Math.max(0.16, v)) * 100 + "%";
        etichette.replaceChildren(...scena.oggetti.filter((o) => nodiDi(o).length || o.scadenza).map((o) => crea("span", {
            class: `palco__etichetta palco__etichetta--${s.scaduti.includes(o.id) ? "bloccato" : statoOggetto(o)}`, style: `left:${limita(o.x)};top:${limita(o.y)}`,
        }, (nodiDi(o).map((n) => titolo(nodi.get(n))).join(", ") || nomeOggetto(o))
            + (o.id in s.restano.oggetti ? ` ⏳${s.restano.oggetti[o.id]}` : "")
            + (s.scaduti.includes(o.id) ? " (sparito)" : o.presente ? "" : " (non si vede)"))));
    }

    function disegnaInOnda() {
        const l = s.live, scena = scenaVista();
        const inOnda = (vista) => l.vista === vista && (vista !== "scena" || (scena && l.scena_id === scena.id));
        const pulsante = (vista, testo) => crea("button", {
            type: "button", id: "vista-" + vista, class: "btn btn--ghost ind-btn", "aria-pressed": String(inOnda(vista)),
            disabled: vista === "scena" && !scena,
            onclick: () => chiama("live", { vista, scena_id: vista === "scena" ? scena.id : null }),
        }, testo);
        document.getElementById("in-onda").replaceChildren(...[
            // Il posto resta occupato anche senza schede: se i pulsanti si spostassero,
            // il secondo colpo di un doppio clic cadrebbe su quello accanto
            crea("button", {
                type: "button", id: "chiudi-scheda", class: "btn ind-btn" + (l.schede ? "" : " ind-btn--assente"), disabled: !l.schede,
                onclick: () => chiama("live", { chiudi: true }),
            }, l.schede > 1 ? `Scheda successiva (${l.schede - 1})` : "Chiudi scheda"),
            crea("span", {}, "In live:"), pulsante("scena", "Scena"), pulsante("tabellone", "Tabellone"), pulsante("sipario", "Sipario"),
            s.partita.attiva ? null : crea("button", {
                type: "button", class: "btn ind-btn", title: "La live sta seguendo un'altra partita", onclick: () => chiama("attiva"),
            }, "Porta in live questa partita"),
            crea("button", {
                type: "button", id: "apri-live", class: "btn btn--ghost ind-btn",
                title: "Condividi su Discord questa finestra, e lasciala almeno in parte visibile: se è tutta coperta lo stream può bloccarsi",
                onclick: () => window.open("/indagini/live", "live", "popup,width=1280,height=720"),
            }, "Apri la live ↗"),
        ].filter(Boolean));
        const altra = l.vista === "scena" && scena && l.scena_id !== scena.id && s.scene.find((x) => x.id === l.scena_id);
        document.getElementById("scena-in-onda").textContent = altra ? `In live c'è «${altra.nome}»`
            : l.vista === "scena" ? "In live" : "Non è in live";
    }

    sceltaScena.addEventListener("change", () => {
        scenaScelta = Number(sceltaScena.value);
        // Con una scena già in onda, cambiarla qui la cambia anche in live. Con
        // tabellone o sipario no: si può preparare la prossima senza toglierli.
        if (s.live.vista === "scena") chiama("live", { vista: "scena", scena_id: scenaScelta });
        else disegna();
    });
    palco.el.addEventListener("click", (e) => {
        responso = null;
        chiama("clic", { oggetti: palco.sotto(e) });
    });

    function disegnaArchivio() {
        const raccolte = s.nodi.filter((n) => n.tipo === "prova" && s.stati[n.id] === "completato");
        const riga = s.piazzamenti[quesitoScelto] || [];
        archivio.replaceChildren(...raccolte.map((n) => crea("button", {
            type: "button", id: `prova-${n.id}`, draggable: true,
            class: "ind-prova" + (provaInMano === n.id ? " ind-prova--in-mano" : "") + (riga.includes(n.id) ? " ind-prova--piazzata" : ""),
            "aria-pressed": String(provaInMano === n.id),
            onclick: () => { provaInMano = provaInMano === n.id ? null : n.id; disegna(); },
            ondragstart: (e) => { e.dataTransfer.setData("text/plain", String(n.id)); e.dataTransfer.effectAllowed = "move"; trascina = true; },
            ondragend: () => { trascina = false; },
        }, figurina(n), crea("span", {}, titolo(n)))));
        if (!raccolte.length) archivio.append(crea("p", { class: "ind-aiuto" }, "Ancora nessuna prova raccolta."));
    }

    function disegnaQuesito(aperti) {
        const figli = [crea("h2", { class: "ind-sottotitolo" }, "Quesito")];
        if (responso) {
            figli.push(crea("div", { class: `ind-responso ind-responso--${responso.regge ? "si" : "no"}`, role: "status" },
                crea("strong", {}, responso.titolo), responso.testo ? crea("p", {}, responso.testo) : null,
                crea("button", { type: "button", class: "ind-togli", "aria-label": "Chiudi", onclick: () => { responso = null; disegna(); } }, "×")));
        }
        if (!quesitoScelto) {
            figli.push(crea("p", { class: "ind-aiuto" }, "Nessun quesito aperto in questo momento."));
        } else {
            const riga = s.piazzamenti[quesitoScelto], rimasti = s.rimasti[quesitoScelto];
            if (aperti.length > 1) {
                figli.push(crea("div", { class: "ind-schede", role: "group", "aria-label": "Quesiti aperti" }, aperti.map((id) => crea("button", {
                    type: "button", id: `scheda-${id}`, "aria-pressed": String(id === quesitoScelto),
                    class: "ind-scheda" + (id === quesitoScelto ? " ind-scheda--attiva" : ""),
                    onclick: () => { quesitoScelto = id; responso = null; disegna(); },
                }, titolo(nodi.get(id))))));
            } else {
                figli.push(crea("p", { class: "ind-domanda" }, titolo(nodi.get(quesitoScelto))));
            }
            if (rimasti) figli.push(crea("p", { class: "ind-aiuto ind-rimasti" }, rimasti === 1 ? "Ultimo tentativo." : `Tentativi rimasti: ${rimasti}.`));
            figli.push(crea("div", { class: "ind-spazi" },
                riga.map((p, i) => spazio(p, i)),
                crea("button", {
                    type: "button", id: "conferma", class: "btn ind-btn", disabled: riga.includes(null), onclick: conferma,
                }, "Conferma"),
                crea("button", {
                    type: "button", id: "fuoco", class: "btn btn--ghost ind-btn", "aria-pressed": String(s.live.fuoco === quesitoScelto),
                    title: "In live si vede il riquadro delle prove di questo quesito, con l'archivio accanto",
                    onclick: () => chiama("live", { fuoco: s.live.fuoco === quesitoScelto ? null : quesitoScelto }),
                }, s.live.fuoco === quesitoScelto ? "Allontana in live" : "Inquadra in live")));
        }
        areaQuesito.replaceChildren(...figli);
    }

    function piazza(indice, provaId) {
        provaInMano = null;
        responso = null;
        return chiama("piazza", { quesito_id: quesitoScelto, spazio: indice, prova_id: provaId });
    }

    function spazio(provaId, indice) {
        const n = provaId && nodi.get(provaId);
        const el = crea("button", {
            type: "button", id: `spazio-${indice}`, class: "ind-spazio" + (n ? " ind-spazio--pieno" : ""),
            "aria-label": n ? `Spazio ${indice + 1}: ${titolo(n)}` : `Spazio ${indice + 1}, vuoto`,
            title: n ? "Clicca per togliere la prova" : "Trascina qui una prova, o sceglila e clicca qui",
            onclick: () => {
                if (provaInMano) piazza(indice, provaInMano);
                else if (n) piazza(indice, null);
            },
            ondragover: (e) => { e.preventDefault(); el.classList.add("ind-spazio--sopra"); },
            ondragleave: () => el.classList.remove("ind-spazio--sopra"),
            ondrop: (e) => {
                e.preventDefault();
                el.classList.remove("ind-spazio--sopra");
                trascina = false;
                const id = Number(e.dataTransfer.getData("text/plain"));
                if (nodi.has(id)) piazza(indice, id);
            },
        }, n ? [figurina(n), crea("span", {}, titolo(n))] : "+");
        return el;
    }

    async function conferma() {
        const quesito = quesitoScelto, domanda = titolo(nodi.get(quesito));
        responso = null;
        const r = await chiama("conferma", { quesito_id: quesitoScelto });
        if (!r) return;
        responso = r.esito === "regge"
            ? { regge: true, titolo: `Regge: ${domanda}`, testo: r.deduzione }
            : { regge: false, titolo: "Non regge", testo: r.stati[quesito] === "bloccato" ? `Tentativi finiti: «${domanda}» si chiude.` : "" };
        disegna();
    }

    /* --- pannello --- */

    /* Ciò che sta per sparire, dal più urgente. Il gruppo non lo sa. */
    function tempo() {
        const righe = [
            ...oggetti().filter((o) => o.id in s.restano.oggetti).map((o) => [nomeOggetto(o), s.restano.oggetti[o.id], null]),
            ...Object.entries(s.restano.quesiti).map(([id, n]) => [titolo(nodi.get(Number(id))), n, Number(id)]),
        ].sort((a, b) => a[1] - b[1]);
        if (!righe.length) return [];
        return [crea("h2", { class: "ind-sottotitolo" }, "Stanno per sparire"), ...righe.map(([nome, n, id]) => crea("div", { class: "ind-filo" },
            id ? crea("button", { type: "button", class: "ind-link", onclick: () => scegliNodo(id) }, nome) : crea("span", { class: "ind-voce-tempo" }, nome),
            crea("span", { class: "tag" + (n <= 2 ? " tag--main" : "") }, "⏳ " + quanteAzioni(n))))];
    }

    function pannelloVuoto() {
        const elenco = (tipo, testa, verbo) => {
            const voci = s.nodi.filter((n) => n.tipo === tipo && s.stati[n.id] === "aperto");
            if (!voci.length) return [];
            return [crea("h2", { class: "ind-sottotitolo" }, testa), ...voci.map((n) => crea("div", { class: "ind-filo" },
                crea("button", { type: "button", class: "ind-link", onclick: () => scegliNodo(n.id) }, titolo(n)),
                crea("button", { type: "button", class: "btn btn--ghost ind-btn", "aria-label": `${verbo}: ${titolo(n)}`, onclick: () => mossa("completa", n.id) }, verbo)))];
        };
        const voci = [...tempo(), ...elenco("prova", "Prove da trovare", "Raccogli"), ...elenco("azione", "Azioni possibili", "È successo")];
        return voci.length ? voci : [crea("p", { class: "ind-aiuto" }, "Clicca un nodo del grafo per vederne i dettagli.")];
    }

    /* L'oggetto aperto: cosa il gruppo può scoprire, e se ha chiesto la cosa giusta */
    function pannelloEsame(o) {
        const risposta = crea("textarea", {
            id: "risposta-libera", value: rispostaLibera, placeholder: "Una risposta sul momento, se serve",
            "aria-label": "Risposta sul momento", oninput: () => { rispostaLibera = risposta.value; },
        });
        const rispondi = (testo) => { rispostaLibera = ""; chiama("rispondi", testo ? { testo } : {}); };
        return [
            crea("h2", { class: "ind-sottotitolo" }, "Stanno esaminando"),
            crea("h3", { class: "ind-nome" }, o.nome.trim() || "Oggetto senza nome"),
            o.id in s.restano.oggetti ? crea("p", { class: "ind-avviso" }, `⏳ Prima che sparisca: ${quanteAzioni(s.restano.oggetti[o.id])}.`) : null,
            crea("img", { class: "ind-grande ind-grande--ridotta", src: urlImmagine(o.immagine_id), alt: "" }),
            o.descrizione ? crea("p", { class: "ind-testo" }, o.descrizione) : null,
            crea("h2", { class: "ind-sottotitolo" }, "Cosa dicono di fare?"),
            ...o.esami.map(schedaEsame),
            crea("div", { class: "ind-combinazione" },
                crea("strong", {}, o.esami.length ? "Altro, o il posto sbagliato" : "Qui non c'è nulla da scoprire"),
                crea("button", { type: "button", id: "niente", class: "btn btn--ghost ind-btn", onclick: () => rispondi() }, "Niente di utile"),
                crea("div", { class: "form-field" }, risposta),
                crea("button", {
                    type: "button", id: "rispondi", class: "btn btn--ghost ind-btn", onclick: () => rispondi(risposta.value.trim()),
                }, "Rispondi così")),
        ];
    }

    const PERCHE_NO = { nascosto: "non ancora disponibile", bloccato: "bloccata", completato: "già ottenuta ✓" };

    function schedaEsame(e) {
        const n = e.nodo_id && nodi.get(e.nodo_id), stato = n && s.stati[n.id];
        return crea("div", { class: "ind-combinazione" },
            crea("strong", {}, e.richiesta.trim() || "Lo esaminano"),
            e.nota ? crea("p", { class: "ind-testo ind-nota" }, e.nota) : null,
            e.risultato ? crea("p", { class: "ind-testo" }, e.risultato) : null,
            n ? crea("p", { class: "ind-filo" }, crea("span", { class: "ind-segno" }, nomeTipo(n).toLowerCase()),
                crea("button", { type: "button", class: "ind-link", onclick: () => scegliNodo(n.id) }, titolo(n)),
                stato !== "aperto" ? crea("span", { class: "ind-aiuto" }, PERCHE_NO[stato]) : null) : null,
            crea("button", {
                type: "button", id: `concedi-${e.id}`, class: "btn ind-btn", disabled: Boolean(n) && stato !== "aperto",
                onclick: () => { responso = null; chiama("concedi", { esame_id: e.id }); },
            }, "Concedi"));
    }

    const NOMI_STATO = { nascosto: "nascosto", aperto: "aperto", completato: "completato", bloccato: "bloccato" };

    function pannelloNodo(n) {
        const stato = s.stati[n.id];
        return [
            crea("h2", { class: "ind-sottotitolo" }, `${nomeTipo(n)} · ${NOMI_STATO[stato]}`),
            crea("h3", { class: "ind-nome" }, titolo(n)),
            n.immagine_id ? crea("img", { class: "ind-grande", src: urlImmagine(n.immagine_id), alt: "" }) : null,
            n.testo ? crea("p", { class: "ind-testo" }, n.testo) : null,
            s.vicoli.includes(n.id) ? crea("p", { class: "ind-avviso" },
                "⚠ Vicolo cieco: ogni combinazione richiede una prova ormai bloccata. Puoi forzare una risposta o sbloccare la prova.") : null,
            azionePrincipale(n, stato),
            n.tipo === "prova" && stato === "completato" && s.live.vista !== "sipario" ? crea("button", {
                type: "button", id: "mostra-live", class: "btn btn--ghost ind-btn", onclick: () => chiama("live", { mostra: n.id }),
            }, "Mostra in live") : null,
            n.tipo === "quesito" ? rispostePossibili(n, stato) : conseguenze({ da_nodo: n.id }),
            stato !== "completato" ? forzature(n, stato) : null,
            crea("button", { type: "button", class: "ind-link", onclick: () => scegliNodo(null) }, s.live.esame ? "← Torna all'esame" : "← Cosa si può fare ora"),
        ];
    }

    function azionePrincipale(n, stato) {
        if (stato !== "aperto" || (n.tipo !== "prova" && n.tipo !== "azione")) return null;
        return crea("button", { type: "button", id: "principale", class: "btn", onclick: () => mossa("completa", n.id) },
            n.tipo === "prova" ? "Raccogli la prova" : "È successo");
    }

    function conseguenze(origine) {
        const [campo, id] = Object.entries(origine)[0];
        return s.collegamenti.filter((c) => c[campo] === id).map((c) => crea("p", { class: "ind-filo" },
            crea("span", { class: `ind-segno ind-segno--${c.tipo}` }, c.tipo),
            crea("button", { type: "button", class: "ind-link", onclick: () => scegliNodo(c.a_nodo) }, titolo(nodi.get(c.a_nodo)))));
    }

    function rispostePossibili(n, stato) {
        return s.combinazioni.filter((c) => c.quesito_id === n.id).map((c, i) => {
            const scelta = s.risolti[n.id] === c.id;
            return crea("div", { class: "ind-combinazione" + (scelta ? " ind-combinazione--scelta" : "") },
                crea("strong", {}, `${i + 1}. ` + (c.prove.map((p) => titolo(nodi.get(p))).join(" + ") || "nessuna prova") + (scelta ? " ✓" : "")),
                c.testo ? crea("p", { class: "ind-testo" }, c.testo) : null,
                conseguenze({ da_combinazione: c.id }),
                stato !== "completato" ? crea("button", {
                    type: "button", class: "btn btn--ghost ind-btn",
                    onclick: () => mossa("risolvi", n.id, { combinazione_id: c.id, forza: true }),
                }, "Forza questa risposta") : null);
        });
    }

    function forzature(n, stato) {
        const voce = (testo, tipo, extra) => crea("button", {
            type: "button", class: "btn btn--ghost ind-btn", onclick: () => mossa(tipo, n.id, extra),
        }, testo);
        const voci = [
            stato !== "aperto" && n.tipo !== "quesito" && n.tipo !== "esito" ? voce("Completa comunque", "completa", { forza: true }) : null,
            stato !== "aperto" ? voce(n.tipo === "esito" ? "Raggiungi" : "Apri", "forza_apri") : null,
            stato === "bloccato" ? voce("Togli il blocco", "forza_sblocca") : voce("Blocca", "forza_blocca"),
        ];
        return crea("div", { class: "ind-forza" }, crea("span", { class: "ind-etichetta" }, "Forza a mano"),
            crea("div", { class: "actions-row" }, voci.filter(Boolean)));
    }

    btnAnnulla.addEventListener("click", () => {
        responso = null;
        if (s.ultima_mossa) chiama("annulla", { mossa_id: s.ultima_mossa.id });
    });
    document.getElementById("azzera").addEventListener("click", () => {
        if (!window.confirm("Ricominciare questa partita da capo? Le mosse fatte finora vanno perse; l'indagine resta com'è.")) return;
        responso = null;
        chiama("azzera");
    });
    const inquadra = document.getElementById("inquadra");
    inquadra.addEventListener("pointerdown", (e) => e.stopPropagation());   // non è un clic sul grafo
    inquadra.addEventListener("click", () => vista.inquadra());

    disegna();
    vista.inquadra();
    setTimeout(ascolta, OGNI);
})();
