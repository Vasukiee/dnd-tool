/* La finestra trasmessa su Discord. Riceve dal server solo ciò che il gruppo
   può vedere. Nella scena nulla deve reagire al passaggio del mouse, e un
   problema non deve mai comparire a schermo: al massimo resta l'ultima immagine
   buona. */
(function () {
    "use strict";
    const { api, crea, figurina, urlImmagine, titolo, perId } = window.Indagini;
    const id = (x) => document.getElementById(x);
    const OGNI = 500;
    const DURATA_SOTTOTITOLO = 7000;

    const quadro = id("quadro"), velo = id("velo"), scheda = id("scheda"), avviso = id("avviso");
    const archivio = id("archivio"), fascicolo = id("fascicolo"), sottotitolo = id("sottotitolo");
    const viste = { sipario: id("vista-sipario"), scena: id("vista-scena"), tabellone: id("vista-tabellone") };

    let s = JSON.parse(id("dati").textContent);
    let ultimo = "";            // ultimo stato disegnato, per ridisegnare solo se cambia
    let avvisiVisti = s.avviso;
    let occupata = false, invii = 0;
    let trascina = false;       // una prova è in mano: ridisegnare la farebbe cadere
    let schedaDal = 0;          // quando è comparsa la scheda in primo piano
    let consulta = false;       // archivio aperto solo per guardare, senza un quesito a fuoco
    let timerSottotitolo = null;

    /* Il quadro è 16:9 e tutto dentro si misura in base alla sua larghezza */
    function misura() {
        const w = Math.min(innerWidth, innerHeight * 16 / 9);
        quadro.style.width = w + "px";
        quadro.style.height = w * 9 / 16 + "px";
        quadro.style.fontSize = w / 80 + "px";
    }

    misura();
    const palco = new Palco(viste.scena);
    const lavagna = new Lavagna(id("lavagna"), {
        suApri: (quesito) => chiama("fuoco", { quesito_id: quesito }),
        suLeggi: leggi,
        suPiazza: piazza,
        suConferma: (quesito) => chiama("conferma", { quesito_id: quesito }),
    });

    /* --- server --- */

    async function chiama(azione, corpo) {
        trascina = false;
        if (occupata) return;
        occupata = true;
        invii++;
        try {
            s = await api("POST", "/live/" + azione, corpo || {});
        } catch (_) { /* in onda non si mostrano errori */ } finally {
            occupata = false;
        }
        disegna();
    }

    async function ascolta() {
        const allInizio = invii;
        try {
            const nuovo = await api("GET", "/live/stato");
            // Se intanto è partita una mossa, questa risposta è già vecchia
            if (!occupata && invii === allInizio) {
                s = nuovo;
                disegna();
            }
        } catch (_) { /* il server tornerà: resta l'ultima immagine */ }
        setTimeout(ascolta, OGNI);
    }

    /* --- disegno --- */

    function disegna(forza) {
        if (trascina) return;
        const testo = JSON.stringify(s);
        if (testo === ultimo && !forza) return;
        const prima = ultimo ? JSON.parse(ultimo) : null;
        ultimo = testo;

        for (const [nome, el] of Object.entries(viste)) el.classList.toggle("live__vista--in-onda", nome === s.vista);
        id("titolo").textContent = id("targa").textContent = s.titolo;
        if (s.scena) palco.disegna(s.scena);
        if (s.tabellone) {
            if (s.tabellone.fuoco) chiudiFascicolo();
            lavagna.disegna(s.tabellone);
            disegnaArchivio();
            racconta(prima && prima.tabellone);
        } else {
            consulta = false;
            chiudiFascicolo();
            sottotitolo.classList.remove("lav__sottotitolo--in-onda");
        }
        disegnaScheda(prima && prima.scheda);

        if (s.avviso > avvisiVisti && s.vista !== "sipario") {
            avviso.classList.remove("live__avviso--in-onda");
            void avviso.offsetWidth;        // fa ripartire l'animazione
            avviso.classList.add("live__avviso--in-onda");
        }
        avvisiVisti = s.avviso;
    }

    const quesitoAFuoco = () => s.tabellone && s.tabellone.nodi.find((n) => n.id === s.tabellone.fuoco);

    /* --- archivio --- */

    function disegnaArchivio() {
        const t = s.tabellone, q = quesitoAFuoco();
        const aperto = Boolean(q) || consulta;
        archivio.classList.toggle("lav__lato--aperto", aperto);
        viste.tabellone.classList.toggle("lav--a-fuoco", Boolean(q));
        id("quante").textContent = t.archivio.length;
        id("archivio-aiuto").textContent = !t.archivio.length ? "Ancora nessuna prova raccolta."
            : q ? "Scegli le prove da mettere nel riquadro." : "Le prove raccolte finora.";
        id("elenco").replaceChildren(...t.archivio.map((p) => crea("button", {
            type: "button", tabindex: "-1", draggable: Boolean(q), class: "lav__riga" + (q && q.spazi.includes(p.id) ? " lav__riga--piazzata" : ""),
            onclick: () => (q ? alterna(q, p.id) : leggi(p)),
            ondragstart: (e) => { trascina = true; e.dataTransfer.setData("text/plain", String(p.id)); e.dataTransfer.effectAllowed = "move"; },
            ondragend: () => { trascina = false; disegna(); },
        }, crea("span", { class: "foto__quadro" }, figurina(p)), crea("span", { class: "lav__nome" }, titolo(p)))));
    }

    function piazza(quesito, spazio, prova) {
        chiama("piazza", { quesito_id: quesito, spazio, prova_id: prova });
    }

    /* Un clic mette la prova nel primo spazio libero; un altro la toglie */
    function alterna(q, prova) {
        const dove = q.spazi.indexOf(prova);
        if (dove >= 0) piazza(q.id, dove, null);
        else if (q.spazi.includes(null)) piazza(q.id, q.spazi.indexOf(null), prova);
    }

    /* Quando una prova entra in uno spazio, la sua descrizione scorre in basso */
    function racconta(prima) {
        const q = quesitoAFuoco();
        const vecchi = prima && (prima.nodi.find((n) => q && n.id === q.id) || {}).spazi;
        const nuova = q && vecchi && q.spazi.find((p) => p && !vecchi.includes(p));
        const p = nuova && perId(s.tabellone.archivio).get(nuova);
        if (!q) sottotitolo.classList.remove("lav__sottotitolo--in-onda");
        if (!p || !p.testo) return;
        sottotitolo.replaceChildren(crea("strong", {}, titolo(p) + ": "), p.testo);
        sottotitolo.classList.add("lav__sottotitolo--in-onda");
        clearTimeout(timerSottotitolo);
        timerSottotitolo = setTimeout(() => sottotitolo.classList.remove("lav__sottotitolo--in-onda"), DURATA_SOTTOTITOLO);
    }

    /* --- lettura --- */

    function leggi(v) {
        if (quesitoAFuoco()) return;
        consulta = false;
        archivio.classList.remove("lav__lato--aperto");
        fascicolo.replaceChildren(...[
            crea("p", { class: "fascicolo__tipo" }, Lavagna.nomeVoce(v)),
            v.titolo || v.tipo !== "deduzione" ? crea("h2", {}, titolo(v)) : null,
            v.immagine_id ? crea("img", { src: urlImmagine(v.immagine_id), alt: "", draggable: false }) : null,
            crea("p", { class: "fascicolo__testo" }, v.testo || ""),
            v.causa ? crea("p", { class: "fascicolo__testo" }, "Strada chiusa: " + v.causa) : null,
        ].filter(Boolean));
        fascicolo.classList.add("lav__lato--aperto");
    }

    function chiudiFascicolo() {
        fascicolo.classList.remove("lav__lato--aperto");
    }

    /* --- schede in primo piano --- */

    const TESTE = { prova: "Nuova prova", deduzione: "Regge", chiusa: "Strada chiusa" };

    function disegnaScheda(prima) {
        const x = s.scheda;
        if (JSON.stringify(x) !== JSON.stringify(prima)) schedaDal = performance.now();
        velo.classList.toggle("live__velo--in-onda", Boolean(x));
        if (!x) return;             // il contenuto resta durante la dissolvenza
        const testa = x.tipo === "esito" ? (x.esito_tipo === "soluzione" ? "Soluzione" : "Ipotesi") : TESTE[x.tipo];
        const muta = !x.titolo && ["oggetto", "risultato", "risposta"].includes(x.tipo);
        scheda.className = `live__scheda live__scheda--${x.tipo}`;
        scheda.replaceChildren(...[
            testa ? crea("p", { class: "live__testa" }, testa) : null,
            x.immagine_id ? crea("img", { src: urlImmagine(x.immagine_id), alt: "", draggable: false }) : null,
            muta ? null : crea("h2", {}, titolo(x)),
            x.testo ? crea("p", { class: "live__testo" }, x.testo) : null,
            x.tipo === "oggetto" ? crea("p", { class: "live__domanda" }, "Cosa fate?") : null,
        ].filter(Boolean));
    }

    function chiudiScheda() {
        // Il secondo colpo di un doppio clic non deve chiudere la scheda appena comparsa
        if (s.scheda && performance.now() - schedaDal > 500) chiama("chiudi");
    }

    /* --- comandi --- */

    function chiudiArchivio() {
        consulta = false;
        if (quesitoAFuoco()) chiama("fuoco", { quesito_id: null });
        else disegnaArchivio();
    }

    /* Esc chiude una cosa alla volta, dalla più vicina a chi guarda */
    function indietro() {
        if (s.scheda) chiudiScheda();
        else if (fascicolo.classList.contains("lav__lato--aperto")) chiudiFascicolo();
        else if (s.tabellone && (consulta || quesitoAFuoco())) chiudiArchivio();
    }

    viste.scena.addEventListener("click", (e) => chiama("clic", { oggetti: palco.sotto(e) }));
    velo.addEventListener("click", chiudiScheda);
    fascicolo.addEventListener("click", chiudiFascicolo);
    id("chiudi-archivio").addEventListener("click", chiudiArchivio);
    id("apri-archivio").addEventListener("click", () => {
        chiudiFascicolo();
        consulta = true;
        disegnaArchivio();
    });
    id("zoom-meno").addEventListener("click", () => lavagna.zoom(1 / 1.3));
    id("zoom-piu").addEventListener("click", () => lavagna.zoom(1.3));
    id("zoom-tutto").addEventListener("click", () => lavagna.inquadra(true, true));
    document.addEventListener("keydown", (e) => {
        if (e.ctrlKey || e.metaKey || e.altKey || e.repeat) return;
        const vista = { 0: "sipario", 1: "scena", 2: "tabellone" }[e.key];
        if (vista) chiama("vista", { vista });
        else if (e.key === "Escape") indietro();
    });
    window.addEventListener("resize", () => { misura(); lavagna.inquadra(); });

    disegna();
    document.fonts.ready.then(() => { disegna(true); lavagna.inquadra(); });
    setTimeout(ascolta, OGNI);
})();
