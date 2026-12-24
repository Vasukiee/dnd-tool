/*
 * Colonna sonora sincronizzata per i brani YouTube.
 *
 * Stessa interfaccia di MusicaPlayer.Player (vedi musica-player.js), così il
 * widget del copione, @cue e l'editor dei marcatori non distinguono le sorgenti.
 * Cambia il motore: YouTube non dà accesso all'audio, quindi il loop d'attesa e i
 * salti si fanno spostando il video con seekTo. Il rientro del loop non è preciso
 * al campione come per i file: si può sentire un piccolo stacco.
 *
 * I tempi dei marcatori sono secondi dall'inizio del video, non da `inizio`.
 */
(function () {
    'use strict';

    var MP = window.MusicaPlayer;
    if (!MP) return;
    var base = MP.Player.prototype;

    var EPS = 0.02;
    var ANTICIPO = 0.2;     // il loop torna indietro un attimo prima, così il marcatore non si sente
    var DISSOLVENZA = 0.3;  // il volume sfuma attorno al salto del loop, così la pausa suona come un respiro
    var SALTO_MANUALE = 1.5; // scarto (s) oltre il quale la posizione è cambiata per mano dell'utente
    var ATTESA_SALTO = 4;   // dopo un seekTo senza risposta per questo tempo ci si fida di YouTube

    // Stati di YT.PlayerState, qui per non dipendere dal caricamento dell'API
    var FINITO = 0, IN_PLAY = 1, IN_PAUSA = 2, IN_BUFFER = 3;

    var ERRORI = {
        2: 'ID del video non valido',
        5: 'il browser non riesce a riprodurlo',
        100: 'video rimosso o privato',
        101: 'YouTube non permette di riprodurlo fuori dal suo sito',
        150: 'YouTube non permette di riprodurlo fuori dal suo sito',
        153: 'YouTube ha rifiutato la richiesta di questa pagina',
    };

    // Carica una sola volta la IFrame API; se fallisce, il prossimo tentativo riprova.
    var api = null;
    function caricaApi() {
        if (window.YT && window.YT.Player) return Promise.resolve();
        if (api) return api;
        api = new Promise(function (ok, ko) {
            var precedente = window.onYouTubeIframeAPIReady;
            window.onYouTubeIframeAPIReady = function () {
                if (typeof precedente === 'function') precedente();
                ok();
            };
            var script = document.createElement('script');
            script.src = 'https://www.youtube.com/iframe_api';
            script.onerror = function () {
                api = null;
                script.remove();
                ko(new Error('YouTube non è raggiungibile'));
            };
            document.head.appendChild(script);
        });
        return api;
    }

    function adesso() { return performance.now() / 1000; }

    /*
     * opzioni:
     *   yt            YT.Player già pronto
     *   inizio        secondi da cui parte (e riparte) il brano
     *   marcatori, volume, loopFinale, onFine: come MusicaPlayer.Player
     *   onVolume(v)   il volume è stato cambiato dai comandi di YouTube
     */
    function PlayerYouTube(opzioni) {
        this.yt = opzioni.yt;
        this.inizio = Number(opzioni.inizio) || 0;
        this.loopFinale = opzioni.loopFinale !== false;
        this.onFine = opzioni.onFine || null;
        this.onVolume = opzioni.onVolume || null;
        this.fermato = false;
        this.avviato = false;   // finché il video non parte, la posizione è quella iniziale
        this.loop = null;       // {da, a, marcatore} che trattiene il brano
        this.salto = null;      // seekTo in corso: {da, a, quando}
        this.ultimaPos = this.inizio;
        this.ultimaLettura = adesso();
        this._volumeMandato = 0;
        this._volumeConfermato = false; // YouTube ha già riportato l'ultimo volume mandato
        this._sfuma = 1;        // da 0 a 1, moltiplica il volume attorno al salto del loop
        this._ultimaSfumata = adesso();
        this._attenua = MP.attenuazione(); // più basso mentre suona un effetto della soundboard
        this.setVolume(opzioni.volume == null ? 0.3 : opzioni.volume);
        this.impostaMarcatori(opzioni.marcatori || []);
        var self = this;
        this._timer = setInterval(function () { self._aggiorna(); }, 40);
    }

    var P = PlayerYouTube.prototype;

    // La logica dei marcatori è la stessa dei brani file
    ['impostaMarcatori', '_marcatoreLoop', 'alterna', 'prosegui', 'cue', 'stato'].forEach(function (nome) {
        P[nome] = base[nome];
    });

    Object.defineProperty(P, 'durata', {
        get: function () { return Number(this.yt.getDuration()) || 0; }, // 0 finché non arrivano i metadati
    });
    Object.defineProperty(P, 'inPlay', {
        get: function () {
            if (this.fermato) return false;
            var s = this.yt.getPlayerState();
            return s === IN_PLAY || s === IN_BUFFER;
        },
    });

    P.posizione = function () {
        if (!this.fermato) this._leggi();
        return this.ultimaPos;
    };

    P._leggi = function () {
        var ora = adesso();
        var stato = this.yt.getPlayerState();
        var letta = Number(this.yt.getCurrentTime()) || 0;

        if (!this.avviato) {
            if (stato !== IN_PLAY && stato !== IN_PAUSA) { this.ultimaLettura = ora; return; }
            this.avviato = true;
        }

        if (this.salto) {
            // Subito dopo un seekTo YouTube riporta ancora il punto di prima: finché la
            // posizione non è più vicina all'arrivo che alla partenza, vale l'arrivo.
            // Senza questa attesa il loop chiederebbe un altro salto a ogni controllo.
            var arrivato = Math.abs(letta - this.salto.a) <= Math.abs(letta - this.salto.da);
            var scaduto = ora - this.salto.quando > ATTESA_SALTO;
            if (stato === IN_BUFFER || (!arrivato && !scaduto)) { this.ultimaLettura = ora; return; }
            this.salto = null;
        } else {
            var scarto = letta - this.ultimaPos;
            var massimo = (ora - this.ultimaLettura) * (Number(this.yt.getPlaybackRate()) || 1) + SALTO_MANUALE;
            if (scarto < -SALTO_MANUALE || scarto > massimo) this._riarma(letta); // barra di YouTube
        }
        this.ultimaPos = letta;
        this.ultimaLettura = ora;
    };

    // Spostamento voluto: i marcatori più avanti tornano armati, il loop si ricalcola
    P._riarma = function (t) {
        this.loop = null;
        this.marcatori.forEach(function (m) { if (m.tempo > t + EPS) m.rilasciato = false; });
    };

    // `loop`: è il salto del loop d'attesa, il volume resta a zero finché il video non riparte
    P._cerca = function (t, loop) {
        // Con due salti di fila il video è ancora al punto di partenza del primo
        this.salto = { da: this.salto ? this.salto.da : this.ultimaPos, a: t, quando: adesso(), loop: !!loop };
        this.ultimaPos = t;
        this.yt.seekTo(t, true);
    };

    P._aggiorna = function (forza) {
        if (this.fermato) return;
        this._leggiVolume();
        var pos = this.posizione();
        var bersaglio = this._marcatoreLoop(pos);
        if (forza || bersaglio !== (this.loop ? this.loop.marcatore : null)) {
            this.loop = bersaglio ? { da: bersaglio.loop_da, a: bersaglio.tempo, marcatore: bersaglio } : null;
        }
        var manca = Infinity; // secondi al salto del loop
        if (this.loop && !this.salto && this.inPlay) {
            manca = this.loop.a - Math.min(ANTICIPO, (this.loop.a - this.loop.da) / 2) - pos;
        }
        this._sfumaSalto(manca);
        if (manca <= 0) this._cerca(this.loop.da, true);
    };

    // Volume attorno al salto: scende a zero poco prima, resta a zero durante la pausa di
    // YouTube e risale quando il video riparte (o se il loop viene rilasciato nel mentre).
    P._sfumaSalto = function (manca) {
        var ora = adesso();
        var passo = (ora - this._ultimaSfumata) / DISSOLVENZA;
        this._ultimaSfumata = ora;
        var livello = Math.min(1, this._sfuma + passo);
        if (this.salto && this.salto.loop) livello = 0;
        else if (manca < DISSOLVENZA) livello = Math.min(livello, Math.max(0, manca / DISSOLVENZA));
        var attenua = MP.attenuazione();
        if (livello === this._sfuma && attenua === this._attenua) return;
        this._sfuma = livello;
        this._attenua = attenua;
        // Col muto non c'è niente da sfumare, e si perderebbe il volume che YouTube si ricorda
        if (this._volume > 0) this._mandaVolume();
    };

    P.play = function () {
        if (this.fermato || this.inPlay) return;
        // Con un salto appena chiesto lo stato è ancora quello vecchio: si va dove dice il salto
        if (this.yt.getPlayerState() === FINITO && !this.salto) this._cerca(this.inizio);
        this.yt.playVideo();
    };

    P.pausa = function () {
        if (!this.fermato) this.yt.pauseVideo();
    };

    P.vaiA = function (t) {
        if (this.fermato) return;
        var durata = this.durata;
        t = Math.max(0, durata ? Math.min(durata - 0.5, t) : t);
        this._riarma(t);
        this._cerca(t);
        this._aggiorna(true);
    };

    // Chiamata da creaYouTube a ogni cambio di stato del video
    P._statoCambiato = function (stato) {
        if (this.fermato || stato !== FINITO) return;
        this._leggi(); // se alla fine ci si è arrivati con la barra di YouTube, il loop non vale più
        // Marcatore a ridosso della fine: il video è finito prima del salto. Un loop oltre la
        // fine (marcatori di un altro video) invece non si potrebbe mai raggiungere.
        if (this.loop && this.loop.da < this.durata - 0.5) {
            this._cerca(this.loop.da, true);
            this.yt.playVideo();
            return;
        }
        this.marcatori.forEach(function (m) { m.rilasciato = false; });
        if (this.loopFinale) {
            this._cerca(this.inizio);
            this.yt.playVideo();
        } else if (this.onFine) this.onFine();
    };

    P.getVolume = function () { return this._volume; };
    P.setVolume = function (v) {
        this._volume = Math.min(1, Math.max(0, v));
        if (this.fermato) return;
        this._mandaVolume();
        // YouTube ricorda il muto da un video all'altro
        if (this._volume > 0 && this.yt.isMuted()) this.yt.unMute();
    };

    P._mandaVolume = function () {
        this._volumeMandato = adesso();
        this._volumeConfermato = false;
        this.yt.setVolume(Math.round(this._volume * this._sfuma * this._attenua * 100));
    };

    // Il volume si può cambiare anche dai comandi di YouTube: lo si segue, ma non nel
    // secondo dopo un cambio chiesto da qui, che YouTube conferma in ritardo, né mentre è
    // abbassato per un effetto: quello che si legge allora non è il volume scelto.
    P._leggiVolume = function () {
        if (this._sfuma < 1 || this._attenua < 1 || adesso() - this._volumeMandato < 1) return;
        var v = this.yt.isMuted() ? 0 : Number(this.yt.getVolume()) / 100;
        if (!isFinite(v)) return;
        if (Math.abs(v - this._volume) <= 0.01) { this._volumeConfermato = true; return; }
        this._volume = v;
        // Se il valore mandato non è mai arrivato, questo è uno vecchio: non l'ha scelto nessuno
        if (this._volumeConfermato && this.onVolume) this.onVolume(v);
    };

    P.distruggi = function () {
        if (this.fermato) return;
        this.fermato = true;
        clearInterval(this._timer);
        try { this.yt.destroy(); } catch (e) { /* iframe già tolto dalla pagina */ }
    };

    /*
     * Mette il video dentro `contenitore` e risolve con il PlayerYouTube quando è
     * pronto (se nel frattempo il contenitore è stato tolto, non risolve mai).
     * opzioni: videoId, inizio, altezza, marcatori, volume, loopFinale, onFine,
     *          onErrore(err) per gli errori che arrivano dopo.
     * L'iframe non va mai spostato nel DOM: il browser lo ricaricherebbe da capo.
     */
    function creaYouTube(contenitore, opzioni) {
        return caricaApi().then(function () {
            return new Promise(function (ok, ko) {
                if (!contenitore.isConnected) return;
                var segnaposto = document.createElement('div');
                contenitore.appendChild(segnaposto);
                var player = null;
                new window.YT.Player(segnaposto, {
                    width: '100%',
                    height: String(opzioni.altezza || 200), // YouTube chiede almeno 200×200
                    videoId: opzioni.videoId,
                    playerVars: { start: Math.floor(Number(opzioni.inizio) || 0), playsinline: 1 },
                    events: {
                        onReady: function (ev) {
                            if (!contenitore.isConnected) return;
                            player = new PlayerYouTube(Object.assign({}, opzioni, { yt: ev.target }));
                            ok(player);
                        },
                        onStateChange: function (ev) { if (player) player._statoCambiato(ev.data); },
                        onError: function (ev) {
                            var err = new Error(ERRORI[ev.data] || 'errore ' + ev.data + ' di YouTube');
                            if (!player) ko(err);
                            else if (opzioni.onErrore) opzioni.onErrore(err);
                        },
                    },
                });
            });
        });
    }

    // Al posto della forma d'onda, che YouTube non dà: una linea piatta con i marcatori
    MP.ondaPiatta = function () { return new Float32Array(150); };
    MP.PlayerYouTube = PlayerYouTube;
    MP.creaYouTube = creaYouTube;
})();
