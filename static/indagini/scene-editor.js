/* Editor delle scene: sfondo, oggetti incollati, collegamenti ai nodi. */
(function () {
    "use strict";
    const { crea, titolo, urlImmagine, MAX_IMMAGINE, immagineIncollata, campiScadenza } = window.Indagini;

    const indagineId = Number(document.getElementById("scene").dataset.indagine);
    const elenco = document.getElementById("elenco");
    const pannello = document.getElementById("pannello");
    const tela = document.getElementById("tela");
    const FORMATI = "image/png,image/jpeg,image/webp,image/gif";
    const LATO_MINIMO = 12;     // pixel

    let dati = JSON.parse(document.getElementById("dati").textContent);
    let scenaId = dati.scene.length ? dati.scene[0].id : null;
    let oggettoId = null;

    const scena = () => dati.scene.find((s) => s.id === scenaId) || null;
    const trovaOggetto = (id) => dati.scene.flatMap((s) => s.oggetti).find((o) => o.id === id) || null;
    const oggetto = () => (scena() ? scena().oggetti.find((o) => o.id === oggettoId) || null : null);
    const nodo = (id) => dati.nodi.find((n) => n.id === id) || null;
    const esame = (id) => dati.scene.flatMap((s) => s.oggetti).flatMap((o) => o.esami).find((e) => e.id === id) || null;

    const salva = new Salvataggio({
        spia: document.getElementById("salvataggio"),
        rileggi: `/${indagineId}/scene/dati`,
        ricevi: (r) => {
            // Rinominare una prova risponde con il grafo: qui interessano solo le scene
            if (r.scene) dati = r;
            salva.sovrapponi((tipo, id) => (tipo === "oggetti" ? trovaOggetto(id)
                : tipo === "esami" ? esame(id) : tipo === "nodi" ? nodo(id) : dati.scene.find((s) => s.id === id)));
            if (!scena()) scenaId = dati.scene.length ? dati.scene[0].id : null;
            if (!oggetto()) oggettoId = null;
            if (!presa) disegnaPalco();
        },
        ridisegna: disegnaTutto,
    });
    const modifica = (metodo, percorso, corpo) => salva.modifica(metodo, percorso, corpo);

    /* ------------------------------------------------------------------
       Palco e maniglie
       ------------------------------------------------------------------ */

    let presa = null;           // trascinamento in corso
    const palco = new Palco(tela, () => disegnaRiquadro());
    const angoli = [[-1, -1], [1, -1], [1, 1], [-1, 1]];
    const riquadro = crea("div", { class: "riquadro", hidden: true },
        crea("span", { class: "riquadro__ruota", "data-ruota": "1", title: "Ruota (Maiusc: a scatti)" }),
        angoli.map(([x, y]) => crea("span", {
            class: `riquadro__angolo riquadro__angolo--${x === y ? "discesa" : "salita"}`,
            style: `left:${(x + 1) * 50}%;top:${(y + 1) * 50}%`, "data-angolo": `${x},${y}`,
            title: "Ridimensiona (Maiusc: deforma)",
        })));
    const guida = crea("p", { class: "ind-tela__guida" });
    const sopra = crea("div", { class: "palco__sopra" }, riquadro);
    tela.append(sopra, guida);

    function disegnaPalco() {
        palco.disegna(scena());
        disegnaRiquadro();
        guida.hidden = Boolean(scena() && (scena().sfondo_id || scena().oggetti.length));
        guida.textContent = scena()
            ? "Copia un'immagine e incollala qui con Ctrl+V, oppure trascinaci un file."
            : "Crea la prima scena con il pulsante a sinistra.";
    }

    function disegnaRiquadro() {
        const r = palco.el.getBoundingClientRect(), t = tela.getBoundingClientRect();
        Object.assign(sopra.style, {
            left: r.left - t.left + "px", top: r.top - t.top + "px", width: r.width + "px", height: r.height + "px",
        });
        const o = oggetto();
        riquadro.hidden = !o;
        if (!o) return;
        riquadro.classList.toggle("riquadro--bloccato", o.bloccato);
        palco.posiziona(riquadro, o, true);
    }

    function cambia(campi, ancheNelPannello) {
        const o = oggetto();
        Object.assign(o, campi);
        salva.salvaDopo(`/oggetti/${o.id}`, campi);
        disegnaPalco();
        if (ancheNelPannello) disegnaPannello();
    }

    const limita = (v, min, max) => Math.min(max, Math.max(min, v));

    tela.addEventListener("pointerdown", (e) => {
        if (e.button !== 0 || !scena()) return;
        if (document.activeElement && document.activeElement !== document.body) document.activeElement.blur();
        const angolo = e.target.dataset.angolo, ruota = e.target.dataset.ruota;
        if (!angolo && !ruota) {
            // Chi è bloccato non si prende dalla tela: si sceglie dall'elenco
            const id = palco.sotto(e).find((i) => !trovaOggetto(i).bloccato) || null;
            if (id !== oggettoId) {
                oggettoId = id;
                disegnaPalco();
                disegnaPannello();
            }
        }
        const o = oggetto();
        if (!o || o.bloccato) return;
        e.preventDefault();
        const inizio = { ...o }, da = palco.punto(e);
        const muovi = angolo ? ridimensiona(inizio, angolo.split(",").map(Number)) : ruota ? gira(inizio) : sposta(inizio, da);
        presa = { id: e.pointerId, mossa: false };
        const alMovimento = (ev) => {
            if (ev.pointerId !== e.pointerId) return;
            const p = palco.punto(ev);
            if (!presa.mossa && Math.hypot(p.x - da.x, p.y - da.y) < 3) return;
            presa.mossa = true;
            Object.assign(o, muovi(p, ev.shiftKey));
            palco.posiziona(palco.oggetti.get(o.id).img, o);
            disegnaRiquadro();
        };
        const fine = (ev) => {
            if (ev.pointerId !== e.pointerId) return;
            window.removeEventListener("pointermove", alMovimento);
            window.removeEventListener("pointerup", fine);
            window.removeEventListener("pointercancel", fine);
            const { mossa } = presa;
            presa = null;
            if (!mossa || oggettoId !== o.id || !oggetto()) return;
            const { x, y, larghezza, altezza, rotazione } = o;
            cambia({ x, y, larghezza, altezza, rotazione }, true);
        };
        window.addEventListener("pointermove", alMovimento);
        window.addEventListener("pointerup", fine);
        window.addEventListener("pointercancel", fine);
    });

    /* Il centro resta raggiungibile: può uscire di poco dalla tela */
    const dentro = (v) => limita(v, -0.2, 1.2);

    function sposta(i, da) {
        return (p) => ({ x: dentro(i.x + (p.x - da.x) / palco.larghezza), y: dentro(i.y + (p.y - da.y) / palco.altezza) });
    }

    function gira(i) {
        return (p, scatti) => {
            const gradi = Math.atan2(p.y - i.y * palco.altezza, p.x - i.x * palco.larghezza) * 180 / Math.PI + 90;
            const passo = scatti ? 15 : 1;
            return { rotazione: normalizza(Math.round(gradi / passo) * passo) };
        };
    }

    function normalizza(gradi) {
        return ((gradi + 180) % 360 + 360) % 360 - 180;
    }

    /* L'angolo opposto a quello preso resta fermo, anche se l'oggetto è ruotato */
    function ridimensiona(i, [sx, sy]) {
        const a = i.rotazione * Math.PI / 180, cos = Math.cos(a), sin = Math.sin(a);
        const w0 = i.larghezza * palco.larghezza, h0 = i.altezza * palco.altezza;
        const fermo = {
            x: i.x * palco.larghezza - (sx * w0 / 2 * cos - sy * h0 / 2 * sin),
            y: i.y * palco.altezza - (sx * w0 / 2 * sin + sy * h0 / 2 * cos),
        };
        return (p, deforma) => {
            const dx = p.x - fermo.x, dy = p.y - fermo.y;
            let w = (dx * cos + dy * sin) * sx, h = (-dx * sin + dy * cos) * sy;
            const massimo = palco.larghezza * 4;
            if (deforma) {
                w = limita(w, LATO_MINIMO, massimo);
                h = limita(h, LATO_MINIMO, massimo);
            } else {
                const minimo = LATO_MINIMO / Math.min(w0, h0);
                const k = limita((w * w0 + h * h0) / (w0 * w0 + h0 * h0), Math.min(1, minimo), massimo / Math.max(w0, h0));
                w = w0 * k;
                h = h0 * k;
            }
            return {
                larghezza: w / palco.larghezza, altezza: h / palco.altezza,
                x: (fermo.x + sx * w / 2 * cos - sy * h / 2 * sin) / palco.larghezza,
                y: (fermo.y + sx * w / 2 * sin + sy * h / 2 * cos) / palco.altezza,
            };
        };
    }

    document.addEventListener("keydown", (e) => {
        if (e.key === "Escape") chiudiDomanda();
        const o = oggetto();
        if (!o || e.ctrlKey || e.metaKey || e.altKey || e.target.closest("input, textarea, select, button, a")) return;
        const verso = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] }[e.key];
        if (verso && !o.bloccato) {
            e.preventDefault();
            const passo = e.shiftKey ? 0.02 : 0.002;
            cambia({ x: dentro(o.x + verso[0] * passo), y: dentro(o.y + verso[1] * passo * 16 / 9) });
        } else if (e.key === "Delete") {
            eliminaOggetto();
        } else if (e.key === "Escape") {
            seleziona(null);
        }
    });

    /* ------------------------------------------------------------------
       Immagini
       ------------------------------------------------------------------ */

    async function aggiungi(file, punto) {
        const s = scena();
        if (!s) return;
        if (file.size > MAX_IMMAGINE) {
            salva.segnala("L'immagine supera i 15 MB.", true);
            return;
        }
        if (!s.sfondo_id) {
            const scelta = await chiedi("Questa immagine è…", [["sfondo", "Lo sfondo della scena"], ["oggetto", "Un oggetto"]]);
            if (!scelta) return;
            if (scelta === "sfondo") {
                modifica("PUT", `/scene/${s.id}/sfondo`, file);
                return;
            }
        }
        const misure = await misura(file);
        if (!misure) {
            salva.segnala("Non riesco a leggere questa immagine.", true);
            return;
        }
        // Dimensione naturale su una tela larga 1920, ma mai più di metà scena
        const k = Math.min(1, 960 / misure.w, 540 / misure.h);
        const q = new URLSearchParams({
            x: punto ? punto.x : 0.5, y: punto ? punto.y : 0.5,
            larghezza: Math.max(misure.w * k / 1920, 0.01), altezza: Math.max(misure.h * k / 1080, 0.01),
        });
        const r = await modifica("POST", `/scene/${s.id}/oggetti?${q}`, file);
        if (r) seleziona(r.id);
    }

    function misura(file) {
        return new Promise((fatto) => {
            const url = URL.createObjectURL(file), img = new Image();
            const fine = (v) => { URL.revokeObjectURL(url); fatto(v); };
            img.onload = () => fine({ w: img.naturalWidth || 1, h: img.naturalHeight || 1 });
            img.onerror = () => fine(null);
            img.src = url;
        });
    }

    document.addEventListener("paste", (e) => {
        const file = immagineIncollata(e);
        if (file) aggiungi(file);
    });
    tela.addEventListener("dragover", (e) => e.preventDefault());
    tela.addEventListener("drop", (e) => {
        e.preventDefault();
        const file = e.dataTransfer.files[0];
        if (!file) return;
        const p = palco.punto(e);
        aggiungi(file, { x: limita(p.x / palco.larghezza, 0, 1), y: limita(p.y / palco.altezza, 0, 1) });
    });

    let domanda = null;

    function chiudiDomanda(risposta) {
        if (!domanda) return;
        domanda.el.remove();
        domanda.rispondi(risposta || null);
        domanda = null;
    }

    function chiedi(testo, scelte) {
        chiudiDomanda();
        return new Promise((rispondi) => {
            const el = crea("div", { class: "ind-domanda-modale", role: "dialog", "aria-label": testo }, crea("div", { class: "ind-scelta ind-scelta--ferma" },
                crea("strong", {}, testo),
                scelte.map(([v, nome]) => crea("button", { type: "button", class: "btn ind-btn", onclick: () => chiudiDomanda(v) }, nome)),
                crea("button", { type: "button", class: "btn btn--ghost ind-btn", onclick: () => chiudiDomanda() }, "Annulla")));
            domanda = { el, rispondi };
            document.body.append(el);
            el.querySelector("button").focus();
        });
    }

    /* ------------------------------------------------------------------
       Elenco delle scene e pannello
       ------------------------------------------------------------------ */

    function disegnaTutto() {
        disegnaPalco();
        disegnaElenco();
        disegnaPannello();
    }

    function vaiAllaScena(id) {
        scenaId = id;
        oggettoId = null;
        disegnaTutto();
    }

    function seleziona(id) {
        oggettoId = id;
        disegnaPalco();
        disegnaPannello();
    }

    function sostituisci(contenitore, figli) {
        const fuoco = contenitore.contains(document.activeElement) ? document.activeElement.id : "";
        contenitore.replaceChildren(...figli.flat().filter(Boolean));
        if (fuoco && document.getElementById(fuoco)) document.getElementById(fuoco).focus();
    }

    /* Ordine dopo aver spostato un elemento di un posto */
    function scambia(ids, indice, passo) {
        const nuovi = [...ids];
        [nuovi[indice], nuovi[indice + passo]] = [nuovi[indice + passo], nuovi[indice]];
        return nuovi;
    }

    function disegnaElenco() {
        const ids = dati.scene.map((s) => s.id);
        const freccia = (i, passo, segno, nome) => crea("button", {
            type: "button", class: "ind-togli", "aria-label": `Sposta ${nome}`, disabled: !ids[i + passo], id: `sposta-${ids[i]}-${passo}`,
            onclick: () => modifica("POST", `/${indagineId}/ordine-scene`, { ids: scambia(ids, i, passo) }),
        }, segno);
        sostituisci(elenco, [
            crea("h2", { class: "ind-sottotitolo" }, "Scene"),
            dati.scene.map((s, i) => crea("div", { class: "ind-voce-scena" + (s.id === scenaId ? " ind-voce-scena--scelta" : "") },
                crea("button", { type: "button", id: `scena-${s.id}`, class: "ind-voce-scena__nome", "aria-pressed": String(s.id === scenaId), onclick: () => vaiAllaScena(s.id) },
                    s.sfondo_id ? crea("img", { src: urlImmagine(s.sfondo_id), alt: "", loading: "lazy" }) : crea("span", { class: "ind-voce-scena__vuota" }),
                    crea("span", {}, s.nome)),
                freccia(i, -1, "↑", "in su"), freccia(i, 1, "↓", "in giù"))),
            crea("button", {
                type: "button", id: "nuova-scena", class: "btn btn--ghost ind-btn", onclick: async () => {
                    const r = await modifica("POST", `/${indagineId}/scene`, { nome: `Scena ${dati.scene.length + 1}` });
                    if (!r) return;
                    vaiAllaScena(r.id);
                    document.getElementById("scena-nome").select();
                },
            }, "+ Nuova scena"),
        ]);
    }

    function campo(etichetta, controllo) {
        return crea("div", { class: "form-field" }, crea("label", { for: controllo.id }, etichetta), controllo);
    }

    function scelta(id, opzioni, valore, suCambio) {
        const el = crea("select", { id, onchange: () => suCambio(el.value) },
            opzioni.map(([v, testo]) => crea("option", { value: String(v) }, testo)));
        el.value = String(valore);
        return el;
    }

    function pulsante(testo, onclick, extra) {
        return crea("button", { type: "button", class: "btn btn--ghost ind-btn", onclick, ...extra }, testo);
    }

    function sceltaFile(id, testo, suFile) {
        const file = crea("input", { type: "file", id, accept: FORMATI, class: "ind-nascosto", onchange: () => file.files[0] && suFile(file.files[0]) });
        return [file, crea("label", { for: id, class: "btn btn--ghost ind-btn" }, testo)];
    }

    function disegnaPannello() {
        if (!scena()) sostituisci(pannello, [crea("p", { class: "ind-aiuto" }, "Una scena ha uno sfondo fisso e le immagini che ci incolli sopra. In gioco un clic apre l'oggetto, e il gruppo deve dire cosa vuole fare o guardare.")]);
        else sostituisci(pannello, oggetto() ? pannelloOggetto(oggetto()) : pannelloScena(scena()));
    }

    function nomeOggetto(o) {
        const n = o.esami.map((e) => nodo(e.nodo_id)).find(Boolean);
        return o.nome.trim() || (n ? titolo(n) : "") || `Immagine ${scena().oggetti.map((x) => x.id).sort((a, b) => a - b).indexOf(o.id) + 1}`;
    }

    function pannelloScena(s) {
        const nome = crea("input", {
            type: "text", id: "scena-nome", value: s.nome, autocomplete: "off",
            oninput: () => {
                if (!nome.value.trim()) return;     // una scena ha sempre un nome
                dati.scene.find((x) => x.id === s.id).nome = nome.value;
                salva.salvaDopo(`/scene/${s.id}`, { nome: nome.value });
                disegnaElenco();
            },
        });
        return [
            campo("Nome della scena", nome),
            crea("div", { class: "form-field" }, crea("span", { class: "ind-etichetta" }, "Sfondo"),
                crea("div", { class: "actions-row ind-a-capo" },
                    sceltaFile("file-sfondo", s.sfondo_id ? "Cambia" : "Scegli file", (f) => modifica("PUT", `/scene/${s.id}/sfondo`, f)),
                    s.sfondo_id ? pulsante("Togli", () => modifica("DELETE", `/scene/${s.id}/sfondo`)) : null)),
            s.sfondo_id ? campo("Lo sfondo", scelta("adattamento", [["riempi", "Riempie la tela"], ["adatta", "Si vede tutto, con bordi"]], s.adattamento,
                (v) => modifica("PATCH", `/scene/${s.id}`, { adattamento: v }))) : null,
            crea("h2", { class: "ind-sottotitolo" }, "Oggetti, dal più avanti"),
            s.oggetti.length ? [...s.oggetti].reverse().map((o) => crea("button", {
                type: "button", class: "ind-voce-oggetto", onclick: () => seleziona(o.id),
            }, crea("img", { src: urlImmagine(o.immagine_id), alt: "" }), crea("span", {}, nomeOggetto(o)),
            o.bloccato ? crea("span", { class: "ind-aiuto" }, "bloccato") : null))
                : crea("p", { class: "ind-aiuto" }, "Incolla un'immagine con Ctrl+V, trascinala sulla tela oppure:"),
            crea("div", { class: "actions-row" }, sceltaFile("file-oggetto", "+ Oggetto da file", (f) => aggiungi(f))),
            crea("button", {
                type: "button", class: "btn btn--danger ind-btn", onclick: () => {
                    if (window.confirm(`Eliminare la scena «${s.nome}» con tutti i suoi oggetti? Le prove collegate restano.`)) modifica("DELETE", `/scene/${s.id}`);
                },
            }, "Elimina scena"),
        ];
    }

    function eliminaOggetto() {
        const o = oggetto();
        if (o && window.confirm(`Eliminare «${nomeOggetto(o)}» dalla scena?`)) modifica("DELETE", `/oggetti/${o.id}`);
    }

    function pannelloOggetto(o) {
        const s = scena(), ids = s.oggetti.map((x) => x.id), posto = ids.indexOf(o.id);
        const livello = (testo, passo) => pulsante(testo, () => modifica("POST", `/scene/${s.id}/livelli`, { ids: scambia(ids, posto, passo) }),
            { disabled: !ids[posto + passo], id: `livello-${passo}` });
        const rotazione = crea("input", {
            type: "number", id: "ogg-rotazione", step: "1", value: Math.round(o.rotazione), disabled: o.bloccato,
            oninput: () => Number.isFinite(rotazione.valueAsNumber) && cambia({ rotazione: normalizza(rotazione.valueAsNumber) }),
        });
        const opacita = crea("input", {
            type: "range", id: "ogg-opacita", min: "0.05", max: "1", step: "0.05", oninput: () => cambia({ opacita: opacita.valueAsNumber }),
        });
        opacita.value = o.opacita;
        const spunta = (id, testo, valore, suCambio) => crea("label", { class: "ind-spunta" },
            crea("input", { type: "checkbox", id, checked: valore, onchange: (e) => suCambio(e.target.checked) }), testo);

        return [
            crea("button", { type: "button", class: "ind-link", onclick: () => seleziona(null) }, "← " + s.nome),
            ...bloccoEsami(o, spunta),
            crea("h2", { class: "ind-sottotitolo" }, "Aspetto"),
            crea("div", { class: "ind-due" }, campo("Rotazione (gradi)", rotazione), campo("Opacità", opacita)),
            crea("div", { class: "actions-row ind-a-capo" },
                pulsante("Specchia ↔", () => cambia({ specchio_x: !o.specchio_x }, true), { "aria-pressed": String(o.specchio_x), id: "specchio-x" }),
                pulsante("Specchia ↕", () => cambia({ specchio_y: !o.specchio_y }, true), { "aria-pressed": String(o.specchio_y), id: "specchio-y" }),
                livello("Avanti", 1), livello("Indietro", -1)),
            spunta("ogg-bloccato", "Blocca la posizione, per non spostarlo per sbaglio", o.bloccato, (v) => cambia({ bloccato: v }, true)),
            crea("div", { class: "actions-row ind-a-capo" },
                pulsante("Duplica", async () => { const r = await modifica("POST", `/oggetti/${o.id}/duplica`, {}); if (r) seleziona(r.id); }),
                pulsante("Usa come sfondo", () => modifica("POST", `/oggetti/${o.id}/sfondo`, {})),
                crea("button", { type: "button", class: "btn btn--danger ind-btn", onclick: eliminaOggetto }, "Elimina")),
            crea("p", { class: "ind-aiuto" }, "Trascina gli angoli per ridimensionare (Maiusc deforma), il pallino in alto per ruotare, le frecce per i piccoli spostamenti."),
        ];
    }

    /* Un campo di testo che si salva da solo; el: cosa modifica, da ritrovare a ogni battuta */
    function scrivi(tag, id, percorso, trova, chiave, altro) {
        const el = crea(tag, {
            id, value: trova()[chiave], autocomplete: "off", ...altro,
            oninput: () => { trova()[chiave] = el.value; salva.salvaDopo(percorso, { [chiave]: el.value }); },
        });
        return el;
    }

    function bloccoEsami(o, spunta) {
        const mio = () => trovaOggetto(o.id), percorso = `/oggetti/${o.id}`;
        const figli = [
            spunta("ogg-esaminabile", "Si può esaminare (togli la spunta a nebbia, cornici, decorazioni)", o.esaminabile, (v) => cambia({ esaminabile: v }, true)),
        ];
        if (!o.esaminabile) return figli;
        figli.unshift(
            campo("Nome (si vede in live)", scrivi("input", "ogg-nome", percorso, mio, "nome", { type: "text" })),
            campo("A prima vista (si vede in live)", scrivi("textarea", "ogg-descrizione", percorso, mio, "descrizione",
                { placeholder: "Descrivilo senza dire se è importante" })));
        figli.push(
            crea("h2", { class: "ind-sottotitolo" }, "Cosa si scopre esaminandolo"),
            crea("p", { class: "ind-aiuto" }, o.esami.length ? "In regia concedi l'esame solo se il gruppo chiede la cosa giusta."
                : "Senza esami il gruppo può aprirlo, ma non ci trova nulla. Aggiungine anche ai posti sbagliati: un dettaglio inutile inganna meglio del silenzio."),
            ...o.esami.map((e, i) => schedaEsame(o, e, i)),
            pulsante("+ Esame", async () => {
                const r = await modifica("POST", `${percorso}/esami`, {});
                if (r) document.getElementById(`esame-${r.id}-richiesta`).focus();
            }, { id: "nuovo-esame" }));
        figli.push(
            crea("h2", { class: "ind-sottotitolo" }, "Col passare del tempo"),
            ...campiScadenza("ogg", o, dati.nodi.filter((x) => x.tipo === "azione"), "Sparisce dopo quante azioni (lo vedi solo tu)",
                (campi) => cambia(campi, true)),
            o.scadenza ? crea("p", { class: "ind-aiuto" }, "Il conto parte quando la scena va in onda. È un'azione ogni risposta a «Cosa fate?»; "
                + "aprire un oggetto e richiuderlo non conta. Le prove già prese restano al gruppo.") : null);
        if (o.esami.some((e) => e.nodo_id)) {
            figli.push(
                campo("Si vede nella scena", scelta("ogg-compare", [["sempre", "Sempre"], ["disponibile", "Solo quando può dare qualcosa"]], o.compare, (v) => cambia({ compare: v }))),
                campo("Quando ha dato tutto", scelta("ogg-dopo", [["resta", "Resta al suo posto"], ["sparisce", "Sparisce"]], o.dopo, (v) => cambia({ dopo: v }))));
        }
        return figli;
    }

    function schedaEsame(o, e, indice) {
        const mio = () => esame(e.id), percorso = `/esami/${e.id}`, id = (x) => `esame-${e.id}-${x}`;
        const n = e.nodo_id && nodo(e.nodo_id);
        const opzioni = [["", "Niente: solo un dettaglio"], ...dati.nodi.map((x) => [x.id, `${titolo(x)} (${x.tipo})`])];
        const figli = [
            crea("legend", {}, `Esame ${indice + 1}`),
            campo("Cosa devono chiedere (solo per te)", scrivi("input", id("richiesta"), percorso, mio, "richiesta", { type: "text", placeholder: "Annusano il vino" })),
            campo("Nota o tiro (solo per te)", scrivi("input", id("nota"), percorso, mio, "nota", { type: "text", placeholder: "Medicina CD 13" })),
            campo("Cosa scoprono (si vede in live)", scrivi("textarea", id("risultato"), percorso, mio, "risultato")),
            campo("Cosa ottengono", scelta(id("nodo"), opzioni, e.nodo_id || "", (v) => modifica("PATCH", percorso, { nodo_id: v ? Number(v) : null }))),
        ];
        if (!n) {
            figli.push(pulsante("Crea prova da questa immagine", async () => {
                if (await modifica("POST", `${percorso}/prova`, {})) document.getElementById(id("titolo")).focus();
            }));
        } else {
            const suo = () => nodo(n.id);
            figli.push(
                campo(n.tipo === "prova" ? "Nome della prova" : "Nome dell'azione", scrivi("input", id("titolo"), `/nodi/${n.id}`, suo, "titolo", { type: "text" })),
                campo(n.tipo === "prova" ? "Descrizione della prova" : "Cosa succede (lo vedi solo tu)", scrivi("textarea", id("testo"), `/nodi/${n.id}`, suo, "testo")));
        }
        figli.push(crea("button", {
            type: "button", class: "btn btn--danger ind-btn", onclick: () => {
                if (window.confirm(`Eliminare l'esame ${indice + 1}? La prova collegata resta.`)) modifica("DELETE", percorso);
            },
        }, "Elimina esame"));
        return crea("fieldset", { class: "ind-combinazione" }, figli);
    }

    disegnaTutto();
})();
