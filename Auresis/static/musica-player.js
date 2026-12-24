/*
 * Motore della colonna sonora sincronizzata con il copione.
 *
 * Il brano viene scaricato intero e decodificato in un AudioBuffer, poi suonato
 * con la Web Audio API: così il loop d'attesa è preciso al campione (niente
 * scatti) e "Prosegui" non salta da nessuna parte, semplicemente smette di
 * ripetere e lascia correre il brano verso il marcatore.
 *
 * Marcatore: { nome, tempo, loop_da }
 *   - tempo:   il punto del brano (es. l'attacco del climax).
 *   - loop_da: facoltativo. Se c'è, finché il marcatore non è "rilasciato"
 *              (pulsante Prosegui o @cue nel copione) il pezzo [loop_da, tempo)
 *              si ripete in attesa. Senza loop_da è solo un punto per il timer.
 *
 * Il nodo sorgente non espone la posizione, quindi la teniamo noi: un'ancora
 * (posizione + istante del clock audio) che si rifà a ogni pausa, salto o
 * cambio del loop, e da cui si calcola la posizione corrente.
 */
(function () {
    'use strict';

    var ctx = null;
    function contesto() {
        if (!ctx) {
            var AC = window.AudioContext || window.webkitAudioContext;
            ctx = new AC();
            uscita = ctx.createGain();
            uscita.gain.value = attenua.a;
            uscita.connect(ctx.destination);
        }
        return ctx;
    }

    // ── Musica più bassa mentre suona un effetto della soundboard ────────────
    // È un moltiplicatore a parte: il volume del brano resta quello scelto, quindi
    // slider, dissolvenze e cambi di brano non si accorgono dell'abbassamento.
    // I brani file passano tutti da `uscita`; quelli YouTube leggono attenuazione().
    var ABBASSATA = 0.4, DISCESA = 0.2, RISALITA = 0.5; // livello e durate (s)
    var uscita = null;
    var attenua = { da: 1, a: 1, inizio: 0, durata: 0 };

    function attenuazione() {
        var fatto = attenua.durata ? (performance.now() / 1000 - attenua.inizio) / attenua.durata : 1;
        return fatto >= 1 ? attenua.a : attenua.da + (attenua.a - attenua.da) * fatto;
    }

    function abbassa(si) {
        var bersaglio = si ? ABBASSATA : 1;
        if (bersaglio === attenua.a) return;
        attenua = {
            da: attenuazione(), a: bersaglio,
            inizio: performance.now() / 1000, durata: si ? DISCESA : RISALITA,
        };
        if (!ctx) return;
        var ora = ctx.currentTime;
        uscita.gain.cancelScheduledValues(ora);
        uscita.gain.setValueAtTime(attenua.da, ora);
        uscita.gain.linearRampToValueAtTime(attenua.a, ora + attenua.durata);
    }

    // ── Download + decodifica, con una piccola cache (i buffer decodificati
    // pesano ~10 MB al minuto: ne teniamo pochi) ─────────────────────────────
    var MAX_CACHE = 3;
    var cache = new Map(); // url -> Promise<AudioBuffer>

    function carica(url) {
        if (cache.has(url)) {
            var p = cache.get(url);
            cache.delete(url);
            cache.set(url, p); // in coda = usato di recente
            return p;
        }
        var promessa = fetch(url, { credentials: 'same-origin' })
            .then(function (r) {
                if (!r.ok) throw new Error(r.status === 404 ? 'Brano non trovato' : 'Errore ' + r.status);
                return r.arrayBuffer();
            })
            .then(function (dati) {
                // decodeAudioData funziona anche con il contesto ancora sospeso
                return new Promise(function (ok, ko) {
                    contesto().decodeAudioData(dati, ok, function () { ko(new Error('Formato audio non leggibile')); });
                });
            });
        promessa.catch(function () { cache.delete(url); });
        cache.set(url, promessa);
        while (cache.size > MAX_CACHE) cache.delete(cache.keys().next().value);
        return promessa;
    }

    // Scarica il file nella cache HTTP senza decodificarlo (per avere il brano pronto al click)
    function precarica(url) {
        return fetch(url, { credentials: 'same-origin', cache: 'force-cache' })
            .then(function (r) { return r.ok ? r.arrayBuffer() : null; })
            .then(function () { return null; }, function () { return null; });
    }

    // Picchi per disegnare la forma d'onda: n valori 0–1
    function picchi(buffer, n) {
        var canali = [];
        for (var c = 0; c < Math.min(buffer.numberOfChannels, 2); c++) canali.push(buffer.getChannelData(c));
        var passo = Math.max(1, Math.floor(buffer.length / n));
        var risultato = new Float32Array(n);
        var massimo = 0;
        for (var i = 0; i < n; i++) {
            var inizio = i * passo, fine = Math.min(buffer.length, inizio + passo), m = 0;
            // un campione ogni 16: abbastanza per la sagoma, molto più veloce
            for (var j = inizio; j < fine; j += 16) {
                for (var k = 0; k < canali.length; k++) {
                    var v = Math.abs(canali[k][j]);
                    if (v > m) m = v;
                }
            }
            risultato[i] = m;
            if (m > massimo) massimo = m;
        }
        if (massimo > 0) for (var q = 0; q < n; q++) risultato[q] /= massimo;
        return risultato;
    }

    function formatta(secondi, decimi) {
        if (!isFinite(secondi)) return '--:--';
        var neg = secondi < 0;
        secondi = Math.abs(secondi);
        var m = Math.floor(secondi / 60);
        var s = secondi - m * 60;
        var testo = decimi
            ? m + ':' + (s < 10 ? '0' : '') + s.toFixed(1)
            : m + ':' + (Math.floor(s) < 10 ? '0' : '') + Math.floor(s);
        return (neg ? '-' : '') + testo;
    }

    // "1:23.4", "83.4", "1:23" -> secondi; NaN se non valido
    function leggiTempo(testo) {
        testo = String(testo || '').trim().replace(',', '.');
        if (!testo) return NaN;
        var parti = testo.split(':');
        if (parti.length > 3) return NaN;
        var tot = 0;
        for (var i = 0; i < parti.length; i++) {
            if (!/^\d+(\.\d+)?$/.test(parti[i])) return NaN;
            tot = tot * 60 + parseFloat(parti[i]);
        }
        return tot;
    }

    var EPS = 0.02;

    /*
     * opzioni:
     *   buffer        AudioBuffer già decodificato
     *   marcatori     lista {nome, tempo, loop_da}
     *   volume        0–1 (default 0.3)
     *   loopFinale    a fine brano ricomincia da capo (default true)
     *   onFine        callback a fine brano se loopFinale è false
     */
    function Player(opzioni) {
        this.buffer = opzioni.buffer;
        this.durata = this.buffer.duration;
        this.loopFinale = opzioni.loopFinale !== false;
        this.onFine = opzioni.onFine || null;
        this.gain = contesto().createGain();
        this.gain.connect(uscita);
        this._volume = opzioni.volume == null ? 0.3 : opzioni.volume;
        this.gain.gain.value = this._volume;
        this.sorgente = null;
        this.inPlay = false;
        this.posPausa = 0;
        this.ancoraPos = 0;
        this.ancoraCtx = 0;
        this.loop = null; // {da, a, marcatore} applicato alla sorgente
        this.fermato = false;
        this.impostaMarcatori(opzioni.marcatori || []);
        var self = this;
        this._timer = setInterval(function () { self._aggiorna(); }, 40);
    }

    Player.prototype.impostaMarcatori = function (lista) {
        var precedenti = {};
        (this.marcatori || []).forEach(function (m) { precedenti[m.nome.toLowerCase()] = m.rilasciato; });
        this.marcatori = lista
            .filter(function (m) { return m && isFinite(m.tempo); })
            .map(function (m) {
                var loopDa = (m.loop_da == null || m.loop_da === '') ? null : Number(m.loop_da);
                return {
                    nome: String(m.nome),
                    tempo: Number(m.tempo),
                    loop_da: (loopDa != null && isFinite(loopDa) && loopDa < Number(m.tempo) - 0.05) ? loopDa : null,
                    rilasciato: !!precedenti[String(m.nome).toLowerCase()],
                };
            })
            .sort(function (a, b) { return a.tempo - b.tempo; });
        this._aggiorna(true);
    };

    // Posizione corrente nel brano (secondi), tenendo conto del loop in corso
    Player.prototype.posizione = function () {
        if (!this.inPlay) return this.posPausa;
        var p = this.ancoraPos + (contesto().currentTime - this.ancoraCtx);
        if (this.loop && p >= this.loop.a) {
            var durata = this.loop.a - this.loop.da;
            p = this.loop.da + ((p - this.loop.da) % durata);
        }
        return Math.min(p, this.durata);
    };

    Player.prototype._riancora = function () {
        this.ancoraPos = this.posizione();
        this.ancoraCtx = contesto().currentTime;
    };

    // Il marcatore con loop che deve trattenere il brano adesso: il primo non
    // ancora rilasciato che sta davanti alla posizione corrente. Il loop già
    // applicato resta finché non viene rilasciato: senza questa eccezione un
    // aggiornamento caduto negli ultimi EPS secondi prima della fine del loop
    // lo spegneva e il brano tirava dritto.
    Player.prototype._marcatoreLoop = function (pos) {
        for (var i = 0; i < this.marcatori.length; i++) {
            var m = this.marcatori[i];
            if (m.loop_da == null || m.rilasciato) continue;
            if (m.tempo > pos + EPS || (this.loop && this.loop.marcatore === m)) return m;
        }
        return null;
    };

    Player.prototype._aggiorna = function (forza) {
        if (this.fermato) return;
        var pos = this.posizione();
        var bersaglio = this._marcatoreLoop(pos);
        var attuale = this.loop ? this.loop.marcatore : null;
        if (bersaglio !== attuale || forza) {
            if (this.inPlay) this._riancora();
            this.loop = bersaglio ? { da: bersaglio.loop_da, a: bersaglio.tempo, marcatore: bersaglio } : null;
            if (this.sorgente) {
                if (this.loop) {
                    this.sorgente.loopStart = this.loop.da;
                    this.sorgente.loopEnd = this.loop.a;
                    this.sorgente.loop = true;
                } else {
                    this.sorgente.loop = false;
                }
            }
        }
    };

    Player.prototype.play = function () {
        if (this.inPlay || this.fermato) return;
        var c = contesto();
        if (c.state === 'suspended') c.resume();
        if (this.posPausa >= this.durata - EPS) this.posPausa = 0;
        var s = c.createBufferSource();
        s.buffer = this.buffer;
        s.connect(this.gain);
        var self = this;
        s.onended = function () {
            if (s._interrotta || self.sorgente !== s) return;
            // Fine naturale del brano
            self.sorgente = null;
            self.inPlay = false;
            self.posPausa = 0;
            self.loop = null;
            self.marcatori.forEach(function (m) { m.rilasciato = false; });
            if (self.loopFinale) self.play();
            else if (self.onFine) self.onFine();
        };
        this.sorgente = s;
        this.ancoraPos = this.posPausa;
        this.ancoraCtx = c.currentTime;
        this.inPlay = true;
        this.loop = null;
        this._aggiorna(true);
        s.start(0, this.posPausa);
    };

    Player.prototype._fermaSorgente = function () {
        if (!this.sorgente) return;
        this.sorgente._interrotta = true;
        try { this.sorgente.stop(); } catch (e) { /* già ferma */ }
        this.sorgente.disconnect();
        this.sorgente = null;
    };

    Player.prototype.pausa = function () {
        if (!this.inPlay) return;
        this.posPausa = this.posizione();
        this._fermaSorgente();
        this.inPlay = false;
    };

    Player.prototype.alterna = function () {
        if (this.inPlay) this.pausa(); else this.play();
    };

    // Salto a un punto del brano. Tornando indietro i marcatori più avanti si
    // riarmano, così si può riprovare un passaggio.
    Player.prototype.vaiA = function (t) {
        t = Math.max(0, Math.min(this.durata - EPS, t));
        this.marcatori.forEach(function (m) { if (m.tempo > t + EPS) m.rilasciato = false; });
        var suonava = this.inPlay;
        if (suonava) { this._fermaSorgente(); this.inPlay = false; }
        this.posPausa = t;
        this.loop = null;
        if (suonava) this.play(); else this._aggiorna(true);
    };

    // Rilascia il loop d'attesa in arrivo (o in corso): il brano prosegue verso il marcatore.
    Player.prototype.prosegui = function () {
        var m = this._marcatoreLoop(this.posizione());
        if (!m) return null;
        m.rilasciato = true;
        this._aggiorna();
        return m;
    };

    // @cue dal copione: rilascia il marcatore con quel nome (anche in anticipo,
    // così il brano non si fermerà ad aspettare). Ritorna il marcatore o null.
    Player.prototype.cue = function (nome) {
        var chiave = String(nome).trim().toLowerCase();
        for (var i = 0; i < this.marcatori.length; i++) {
            var m = this.marcatori[i];
            if (m.nome.toLowerCase() === chiave) {
                m.rilasciato = true;
                this._aggiorna();
                return m;
            }
        }
        return null;
    };

    /*
     * Stato per il timer:
     *   prossimo:   primo marcatore davanti alla posizione (o null)
     *   tra:        secondi al prossimo marcatore, se il brano non si ferma
     *   inAttesa:   true se il brano sta ripetendo il loop d'attesa
     *   loop:       il marcatore che tratterrà il brano (o null)
     *   traLoop:    secondi all'inizio del loop d'attesa (se è più avanti)
     */
    Player.prototype.stato = function () {
        var pos = this.posizione();
        var prossimo = null;
        for (var i = 0; i < this.marcatori.length; i++) {
            if (this.marcatori[i].tempo > pos + EPS) { prossimo = this.marcatori[i]; break; }
        }
        var loopM = this._marcatoreLoop(pos);
        var inAttesa = !!(loopM && pos >= loopM.loop_da - EPS);
        return {
            posizione: pos,
            durata: this.durata,
            inPlay: this.inPlay,
            prossimo: prossimo,
            tra: prossimo ? prossimo.tempo - pos : null,
            loop: loopM,
            inAttesa: inAttesa,
            traLoop: loopM && !inAttesa ? loopM.loop_da - pos : null,
        };
    };

    Player.prototype.getVolume = function () { return this._volume; };
    Player.prototype.setVolume = function (v) {
        this._volume = Math.min(1, Math.max(0, v));
        var c = contesto();
        this.gain.gain.setTargetAtTime(this._volume, c.currentTime, 0.015);
    };

    // Spegne tutto per sempre (widget chiuso o brano sostituito)
    Player.prototype.distruggi = function () {
        if (this.fermato) return;
        this._fermaSorgente();
        this.inPlay = false;
        this.fermato = true;
        clearInterval(this._timer);
        try { this.gain.disconnect(); } catch (e) { /* ok */ }
    };

    // ── Disegno: forma d'onda + marcatori + zone di loop ─────────────────────
    function disegna(canvas, player, onda, opzioni) {
        opzioni = opzioni || {};
        var dpr = window.devicePixelRatio || 1;
        var w = canvas.clientWidth, h = canvas.clientHeight;
        if (!w || !h || !player.durata) return;
        if (canvas.width !== Math.round(w * dpr) || canvas.height !== Math.round(h * dpr)) {
            canvas.width = Math.round(w * dpr);
            canvas.height = Math.round(h * dpr);
        }
        var g = canvas.getContext('2d');
        g.setTransform(dpr, 0, 0, dpr, 0, 0);
        g.clearRect(0, 0, w, h);
        var stile = getComputedStyle(canvas);
        var coloreOnda = stile.getPropertyValue('--onda').trim() || '#8a7f6a';
        var colorePlay = stile.getPropertyValue('--onda-play').trim() || '#c9a35c';
        var coloreMarc = stile.getPropertyValue('--marcatore').trim() || '#c0392b';
        var coloreLoop = stile.getPropertyValue('--zona-loop').trim() || 'rgba(201,163,92,0.22)';
        var pos = player.posizione();
        var x = function (t) { return (t / player.durata) * w; };

        // Zone di loop
        player.marcatori.forEach(function (m) {
            if (m.loop_da == null) return;
            g.fillStyle = coloreLoop;
            g.globalAlpha = m.rilasciato ? 0.35 : 1;
            g.fillRect(x(m.loop_da), 0, Math.max(1, x(m.tempo) - x(m.loop_da)), h);
            g.globalAlpha = 1;
        });

        // Onda
        var n = onda.length, larg = w / n, meta = h / 2;
        var xPos = x(pos);
        for (var i = 0; i < n; i++) {
            var xi = i * larg;
            var a = Math.max(1, onda[i] * (h * 0.9) / 2);
            g.fillStyle = xi < xPos ? colorePlay : coloreOnda;
            g.fillRect(xi, meta - a, Math.max(1, larg - 0.5), a * 2);
        }

        // Marcatori
        g.font = '10px sans-serif';
        g.textBaseline = 'top';
        player.marcatori.forEach(function (m) {
            var xm = Math.round(x(m.tempo)) + 0.5;
            g.strokeStyle = coloreMarc;
            g.globalAlpha = m.rilasciato || m.tempo <= pos ? 0.5 : 1;
            g.lineWidth = opzioni.selezionato === m.nome ? 3 : 1.5;
            g.beginPath(); g.moveTo(xm, 0); g.lineTo(xm, h); g.stroke();
            if (opzioni.etichette) {
                g.fillStyle = coloreMarc;
                var testo = m.nome, tw = g.measureText(testo).width;
                g.fillText(testo, Math.min(xm + 3, w - tw - 2), 2);
            }
            g.globalAlpha = 1;
        });

        // Testina
        g.fillStyle = stile.getPropertyValue('--testina').trim() || '#000';
        g.fillRect(Math.round(xPos) - 1, 0, 2, h);
    }

    window.MusicaPlayer = {
        contesto: contesto,
        abbassa: abbassa,
        attenuazione: attenuazione,
        carica: carica,
        precarica: precarica,
        picchi: picchi,
        disegna: disegna,
        formatta: formatta,
        leggiTempo: leggiTempo,
        Player: Player,
    };
})();
