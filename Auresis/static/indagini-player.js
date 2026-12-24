(function () {
    const SVG_NS = "http://www.w3.org/2000/svg";
    const RAW = JSON.parse(document.getElementById("indagini-player-data").textContent);
    const INDAGINE_ID = window.INDAGINI_PLAYER_CONFIG.indagineId;
    const POLL_MS = window.INDAGINI_PLAYER_CONFIG.pollMs;
    const {
        scenaNodo,
        nodiById,
        tutteLeScene: listaTutteLeScene,
        escapeHtml: escHtml,
        stellaPunti,
        nodoHaFigliScoperti: sharedNodoHaFigliScoperti,
        nodoRichiamato: sharedNodoRichiamato,
        calcolaLayoutGrafo,
        riquadroScena,
        rettNodo
    } = window.IndaginiShared;
    let SCENE_GIFS = RAW.scene_gifs || {};

    const siparioOverlay = document.getElementById("siparioOverlay");
    siparioOverlay.classList.toggle("attivo", !RAW.sipario_aperto);

    // --- Gestione sfondo scena ---
    const graphSceneBg = document.getElementById("graphSceneBg");
    const graphSceneOverlay = document.getElementById("graphSceneOverlay");

    let currentBgImg = null;
    let bgTimeout = null;
    let soloGifAttiva = false;

    // Lo sfondo cambia aspetto (niente oscuramento, intero, pixel netti) solo
    // insieme all'immagine nuova: così quello uscente non lampeggia in chiaro.
    function applicaSoloGifSfondo() {
        graphSceneBg.classList.toggle("solo-gif", soloGifAttiva);
    }

    // Entrata nella scena "solo GIF", come nei giochi a 16 bit: taglio netto
    // al nero, un attimo di buio e poi la GIF riemerge a 16 scatti di
    // luminosità, dati dal JS. La GIF si precarica durante il buio, così il
    // fade non parte su un'immagine ancora a metà.
    const FADE_PASSI = 16;
    let fadeTimer = null;

    function fermaFade16bit() {
        clearTimeout(fadeTimer);
        graphSceneBg.style.filter = "";
    }

    function fade16bit() {
        const ridotto = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
        const buio = ridotto ? 200 : 700;
        const passo = (ridotto ? 1300 : 2800) / FADE_PASSI;
        let livello = 0;
        graphSceneBg.style.filter = "brightness(0)";
        const scatto = () => {
            livello += 1;
            if (livello >= FADE_PASSI) {
                graphSceneBg.style.filter = "";
                return;
            }
            graphSceneBg.style.filter = `brightness(${livello / FADE_PASSI})`;
            fadeTimer = setTimeout(scatto, passo);
        };
        fadeTimer = setTimeout(scatto, buio + passo);
    }

    function entraSoloGif(rawUrl, targetUrl) {
        currentBgImg = targetUrl;
        clearTimeout(bgTimeout);
        fermaFade16bit();
        graphSceneBg.classList.add("taglio", "solo-gif");
        graphSceneBg.classList.remove("attivo");
        graphSceneOverlay.classList.remove("attivo");

        let partito = false;
        const parti = () => {
            if (partito || currentBgImg !== targetUrl) return;
            partito = true;
            graphSceneBg.style.backgroundImage = targetUrl;
            fade16bit();
            graphSceneBg.classList.add("attivo");
        };
        const pre = new Image();
        pre.onload = pre.onerror = parti;
        pre.src = rawUrl;
        // Rete lenta: dopo 2 s si parte comunque
        bgTimeout = setTimeout(parti, 2000);
    }

    function aggiornaSfondoScena(nuovaScena) {
        const img = SCENE_GIFS[String(nuovaScena)];
        const rawUrl = img || window.INDAGINI_PLAYER_CONFIG.defaultBackgroundUrl;
        const targetUrl = `url(${JSON.stringify(rawUrl)})`;

        if (soloGifAttiva && !graphSceneBg.classList.contains("solo-gif")) {
            entraSoloGif(rawUrl, targetUrl);
            return;
        }
        if (targetUrl === currentBgImg) { applicaSoloGifSfondo(); return; }
        currentBgImg = targetUrl;

        clearTimeout(bgTimeout);
        // Uscita dal "solo GIF" (o cambio normale): torna la dissolvenza solita
        fermaFade16bit();
        graphSceneBg.classList.remove("taglio");

        if (graphSceneBg.classList.contains("attivo")) {
            // Svanisce a nero (durata 0.6s) prima di caricare la nuova
            graphSceneBg.classList.remove("attivo");
            bgTimeout = setTimeout(() => {
                if (currentBgImg === targetUrl) {
                    graphSceneBg.style.backgroundImage = targetUrl;
                    applicaSoloGifSfondo();
                    graphSceneBg.classList.add("attivo");
                    graphSceneOverlay.classList.add("attivo");
                }
            }, 600);
        } else {
            graphSceneBg.style.backgroundImage = targetUrl;
            applicaSoloGifSfondo();
            graphSceneBg.classList.add("attivo");
            graphSceneOverlay.classList.add("attivo");
        }
    }
    // --- Lista "Da esaminare" ---
    // Il server manda solo le etichette player-safe della scena corrente
    // (mai titoli o descrizioni), già raggruppate e con lo stato esaminato.
    const esploraBox = document.getElementById("playerEsplora");
    const esploraLista = document.getElementById("playerEsploraLista");
    let puntiPrecedenti = null; // {etichetta: esaminato} dell'ultimo render

    // Restituisce true se la lista è cambiata (e con lei il suo ingombro)
    function aggiornaPuntiInteresse(voci) {
        voci = voci || [];
        const attuali = {};
        voci.forEach(v => { attuali[v.etichetta] = v.esaminato; });
        const etichette = Object.keys(attuali);
        if (puntiPrecedenti) {
            const vecchie = Object.keys(puntiPrecedenti);
            const identiche = vecchie.length === etichette.length &&
                etichette.every(e => puntiPrecedenti[e] === attuali[e]);
            if (identiche) return false;
        }
        // Lista nuova (primo caricamento o cambio scena): le voci entrano in
        // sequenza. Stessa lista: si anima solo il tratto su quelle appena esaminate.
        const listaNuova = !puntiPrecedenti ||
            etichette.some(e => !(e in puntiPrecedenti)) ||
            Object.keys(puntiPrecedenti).some(e => !(e in attuali));

        esploraLista.innerHTML = "";
        voci.forEach((v, i) => {
            const li = document.createElement("li");
            li.className = "player-esplora__voce";
            // Il tratto che barra la voce segue il testo riga per riga: serve uno span
            const testo = document.createElement("span");
            testo.className = "player-esplora__testo";
            testo.textContent = v.etichetta;
            li.appendChild(testo);
            if (v.esaminato) {
                li.classList.add("player-esplora__voce--esaminata");
                if (!listaNuova && puntiPrecedenti[v.etichetta] === false) {
                    li.classList.add("player-esplora__voce--appena");
                }
            }
            if (listaNuova) {
                li.classList.add("player-esplora__voce--entra");
                li.style.animationDelay = `${120 + i * 70}ms`;
            }
            esploraLista.appendChild(li);
        });
        esploraBox.hidden = voci.length === 0;
        esploraBox.classList.toggle("player-esplora--completa", voci.length > 0 && voci.every(v => v.esaminato));
        puntiPrecedenti = attuali;
        return true;
    }

    aggiornaPuntiInteresse(RAW.punti_interesse);

    // --- Spunti di conversazione ---
    const spunti = window.IndaginiSpunti.crea(document.getElementById("playerSpunti"));
    spunti.aggiorna(RAW.spunti);

    // --- Scena "solo GIF" ---
    // Il server spegne già lista, orologio e lavagna; qui si nasconde il
    // resto dell'HUD e lo sfondo resta da solo a schermo intero.
    const playerWrapper = document.querySelector(".player-wrapper");
    let rientroTimer = null;
    // Restituisce true se si è entrati o usciti
    function aggiornaSoloGif(attiva) {
        const prima = soloGifAttiva;
        soloGifAttiva = Boolean(attiva);
        clearTimeout(rientroTimer);
        playerWrapper.classList.toggle("player--rientro", prima && !soloGifAttiva);
        rientroTimer = setTimeout(() => playerWrapper.classList.remove("player--rientro"), 1100);
        playerWrapper.classList.toggle("player--solo-gif", Boolean(attiva));
        // Anche barra laterale e palette comandi del sito: in screenshare
        // deve vedersi soltanto la GIF.
        document.documentElement.classList.toggle("player-solo-gif", Boolean(attiva));
        return prima !== soloGifAttiva;
    }
    aggiornaSoloGif(RAW.solo_gif);

    // --- Orologio di scena ---
    const orologio = window.IndaginiOrologio.crea(document.getElementById("orologioScena"), {
        suSirena: () => riproduciSfx(window.INDAGINI_PLAYER_CONFIG.sfx.sirena),
    });
    orologio.aggiorna(RAW.orologio, RAW.scena_corrente);

    // --- Alba: il tempo della partita, nella luce dello sfondo ---
    const alba = window.IndaginiOrologio.creaLuce(document.querySelector(".player-graph"), {
        suPasso: () => riproduciSfx(window.INDAGINI_PLAYER_CONFIG.sfx.sirena),
    });
    alba.aggiorna(RAW.alba);

    // Misure solo di questa vista: devono restare leggibili in uno streaming
    // compresso (la vista live ha le sue)
    const NODE_W = 240;
    const NODE_H = 84;
    const SCALA_MAX = 1.6;
    const ORO = "#C9A35C", ORO_SPENTO = "#9C7A3C";
    const PAD = 40;
    const GHOST_GAP = 90;
    const GHOST_R = 28;
    const ARROW_AMB_LEN = 80;
    const RIV_R = Math.round(NODE_H * 1.8);
    const RIV_r = Math.round(RIV_R * 0.42);
    const BOX_PAD = 22;
    const BOX_TITLE_H = 24;
    const DIM_LAYOUT = {
        nodeW: NODE_W, nodeH: NODE_H, pad: PAD, rivR: RIV_R,
        ghostGap: GHOST_GAP, ghostR: GHOST_R, boxPad: BOX_PAD, boxTitleH: BOX_TITLE_H,
    };

    // --- Stato corrente (ricostruito dal server) ---
    let scopertiIds = new Set(RAW.scoperti_ids.map(Number));
    let scenaCorrente = RAW.scena_corrente ?? 1;

    // Costruisci statiCorrente dai dati iniziali
    let statiCorrente = {};
    const NODI = RAW.nodi;
    const COLL = RAW.collegamenti;
    const nodoById = nodiById(NODI);

    function ricalcolaStati(scopertiSet, scena) {
        const stati = {};
        NODI.forEach(n => {
            const nid = n.id;
            // Uno scoperto resta tale anche tornando a una scena precedente
            if (scopertiSet.has(nid)) {
                stati[nid] = "SCOPERTO";
            } else if (scena !== null && scenaNodo(n) > scena) {
                stati[nid] = "ASSENTE";
            } else {
                stati[nid] = "BLOCCATO_VISIBILE";
            }
        });
        return stati;
    }

    statiCorrente = ricalcolaStati(scopertiIds, scenaCorrente);

    // --- Tutte le scene ---
    const tutteLeScene = listaTutteLeScene(NODI);

    // ----------------------------------------------------------------
    // Pannello dettaglio nodo (versione player, senza badge sblocco)
    // ----------------------------------------------------------------
    let nodoDetailId = null;
    const detailPanel = document.getElementById("playerDetail");
    const detailInner = document.getElementById("playerDetailInner");
    const detailClose = document.getElementById("playerDetailClose");

    function apriDettaglio(n) {
        nodoDetailId = n.id;
        const scena = Math.floor(n.numero_nodo / 10);

        let html = `
            <p class="player-detail__scena">Scena ${scena}</p>
            <h2 class="player-detail__titolo">${escHtml(n.titolo)}</h2>`;

        if (n.immagine_url) {
            html += `<img class="player-detail__img" src="${escHtml(n.immagine_url)}"
                          alt="${escHtml(n.titolo)}" loading="lazy">`;
        }

        if (n.descrizione) {
            html += `<hr class="player-detail__divider">
                     <p class="player-detail__desc">${escHtml(n.descrizione)}</p>`;
        }

        detailInner.innerHTML = html;
        detailPanel.classList.add("aperto");
    }

    function chiudiDettaglio() {
        nodoDetailId = null;
        detailPanel.classList.remove("aperto");
    }

    detailClose.addEventListener("click", chiudiDettaglio);

    // ----------------------------------------------------------------
    // Dagre layout — SOLO sui nodi visibili, ricalcolato a ogni render.
    // Se i nodi non ancora scoperti tenessero il loro posto, il grafo
    // mostrerebbe i buchi (e quindi quanti indizi mancano): qui la scena
    // resta sempre compatta e i nodi già presenti scivolano nelle nuove
    // posizioni quando ne arriva uno.
    // ----------------------------------------------------------------
    let g = null;

    function calcolaLayout() {
        return calcolaLayoutGrafo(NODI.filter(nodoDovrebbeEssereVisibile), COLL, DIM_LAYOUT);
    }

    // ----------------------------------------------------------------
    // SVG e gruppi
    // ----------------------------------------------------------------
    const svg = document.getElementById("playerSvg");
    const root = document.getElementById("playerG");

    const scenesGroup = document.createElementNS(SVG_NS, "g");
    scenesGroup.id = "scenesGroup";
    root.appendChild(scenesGroup);

    const edgesGroup = document.createElementNS(SVG_NS, "g");
    edgesGroup.id = "edgesGroup";
    root.appendChild(edgesGroup);

    const nodesGroup = document.createElementNS(SVG_NS, "g");
    nodesGroup.id = "nodesGroup";
    root.appendChild(nodesGroup);

    // ----------------------------------------------------------------
    // Pan e zoom
    // ----------------------------------------------------------------
    const movimentoRidotto = () => window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    const PZ_MIN = 0.15, PZ_MAX = 4;
    let pz = { tx: 0, ty: 0, s: 1 };
    let pzInit = false;
    // Dopo un pan/zoom a mano la vista resta dove l'ha messa il master, fino al
    // prossimo indizio, al cambio di scena o a un doppio clic sullo sfondo
    let pzManuale = false;

    function applyPZ(animato) {
        root.style.transition = animato && !movimentoRidotto() ? "transform 0.8s cubic-bezier(0.4, 0, 0.2, 1)" : "none";
        root.style.transform = `translate(${pz.tx}px, ${pz.ty}px) scale(${pz.s})`;
    }

    svg.addEventListener("wheel", e => {
        e.preventDefault();
        const rect = svg.getBoundingClientRect();
        const mx = e.clientX - rect.left;
        const my = e.clientY - rect.top;
        const factor = e.deltaY < 0 ? 1.12 : 1 / 1.12;
        const ns = Math.max(PZ_MIN, Math.min(PZ_MAX, pz.s * factor));
        pz.tx = mx - (mx - pz.tx) * (ns / pz.s);
        pz.ty = my - (my - pz.ty) * (ns / pz.s);
        pz.s = ns;
        pzManuale = true;
        applyPZ();
    }, { passive: false });

    let pzDrag = false, pzDragStart = null, pzDragMoved = false;
    svg.addEventListener("mousedown", e => {
        if (e.button !== 0) return;
        pzDrag = true; pzDragMoved = false;
        pzDragStart = { x: e.clientX - pz.tx, y: e.clientY - pz.ty };
        svg.style.cursor = "grabbing";
    });
    window.addEventListener("mousemove", e => {
        if (!pzDrag) return;
        const nx = e.clientX - pzDragStart.x;
        const ny = e.clientY - pzDragStart.y;
        if (!pzDragMoved && (Math.abs(nx - pz.tx) > 3 || Math.abs(ny - pz.ty) > 3)) {
            pzDragMoved = true;
            pzManuale = true;
        }
        pz.tx = nx; pz.ty = ny;
        applyPZ();
    });
    window.addEventListener("mouseup", () => {
        pzDrag = false;
        svg.style.cursor = "";
    });
    svg.addEventListener("click", e => {
        if (pzDragMoved) { e.stopPropagation(); pzDragMoved = false; }
    }, true);
    svg.addEventListener("dblclick", e => {
        if (e.target.closest(".g-node")) return;
        pzManuale = false;
        aggiornaSVG(true);
    });
    let ridimensionaTimer = null;
    // Cambia la finestra, oppure il pannello del dettaglio le ruba spazio
    new ResizeObserver(() => {
        clearTimeout(ridimensionaTimer);
        ridimensionaTimer = setTimeout(() => aggiornaSVG(true), 150);
    }).observe(svg.parentElement);

    // ----------------------------------------------------------------
    // Helper stato nodo (PLAYER: mostra solo SCOPERTO)
    // ----------------------------------------------------------------
    function nodoHaFigliScoperti(nodoId) {
        return sharedNodoHaFigliScoperti(nodoId, COLL, statiCorrente, nodoById, scenaCorrente);
    }

    // Player: mostra SOLO nodi scoperti (nessun nodo bloccato visibile)
    function nodoDovrebbeEssereVisibile(n) {
        const stato = statiCorrente[n.id];
        if (stato !== "SCOPERTO") return false;
        const scena = scenaNodo(n);
        if (scena <= scenaCorrente - 2) {
            return nodoHaFigliScoperti(n.id);
        }
        return true;
    }

    function nodoRichiamato(n) {
        return sharedNodoRichiamato(n, scenaCorrente, COLL, statiCorrente, nodoById);
    }

    // ----------------------------------------------------------------
    // Titoli su più righe
    // ----------------------------------------------------------------
    const penna = document.createElement("canvas").getContext("2d");

    // Prova le misure in ordine e si ferma alla prima in cui il titolo sta
    // intero; se non basta nemmeno l'ultima, lo tronca lì.
    // misure: [{corpo, righe}]  ->  {corpo, righe: [testo]}
    function impaginaTitolo(testo, larghezza, peso, misure) {
        let esito = null;
        for (const m of misure) {
            penna.font = `${peso} ${m.corpo}px Fraunces, serif`;
            const ciSta = t => penna.measureText(t).width <= larghezza;
            const righe = [""];
            let intero = true;
            testo.trim().split(/\s+/).forEach(parola => {
                const riga = righe[righe.length - 1];
                const prova = riga ? `${riga} ${parola}` : parola;
                if (ciSta(prova)) righe[righe.length - 1] = prova;
                else if (riga) righe.push(parola);
                else righe[righe.length - 1] = parola;
                if (!ciSta(righe[righe.length - 1])) intero = false;
            });
            esito = { corpo: m.corpo, righe };
            if (intero && righe.length <= m.righe) return esito;
            if (m !== misure[misure.length - 1]) continue;
            const resto = righe.slice(m.righe - 1).join(" ");
            esito.righe = righe.slice(0, m.righe - 1).concat(resto).map(r => {
                if (ciSta(r)) return r;
                while (r && !ciSta(r + "…")) r = r.slice(0, -1);
                return r.trimEnd() + "…";
            });
        }
        return esito;
    }

    function disegnaTitolo(padre, x, y, colore, peso, titolo) {
        const passo = titolo.corpo * 1.18;
        const t = document.createElementNS(SVG_NS, "text");
        t.setAttribute("text-anchor", "middle");
        t.setAttribute("font-family", "Fraunces, serif");
        t.setAttribute("font-size", titolo.corpo); t.setAttribute("font-weight", peso);
        t.setAttribute("fill", colore);
        titolo.righe.forEach((riga, i) => {
            const r = document.createElementNS(SVG_NS, "tspan");
            r.setAttribute("x", x);
            // 0.34 em: dalla linea di base al centro ottico delle lettere
            r.setAttribute("y", y + (i - (titolo.righe.length - 1) / 2) * passo + titolo.corpo * 0.34);
            r.textContent = riga;
            t.appendChild(r);
        });
        padre.appendChild(t);
    }

    // ----------------------------------------------------------------
    // Helpers rivelazione
    // ----------------------------------------------------------------
    function renderStellaScoperta(gEl, pos, n) {
        const poly = document.createElementNS(SVG_NS, "polygon");
        poly.setAttribute("points", stellaPunti(pos.x, pos.y, RIV_R, RIV_r, 9));
        poly.setAttribute("fill", "#3D0F0F");
        poly.setAttribute("stroke", "#8A3A3A");
        poly.setAttribute("stroke-width", "2.5");
        gEl.appendChild(poly);
        disegnaTitolo(gEl, pos.x, pos.y, "#F0B0A0", 700,
            impaginaTitolo(n.titolo, RIV_R * 1.2, 700, [{ corpo: 20, righe: 2 }, { corpo: 17, righe: 3 }]));
    }

    function creaGhostQuery(pos, animato, startOffsetX) {
        const gGhost = document.createElementNS(SVG_NS, "g");
        const ox = startOffsetX !== undefined ? startOffsetX : NODE_W / 2;
        const x1 = pos.x + ox, y1 = pos.y;
        const x2 = pos.x + ox + GHOST_GAP, y2 = pos.y;

        const linea = document.createElementNS(SVG_NS, "line");
        linea.setAttribute("x1", x1); linea.setAttribute("y1", y1);
        linea.setAttribute("x2", x2 - GHOST_R); linea.setAttribute("y2", y2);
        linea.setAttribute("stroke", "#5A1F1F"); linea.setAttribute("stroke-width", "1.5");
        linea.setAttribute("stroke-dasharray", "6 4");
        linea.setAttribute("marker-end", "url(#arrowhead-ghost)");
        if (animato) {
            linea.classList.add("ghost-linea");
            const len = GHOST_GAP - GHOST_R;
            linea.setAttribute("stroke-dasharray", `${len} ${len}`);
            linea.setAttribute("stroke-dashoffset", len);
        } else {
            linea.setAttribute("opacity", "0.5");
        }
        gGhost.appendChild(linea);

        const cerchio = document.createElementNS(SVG_NS, "circle");
        cerchio.setAttribute("cx", x2); cerchio.setAttribute("cy", y2);
        cerchio.setAttribute("r", GHOST_R);
        cerchio.setAttribute("fill", "#0F0D0B"); cerchio.setAttribute("stroke", "#5A1F1F");
        cerchio.setAttribute("stroke-width", "1.5"); cerchio.setAttribute("stroke-dasharray", "4 3");
        if (animato) cerchio.classList.add("ghost-q"); else cerchio.setAttribute("opacity", "0.5");
        gGhost.appendChild(cerchio);

        const tQ = document.createElementNS(SVG_NS, "text");
        tQ.setAttribute("x", x2); tQ.setAttribute("y", y2 + 1);
        tQ.setAttribute("text-anchor", "middle"); tQ.setAttribute("dominant-baseline", "middle");
        tQ.setAttribute("font-family", "Fraunces, serif"); tQ.setAttribute("font-size", "24");
        tQ.setAttribute("font-weight", "600"); tQ.setAttribute("fill", "#5A1F1F");
        if (animato) tQ.classList.add("ghost-q"); else tQ.setAttribute("opacity", "0.5");
        tQ.textContent = "?";
        gGhost.appendChild(tQ);
        return gGhost;
    }

    // ----------------------------------------------------------------
    // Crea elemento SVG nodo (PLAYER: solo stato SCOPERTO)
    // ----------------------------------------------------------------
    // Le miniature si riusano da un ridisegno all'altro, così non lampeggiano
    const miniature = new Map(); // "id url" -> <image>, oppure null se non si carica
    function miniatura(n) {
        const chiave = `${n.id} ${n.immagine_url}`;
        if (!miniature.has(chiave)) {
            const img = document.createElementNS(SVG_NS, "image");
            img.setAttribute("width", NODE_H - 2); img.setAttribute("height", NODE_H - 2);
            img.setAttribute("preserveAspectRatio", "xMidYMid slice");
            // Se non si carica, il titolo si riprende tutta la carta
            img.addEventListener("error", () => { miniature.set(chiave, null); renderTutti(); });
            img.setAttribute("href", n.immagine_url);
            miniature.set(chiave, img);
        }
        return miniature.get(chiave);
    }

    function creaElementoNodo(n, animClass) {
        const pos = g.node(String(n.id));
        if (!pos) return null;
        const x = pos.x - NODE_W / 2, y = pos.y - NODE_H / 2;
        const gEl = document.createElementNS(SVG_NS, "g");
        gEl.classList.add("g-node");
        if (animClass) gEl.classList.add(animClass);
        gEl.dataset.id = n.id;
        gEl.setAttribute("transform-origin", `${pos.x} ${pos.y}`);

        const isRiv = n.tipo_speciale === "rivelazione";
        const isRich = nodoRichiamato(n);

        // Click su nodo → pannello dettaglio
        gEl.style.cursor = "pointer";
        gEl.addEventListener("click", () => {
            if (nodoDetailId === n.id) { chiudiDettaglio(); return; }
            apriDettaglio(n);
        });

        if (isRiv) {
            renderStellaScoperta(gEl, pos, n);
            gEl._ghostDaAggiungere = creaGhostQuery(pos, false, RIV_R);
        } else {
            const rect = document.createElementNS(SVG_NS, "rect");
            rect.setAttribute("x", x); rect.setAttribute("y", y);
            rect.setAttribute("width", NODE_W); rect.setAttribute("height", NODE_H);
            rect.setAttribute("rx", 4);
            rect.setAttribute("fill", "#1E1A14"); rect.setAttribute("stroke", ORO_SPENTO);
            rect.setAttribute("stroke-width", "1.5");
            gEl.appendChild(rect);

            // Niente numero del nodo: i salti (#11, #16…) direbbero quanti indizi mancano

            const foto = n.immagine_url ? miniatura(n) : null;
            if (foto) {
                foto.setAttribute("x", x + 1); foto.setAttribute("y", y + 1);
                gEl.appendChild(foto);
            }
            const spazio = foto ? NODE_W - NODE_H : NODE_W;
            disegnaTitolo(gEl, x + NODE_W - spazio / 2, pos.y, "#E8E2D5", 600,
                impaginaTitolo(n.titolo, spazio - 22, 600, [{ corpo: 20, righe: 2 }, { corpo: 17, righe: 3 }, { corpo: 15, righe: 4 }]));

            // Etichetta scena di provenienza per nodi richiamati
            if (isRich) {
                const lbl = document.createElementNS(SVG_NS, "text");
                lbl.setAttribute("x", x + 4); lbl.setAttribute("y", y - 5);
                lbl.setAttribute("font-family", "JetBrains Mono, monospace");
                lbl.setAttribute("font-size", "11");
                lbl.setAttribute("fill", ORO_SPENTO);
                lbl.setAttribute("letter-spacing", "0.04em");
                lbl.textContent = `da S.${scenaNodo(n)}`;
                gEl.appendChild(lbl);
            }
        }
        return gEl;
    }

    // ----------------------------------------------------------------
    // Frecce (solo tra nodi scoperti e visibili)
    // ----------------------------------------------------------------
    function disegnaFrecce(animEdgeSet, spostati) {
        edgesGroup.innerHTML = "";
        // Un filo compare quando i due capi sono arrivati
        const aggiungi = (filo, a, b) => {
            filo.dataset.a = a; filo.dataset.b = b;
            if (primoPiano.attende(a) || primoPiano.attende(b)) {
                filo.style.opacity = "0";
                filo.classList.remove("edge-new"); // la prende quando compare
            }
            edgesGroup.appendChild(filo);
        };

        NODI.forEach(n => {
            if (statiCorrente[n.id] !== "SCOPERTO") return;
            if (!nodoDovrebbeEssereVisibile(n)) return;
            if (n.tipo_speciale === "rivelazione") return;

            const pos = g.node(String(n.id));
            if (!pos) return;

            if (!nodoHaFigliScoperti(n.id)) {
                // Freccia ambigua
                const x1 = pos.x + NODE_W / 2;
                const y1 = pos.y;
                const linea = document.createElementNS(SVG_NS, "line");
                linea.setAttribute("x1", x1); linea.setAttribute("y1", y1);
                linea.setAttribute("x2", x1 + ARROW_AMB_LEN); linea.setAttribute("y2", y1);
                linea.setAttribute("stroke", ORO_SPENTO);
                linea.setAttribute("stroke-opacity", "0.45");
                linea.setAttribute("stroke-width", "2");
                linea.setAttribute("marker-end", "url(#arrowhead-aperta)");
                aggiungi(linea, n.id, n.id);
            } else {
                // Archi reali verso figli scoperti
                COLL.forEach(c => {
                    if (c.nodo_genitore_id !== n.id) return;
                    if (statiCorrente[c.nodo_figlio_id] !== "SCOPERTO") return;
                    const figlio = nodoById[c.nodo_figlio_id];
                    if (!figlio || !nodoDovrebbeEssereVisibile(figlio)) return;

                    const edge = g.edge(String(c.nodo_genitore_id), String(c.nodo_figlio_id));
                    if (!edge || !edge.points) return;
                    const pts = edge.points.map(p => `${p.x},${p.y}`).join(" L ");
                    const path = document.createElementNS(SVG_NS, "path");
                    path.setAttribute("d", `M ${pts}`);
                    path.setAttribute("fill", "none");
                    path.setAttribute("stroke", ORO);
                    path.setAttribute("stroke-width", "2");
                    path.setAttribute("marker-end", "url(#arrowhead)");
                    const edgeKey = `${c.nodo_genitore_id}-${c.nodo_figlio_id}`;
                    if (animEdgeSet && animEdgeSet.has(edgeKey)) {
                        path.classList.add("edge-new");
                        if (spostati) path.style.animationDelay = "0.7s";
                    }
                    aggiungi(path, n.id, figlio.id);
                });
            }
        });
    }

    // ----------------------------------------------------------------
    // Macroriquadri di scena
    // ----------------------------------------------------------------
    const sceneEls = {}; // scena -> {rect, label}: riusati perché il riquadro si allarghi/stringa con transizione

    function disegnaScene() {
        const disegnate = new Set();
        tutteLeScene.forEach(scena => {
            const membri = NODI
                .filter(n => scenaNodo(n) === scena && nodoDovrebbeEssereVisibile(n))
                .map(n => g.node(String(n.id)))
                .filter(Boolean);
            // Player: mostra il riquadro scena SOLO se ci sono nodi scoperti dentro
            const box = riquadroScena(membri, DIM_LAYOUT);
            if (!box) return;
            disegnate.add(scena);

            const isCorrente = scena === scenaCorrente;
            const isChiusa = scena < scenaCorrente;

            const bx = box.x, by = box.y, bw = box.w, bh = box.h;

            let els = sceneEls[scena];
            if (!els) {
                const rect = document.createElementNS(SVG_NS, "rect");
                rect.classList.add("scena-box");
                rect.setAttribute("rx", 6);
                const label = document.createElementNS(SVG_NS, "text");
                label.classList.add("scena-box__label");
                label.setAttribute("x", 0); label.setAttribute("y", 0);
                label.setAttribute("font-family", "JetBrains Mono, monospace");
                label.setAttribute("font-size", "13");
                label.setAttribute("letter-spacing", "0.08em");
                label.textContent = `SCENA ${scena}`;
                els = sceneEls[scena] = { rect, label };
                scenesGroup.appendChild(rect);
                scenesGroup.appendChild(label);
            }
            const { rect, label } = els;
            // Attributi per il layout, proprietà CSS per la transizione
            [["x", bx], ["y", by], ["width", bw], ["height", bh]].forEach(([k, v]) => {
                rect.setAttribute(k, v);
                rect.style[k] = `${v}px`;
            });
            rect.setAttribute("fill", isChiusa ? "#08070A" : "none");
            rect.setAttribute("stroke", isCorrente ? "#5C5040" : "#221E18");
            rect.setAttribute("stroke-width", isCorrente ? "1.5" : "1");
            rect.setAttribute("stroke-dasharray", isChiusa ? "none" : "4 3");
            rect.setAttribute("opacity", isChiusa ? "0.7" : "1");
            label.style.transform = `translate(${bx + 12}px, ${by + 20}px)`;
            label.setAttribute("fill", isCorrente ? ORO : "#6E5C3C");
        });
        Object.keys(sceneEls).forEach(k => {
            if (disegnate.has(Number(k))) return;
            sceneEls[k].rect.remove();
            sceneEls[k].label.remove();
            delete sceneEls[k];
        });
    }

    // ----------------------------------------------------------------
    // Dimensioni SVG
    // ----------------------------------------------------------------
    // Ingombro di tutto ciò che si vede: carte, stelle col fantasma, frecce
    // ambigue e riquadri di scena, più il margine PAD.
    function ingombroContenuto() {
        let x1 = Infinity, y1 = Infinity, x2 = -Infinity, y2 = -Infinity;
        const rett = [];
        const allarga = r => {
            rett.push(r);
            x1 = Math.min(x1, r.x1); y1 = Math.min(y1, r.y1);
            x2 = Math.max(x2, r.x2); y2 = Math.max(y2, r.y2);
        };
        const perScena = {};
        NODI.forEach(n => {
            if (!nodoDovrebbeEssereVisibile(n)) return;
            const pos = g.node(String(n.id));
            if (!pos) return;
            const r = rettNodo(pos);
            if (statiCorrente[n.id] === "SCOPERTO" && n.tipo_speciale !== "rivelazione" && !nodoHaFigliScoperti(n.id))
                r.x2 = Math.max(r.x2, pos.x + NODE_W / 2 + ARROW_AMB_LEN);
            allarga(r);
            (perScena[scenaNodo(n)] = perScena[scenaNodo(n)] || []).push(pos);
        });
        Object.values(perScena).forEach(membri => {
            const b = riquadroScena(membri, DIM_LAYOUT);
            allarga({ x1: b.x, y1: b.y, x2: b.x + b.w, y2: b.y + b.h });
        });
        if (x1 === Infinity) return { x: 0, y: 0, w: 200 + PAD, h: 300 + PAD * 2, rett };
        return { x: x1 - PAD, y: y1 - PAD, w: x2 - x1 + PAD * 2, h: y2 - y1 + PAD * 2, rett };
    }

    // Dove può stare la bacheca: tutto lo schermo, oppure di fianco o sopra alla
    // lista "Da esaminare" e di fianco o sotto al biglietto degli spunti.
    function areeLibere(W, H, lista, biglietto) {
        const perLista = lista ? [{}, { x1: lista.x2 }, { y2: lista.y1 }] : [{}];
        const perBiglietto = biglietto ? [{}, { x2: biglietto.x1 }, { y1: biglietto.y2 }] : [{}];
        const aree = [];
        perLista.forEach(a => perBiglietto.forEach(b => {
            const area = Object.assign({ x1: 0, y1: 0, x2: W, y2: H }, a, b);
            if (area.x2 - area.x1 >= W * 0.45 && area.y2 - area.y1 >= H * 0.25) aree.push(area);
        }));
        return aree;
    }

    function aggiornaSVG(forceRefit) {
        if (pzInit && (!forceRefit || pzManuale)) return;
        const svgRect = svg.getBoundingClientRect();
        // Scena "solo GIF": il grafo non ha misure, si riadatta all'uscita
        if (!svgRect.width || !svgRect.height) return;
        const animato = pzInit;
        const c = ingombroContenuto();
        const relativo = r => ({
            x1: r.left - svgRect.left, y1: r.top - svgRect.top,
            x2: r.right - svgRect.left, y2: r.bottom - svgRect.top
        });
        const lista = esploraBox.offsetWidth ? relativo(esploraBox.getBoundingClientRect()) : null;
        const b = spunti.ingombro();
        const biglietto = b ? relativo(b) : null;
        const coperti = v => c.rett.filter(r => [lista, biglietto].some(o => o &&
            v.tx + r.x1 * v.s < o.x2 && v.tx + r.x2 * v.s > o.x1 &&
            v.ty + r.y1 * v.s < o.y2 && v.ty + r.y2 * v.s > o.y1)).length;
        const adatta = area => {
            const w = area.x2 - area.x1, h = area.y2 - area.y1;
            const s = Math.min(w / c.w, h / c.h, SCALA_MAX);
            return {
                s,
                tx: area.x1 + (w - c.w * s) / 2 - c.x * s,
                ty: area.y1 + Math.max(0, (h - c.h * s) / 2) - c.y * s
            };
        };
        // Vince la vista che copre meno; a parità, la più grande
        pz = areeLibere(svgRect.width, svgRect.height, lista, biglietto).map(adatta)
            .map(v => ({ v, n: coperti(v) }))
            .reduce((m, x) => (x.n < m.n || (x.n === m.n && x.v.s > m.v.s) ? x : m)).v;
        applyPZ(animato);
        // Un fit fatto su un grafo vuoto (es. pagina aperta sulla scena
        // lavagna) non vale: si rifà quando compare il primo nodo.
        pzInit = NODI.some(nodoDovrebbeEssereVisibile);
        primoPiano.riposiziona();
    }
    spunti.suCambio = () => { if (pzInit) aggiornaSVG(true); };

    // ----------------------------------------------------------------
    // Render completo
    // ----------------------------------------------------------------
    // Nodo già in scena spostato dal nuovo layout: parte dalla vecchia
    // posizione e scivola nella nuova (FLIP su un gruppo contenitore, così
    // non interferisce con le animazioni del nodo stesso).
    function avvolgiSpostamento(el, prima, ora) {
        const dx = prima.x - ora.x, dy = prima.y - ora.y;
        if (Math.abs(dx) < 0.5 && Math.abs(dy) < 0.5) return el;
        const wrap = document.createElementNS(SVG_NS, "g");
        wrap.classList.add("g-node-sposta");
        wrap.style.transform = `translate(${dx}px, ${dy}px)`;
        wrap.appendChild(el);
        requestAnimationFrame(() => requestAnimationFrame(() => { wrap.style.transform = ""; }));
        return wrap;
    }

    let frecceTimer = null;

    function renderTutti(animRevealed, animEdgeSet, recallIds) {
        const posPrecedenti = {};
        if (g) g.nodes().forEach(id => {
            const p = g.node(id);
            if (p && !id.startsWith("__")) posPrecedenti[id] = { x: p.x, y: p.y };
        });
        g = calcolaLayout();
        const spostati = Object.keys(posPrecedenti).some(id => {
            const p = g.node(id);
            return p && (Math.abs(p.x - posPrecedenti[id].x) > 0.5 || Math.abs(p.y - posPrecedenti[id].y) > 0.5);
        });

        nodesGroup.innerHTML = "";
        const ghostsDaAggiungere = [];

        NODI.forEach(n => {
            if (!nodoDovrebbeEssereVisibile(n)) return;
            let animClass = null;
            if (animRevealed && animRevealed.has(n.id)) animClass = "g-node-arriva";
            else if (recallIds && recallIds.has(n.id)) animClass = "g-node-richiamato";
            const el = creaElementoNodo(n, animClass);
            if (!el) return;
            // Chi arriva aspetta che gli altri (e il riquadro) gli abbiano fatto posto
            if (animClass) el.style.animationDelay = "0.45s";
            // La carta c'è già, ma si vede solo quando il primo piano è atterrato
            const inArrivo = primoPiano.attende(n.id);
            if (inArrivo) el.style.opacity = "0";
            const prima = posPrecedenti[String(n.id)];
            const wrapped = prima ? avvolgiSpostamento(el, prima, g.node(String(n.id))) : el;
            nodesGroup.appendChild(wrapped);
            if (el._ghostDaAggiungere && !inArrivo) {
                if (wrapped !== el) wrapped.appendChild(el._ghostDaAggiungere);
                else ghostsDaAggiungere.push(el._ghostDaAggiungere);
            }
        });

        ghostsDaAggiungere.forEach(gh => nodesGroup.appendChild(gh));
        disegnaScene();
        disegnaFrecce(animEdgeSet, spostati);
        // Le frecce sono già nelle posizioni nuove: compaiono a spostamento finito
        clearTimeout(frecceTimer);
        if (spostati) {
            edgesGroup.style.transition = "none";
            edgesGroup.style.opacity = "0";
            frecceTimer = setTimeout(() => {
                edgesGroup.style.transition = "opacity 0.4s ease";
                edgesGroup.style.opacity = "";
            }, 700);
        } else {
            edgesGroup.style.opacity = "";
        }
        aggiornaSVG(true);
    }

    // ----------------------------------------------------------------
    // SFX helper
    // ----------------------------------------------------------------
    function riproduciSfx(path) {
        try {
            const audio = new Audio(path);
            audio.volume = 0.5; // Dimezza il volume di default
            audio.play().catch(e => console.warn("SFX non riproducibile:", e));
        } catch (e) {
            console.warn("SFX non riproducibile:", e);
        }
    }

    // ----------------------------------------------------------------
    // Primo piano dell'indizio appena scoperto (indagini-primo-piano.js)
    // ----------------------------------------------------------------
    const grafoBox = document.querySelector(".player-graph");
    const lavagnaAperta = () => grafoBox.classList.contains("lavagna-aperta");
    const primoPiano = window.IndaginiPrimoPiano.crea(document.getElementById("primoPiano"), {
        arrivo: n => {
            const pos = nodoDovrebbeEssereVisibile(n) && g.node(String(n.id));
            if (!pos) return null;
            const larghezza = n.tipo_speciale === "rivelazione" ? RIV_R * 2.3 : NODE_W;
            return { x: pz.tx + pos.x * pz.s, y: pz.ty + pos.y * pz.s, larghezza: larghezza * pz.s };
        },
        suInizio: suonaScoperta,
        suArrivo: mostraArrivata,
    });
    // La lavagna si apre anche col pulsante, senza passare dal polling: chi la
    // sta guardando non deve vedere né il primo piano né il suo volo. Quando la
    // chiude, il prossimo aspetta che se ne sia andata.
    let lavagnaPrima = false;
    new MutationObserver(() => {
        if (lavagnaAperta() === lavagnaPrima) return;
        lavagnaPrima = !lavagnaPrima;
        if (lavagnaPrima) primoPiano.chiudi();
        else primoPiano.attendi(1350);
    }).observe(grafoBox, { attributes: true, attributeFilter: ["class"] });

    function suonaScoperta(n) {
        const sfx = window.INDAGINI_PLAYER_CONFIG.sfx;
        if (n.tipo_speciale === "rivelazione") riproduciSfx(sfx.rivelazione);
        else if (n.livello_sfx) riproduciSfx(sfx.livelloBase.replace("__LIVELLO__", n.livello_sfx));
    }

    // Il primo piano è atterrato (o è stato chiuso): compaiono la carta, i suoi
    // fili e, per la rivelazione, il "?"
    function mostraArrivata(id) {
        const el = nodesGroup.querySelector(`.g-node[data-id="${id}"]`);
        if (el) {
            el.style.transition = "opacity 0.25s ease";
            el.style.opacity = "";
            if (el._ghostDaAggiungere) {
                el.parentNode.appendChild(creaGhostQuery(g.node(String(id)), !movimentoRidotto(), RIV_R));
            }
        }
        edgesGroup.querySelectorAll(`[data-a="${id}"], [data-b="${id}"]`).forEach(filo => {
            if (primoPiano.attende(Number(filo.dataset.a)) || primoPiano.attende(Number(filo.dataset.b))) return;
            filo.style.opacity = "";
            filo.style.animationDelay = "";
            filo.classList.add("edge-new");
        });
    }

    // ----------------------------------------------------------------
    // Render iniziale
    // ----------------------------------------------------------------
    renderTutti();
    aggiornaSfondoScena(scenaCorrente);
    // I titoli sono impaginati con le misure di Fraunces: se arriva dopo, si rifanno
    if (document.fonts) document.fonts.addEventListener("loadingdone", e => {
        if (e.fontfaces.some(f => f.family.includes("Fraunces"))) renderTutti();
    });

    // ----------------------------------------------------------------
    // Lavagna indizi (indagini-lavagna.js)
    // ----------------------------------------------------------------
    const lavagna = window.IndaginiLavagna;
    lavagna.init({
        indagineId: INDAGINE_ID,
        gestione: window.INDAGINI_PLAYER_CONFIG.lavagnaGestione,
        endpoint: window.INDAGINI_PLAYER_CONFIG.endpoints.lavagna,
        onApriDettaglio: n => (nodoDetailId === n.id ? chiudiDettaglio() : apriDettaglio(n)),
    });
    lavagna.aggiorna(RAW.lavagna, NODI.filter(n => scopertiIds.has(n.id)));

    // ----------------------------------------------------------------
    // POLLING: aggiornamento automatico ogni 2 secondi
    // ----------------------------------------------------------------
    let pollingAttivo = true;
    let ultimoStatoTesto = null;
    let giriPartiti = 0, ultimoGiroLetto = 0;

    async function poll() {
        if (!pollingAttivo || document.hidden) return;
        const giro = ++giriPartiti;
        try {
            const resp = await fetch(window.INDAGINI_PLAYER_CONFIG.endpoints.statoPlayer);
            if (!resp.ok) return;
            // Risposta identica alla precedente (anche un 304 servito dalla
            // cache del browser): niente da ridisegnare.
            const testo = await resp.text();
            // Con la rete lenta una risposta vecchia può arrivare dopo quella nuova:
            // ritirerebbe l'indizio appena mostrato, per poi scoprirlo da capo
            if (giro < ultimoGiroLetto) return;
            ultimoGiroLetto = giro;
            if (testo === ultimoStatoTesto) return;
            ultimoStatoTesto = testo;
            const data = JSON.parse(testo);

            // Il caricamento iniziale contiene solo stub dei nodi non scoperti
            // (il server non manda titoli/descrizioni non rivelati): i dati
            // completi arrivano qui, insieme allo stato, quando vengono scoperti.
            if (data.nodi) {
                data.nodi.forEach(n => {
                    const idx = NODI.findIndex(x => x.id === n.id);
                    if (idx >= 0) NODI[idx] = n; else NODI.push(n);
                    nodoById[n.id] = n;
                });
            }
            if (data.scene_gifs) {
                SCENE_GIFS = data.scene_gifs;
            }
            const listaCambiata = aggiornaPuntiInteresse(data.punti_interesse);
            const soloGifCambiata = aggiornaSoloGif(data.solo_gif);
            if (data.solo_gif && nodoDetailId !== null) chiudiDettaglio();
            orologio.aggiorna(data.orologio, data.scena_corrente);
            alba.aggiorna(data.alba);
            spunti.aggiorna(data.spunti);

            const nuoviScopertiIds = new Set(data.scoperti_ids.map(Number));
            const nuovaScena = data.scena_corrente;

            // Rileva cambiamenti
            let cambiato = false;

            // Nuovi nodi scoperti (prima non erano scoperti, ora sì)
            const appenaScoperti = new Set();
            nuoviScopertiIds.forEach(id => {
                if (!scopertiIds.has(id)) {
                    appenaScoperti.add(id);
                    cambiato = true;
                }
            });

            // Scoperti spariti: nuova run o cronologia eliminata dal master
            scopertiIds.forEach(id => {
                if (!nuoviScopertiIds.has(id)) {
                    cambiato = true;
                    if (nodoDetailId === id) chiudiDettaglio();
                }
            });

            // Scena cambiata
            if (nuovaScena !== scenaCorrente) {
                cambiato = true;
                aggiornaSfondoScena(nuovaScena);
            } else {
                // Segno "solo GIF" cambiato sulla scena in corso
                aggiornaSfondoScena(nuovaScena);
            }

            // La lavagna si aggiorna a ogni giro: le sue modifiche non
            // passano per scoperti/scena, che decidono il `return` più sotto.
            lavagna.aggiorna(data.lavagna, NODI.filter(n => nuoviScopertiIds.has(n.id)));

            // Aggiorna stato sipario indipendentemente dal resto
            const siparioPrima = !siparioOverlay.classList.contains("attivo");
            siparioOverlay.classList.toggle("attivo", !data.sipario_aperto);

            // Primo piano: chi era in onda lascia la scena se cambia o si copre.
            // Se si sta scoprendo adesso, il prossimo aspetta che si veda.
            const scenaVisibile = data.sipario_aperto && !data.solo_gif && !lavagnaAperta();
            if (!scenaVisibile || nuovaScena !== scenaCorrente) primoPiano.chiudi();
            if (data.sipario_aperto && !siparioPrima) primoPiano.attendi(2000);

            if (!cambiato) {
                if (listaCambiata || soloGifCambiata) aggiornaSVG(true);
                return;
            }
            if (appenaScoperti.size || nuovaScena !== scenaCorrente) pzManuale = false;

            // Salva stato precedente
            const statiPrecedenti = Object.assign({}, statiCorrente);

            // Aggiorna stato
            scopertiIds = nuoviScopertiIds;
            scenaCorrente = nuovaScena;
            statiCorrente = ricalcolaStati(scopertiIds, scenaCorrente);

            // Calcola animazioni
            const animRevealed = new Set();
            const animEdgeSet = new Set();
            const recallIds = new Set();

            // Suono e primo piano li decide solo l'essere appena scoperto: vale anche
            // per un indizio di una scena successiva a quella in corso.
            primoPiano.tieni(scopertiIds);
            const nuovi = NODI.filter(n => appenaScoperti.has(n.id));
            const inPrimoPiano = scenaVisibile ? primoPiano.accoda(nuovi) : new Set();
            nuovi.forEach(n => {
                if (inPrimoPiano.has(n.id)) return;
                animRevealed.add(n.id);
                suonaScoperta(n);
            });

            NODI.forEach(n => {
                const id = n.id;
                const vecchio = statiPrecedenti[id];
                const nuovo = statiCorrente[id];

                // Detecta archi che diventano "reali" e nodi richiamati
                if (nuovo === "SCOPERTO" && vecchio !== "SCOPERTO") {
                    COLL.forEach(c => {
                        if (c.nodo_figlio_id === id) {
                            const parentId = c.nodo_genitore_id;
                            if (statiPrecedenti[parentId] !== "SCOPERTO") return;
                            const parenteAvevaScopert = COLL.some(c2 =>
                                c2.nodo_genitore_id === parentId &&
                                statiPrecedenti[c2.nodo_figlio_id] === "SCOPERTO"
                            );
                            if (!parenteAvevaScopert) {
                                animEdgeSet.add(`${parentId}-${id}`);
                                const parentNodo = nodoById[parentId];
                                if (parentNodo && scenaNodo(parentNodo) <= scenaCorrente - 2) {
                                    recallIds.add(parentId);
                                }
                            }
                        }
                        if (c.nodo_genitore_id === id) {
                            const figlioId = c.nodo_figlio_id;
                            if (statiPrecedenti[figlioId] === "SCOPERTO") {
                                animEdgeSet.add(`${id}-${figlioId}`);
                            }
                        }
                    });
                }
            });

            renderTutti(animRevealed, animEdgeSet, recallIds);
            primoPiano.avvia();

        } catch (e) {
            console.warn("Polling error:", e);
            primoPiano.avvia(); // chi era già in coda non deve restare nascosto ad aspettare
        }
    }

    setInterval(poll, POLL_MS);

    // Cleanup al cambio pagina
    window.addEventListener("beforeunload", () => { pollingAttivo = false; });
})();
