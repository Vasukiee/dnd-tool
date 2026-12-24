"""Giocare una partita: le stesse mosse per la regia e per la finestra live."""
import threading

import indagini_db as idb
import indagini_live as live
import indagini_motore as motore
import indagini_scene_db as sdb
from indagini_motore import APERTO, BLOCCATO, COMPLETATO

# Leggere lo stato, controllare la mossa e scriverla è un'operazione sola:
# un doppio clic arriva su due thread diversi.
_lock = threading.Lock()

NIENTE = "Non trovate nulla di utile."
_VERBI = {"risolvi": "Risolto", "fallito": "Tentativo fallito", "forza_apri": "Aperto a mano",
          "forza_blocca": "Bloccato a mano", "forza_sblocca": "Sbloccato a mano"}
_VERBI_COMPLETA = {"prova": "Raccolta", "azione": "Avvenuta", "esito": "Raggiunto"}
TIPI_MOSSA = ("completa", "risolvi", "forza_apri", "forza_blocca", "forza_sblocca")   # dalla regia


class Conflitto(Exception):
    """La richiesta è corretta ma lo stato attuale non la permette."""

    def __init__(self, messaggio, **extra):
        super().__init__(messaggio)
        self.extra = extra


class _Situazione:
    """Partita, grafo, scene, mosse e stato letti insieme."""

    def __init__(self, partita_id):
        self.partita = idb.get_partita(partita_id)
        self.live = self.partita["live"]
        self.grafo = idb.get_grafo(self.partita["indagine_id"])
        self.scene = sdb.get_scene(self.partita["indagine_id"])
        self.mosse = idb.get_mosse(partita_id)
        self._collega_scene()
        self.stato = motore.calcola_stato(self.grafo, self.mosse)
        self.piazzamenti = motore.pulisci_piazzamenti(
            self.grafo, self.stato, self.partita["piazzamenti"])

    def _collega_scene(self):
        # Nel JSON le chiavi sono testo
        viste = {int(k): v for k, v in self.live.get("viste", {}).items()}
        self.grafo["oggetti"] = sdb.oggetti_per_motore(self.scene, viste)

    def segna_vista(self, scena_id):
        """Da qui in poi, nella scena, il tempo passa."""
        viste = self.live.get("viste", {})
        if str(scena_id) not in viste:
            self.live["viste"] = {**viste, str(scena_id): self.stato.azioni}
            self._collega_scene()

    def nodo(self, nodo_id):
        if nodo_id not in self.grafo["nodi"]:
            raise idb.NonTrovato("Questo nodo non fa parte dell'indagine.")
        return self.grafo["nodi"][nodo_id]

    def riga_quesito(self, quesito_id):
        self.nodo(quesito_id)
        if quesito_id not in self.piazzamenti:
            raise Conflitto("Questo quesito non è aperto.")
        return self.piazzamenti[quesito_id]

    def registra(self, tipo, nodo_id, combinazione_id=None, prima=(), oggetto_id=None):
        """Aggiunge la mossa e prepara le schede da mostrare al gruppo.
        prima: schede da far vedere davanti a quelle nate dalla mossa."""
        idb.aggiungi_mossa(self.partita["id"], tipo, nodo_id, combinazione_id, oggetto_id)
        dopo = motore.calcola_stato(self.grafo, idb.get_mosse(self.partita["id"]))
        self.mostra([*prima, *motore.novita(self.grafo, self.stato, dopo)])

    def registra_esame(self, oggetto, nodo_id, schede):
        """Una risposta a "Cosa fate?": è l'unica cosa che fa passare il tempo."""
        self.segna_vista(oggetto["scena_id"])
        self.salva_live(esame=oggetto["id"])
        self.registra("esame", nodo_id, prima=schede, oggetto_id=oggetto["id"])

    def mostra(self, schede):
        # A sipario chiuso il gruppo non vede nulla: niente schede in arretrato
        if schede and self.live.get("vista", "sipario") != "sipario":
            self.salva_live(schede=schede)

    def oggetto_in_esame(self):
        oggetto = live.oggetto_in_esame(self.scene, self.stato, self.live)
        if oggetto is None:
            raise Conflitto("Nessun oggetto aperto: cliccane uno nella scena.")
        return oggetto

    def salva_live(self, **campi):
        self.live = {**self.live, **campi}
        idb.salva_live(self.partita["id"], self.live)


# --- STATO ---

def grafo_in_liste(grafo):
    return {
        "nodi": list(grafo["nodi"].values()),
        "combinazioni": list(grafo["combinazioni"].values()),
        "collegamenti": grafo["collegamenti"],
    }


def _racconta(mossa, grafo, scene):
    if mossa["tipo"] == "esame":
        oggetto = next((o["nome"] for s in scene for o in s["oggetti"] if o["id"] == mossa["oggetto_id"]), "")
        ottenuto = grafo["nodi"][mossa["nodo_id"]]["titolo"] if mossa["nodo_id"] else ""
        return "Esame" + (f": {oggetto}" if oggetto else "") + (f" → {ottenuto}" if ottenuto else "")
    nodo = grafo["nodi"][mossa["nodo_id"]]
    verbo = _VERBI.get(mossa["tipo"]) or _VERBI_COMPLETA.get(nodo["tipo"], "Completato")
    return f"{verbo}: {nodo['titolo'] or 'senza titolo'}"


def stato_regia(partita_id):
    """Tutto ciò che serve alla regia, segreti compresi."""
    s = _Situazione(partita_id)
    ultima = s.mosse[-1] if s.mosse else None
    in_onda = live.scena_in_onda(s.scene, s.live)
    vista = s.live.get("vista", "sipario")
    esame = live.oggetto_in_esame(s.scene, s.stato, s.live)
    esame_in_onda = bool(esame and vista == "scena" and in_onda and esame["scena_id"] == in_onda["id"])
    return {
        "partita": {k: s.partita[k] for k in ("id", "indagine_id", "nome", "attiva")},
        **grafo_in_liste(s.grafo),
        "stati": s.stato.stati,
        "risolti": s.stato.risolti,
        "fili": sorted(s.stato.fili),
        "rimasti": s.stato.rimasti,
        "azioni": s.stato.azioni,
        "restano": {nome: {id_: n for (t, id_), n in s.stato.restano.items() if t == tipo}
                    for nome, tipo in (("oggetti", "oggetto"), ("quesiti", "quesito"))},
        "scaduti": sorted(s.stato.scaduti),
        "vicoli": motore.vicoli_ciechi(s.grafo, s.stato),
        "piazzamenti": s.piazzamenti,
        "ultima_mossa": ultima and {"id": ultima["id"], "testo": _racconta(ultima, s.grafo, s.scene)},
        "scene": [{**scena, "oggetti": [{**o, "presente": live.oggetto_presente(o, s.stato)}
                                        for o in scena["oggetti"]]} for scena in s.scene],
        "live": {
            "vista": "sipario" if vista == "scena" and not in_onda else vista,
            "scena_id": in_onda and in_onda["id"],
            "schede": (len(live.schede_valide(s.grafo, s.stato, s.scene, s.live)) + esame_in_onda
                       if vista != "sipario" else 0),
            "esame": esame and esame["id"],
            "nota": s.live.get("nota"),
            "fuoco": s.live.get("fuoco") if s.live.get("fuoco") in s.piazzamenti else None,
        },
    }


def riepilogo():
    """La partita in corso per il sommario della Master; None se non ce n'è una."""
    attiva = idb.riepilogo_partita_attiva()
    if attiva is None:
        return None
    s = _Situazione(attiva["id"])
    prove = [n["id"] for n in s.grafo["nodi"].values() if n["tipo"] == "prova"]
    in_onda = live.scena_in_onda(s.scene, s.live)
    sfondi = [scena["sfondo_id"] for scena in ([in_onda] if in_onda else []) + s.scene if scena["sfondo_id"]]
    return {**attiva, "prove": len(prove), "trovate": sum(s.stato.stati[n] == "completato" for n in prove),
            "sfondo_id": sfondi[0] if sfondi else None}


def stato_live(partita_id):
    """Solo ciò che può andare in onda."""
    if partita_id is None:
        return {"vista": "sipario", "titolo": "", "scena": None, "tabellone": None, "scheda": None, "avviso": 0}
    s = _Situazione(partita_id)
    return live.vista_live(idb.get_indagine(s.partita["indagine_id"])["titolo"],
                           s.grafo, s.stato, s.piazzamenti, s.scene, s.live)


# --- MOSSE ---

def _controlla_mossa(s, tipo, nodo, combinazione_id, forza):
    stato = s.stato.stati[nodo["id"]]
    if stato == COMPLETATO:
        raise Conflitto("Questo nodo è già completato.")
    if tipo == "completa":
        if nodo["tipo"] == "quesito":
            raise idb.DatiNonValidi("Per completare un quesito scegli quale combinazione vale.")
        if stato != APERTO and not forza:
            raise Conflitto(_perche_non_disponibile(nodo, stato))
    elif tipo == "risolvi":
        combinazione = s.grafo["combinazioni"].get(combinazione_id)
        if combinazione is None or combinazione["quesito_id"] != nodo["id"]:
            raise idb.DatiNonValidi("La combinazione non appartiene a questo quesito.")
        if not forza:
            raise Conflitto("Un quesito si risolve confermando le prove.")
    elif {"forza_apri": stato == APERTO, "forza_blocca": stato == BLOCCATO,
          "forza_sblocca": stato != BLOCCATO}[tipo]:
        raise Conflitto("Il nodo è già in questo stato.")


def _perche_non_disponibile(nodo, stato):
    nome = nodo["titolo"] or "Senza titolo"
    return f"«{nome}» è bloccato." if stato == BLOCCATO else f"«{nome}» non è ancora disponibile."


def muovi(partita_id, tipo, nodo_id, combinazione_id=None, forza=False):
    with _lock:
        s = _Situazione(partita_id)
        _controlla_mossa(s, tipo, s.nodo(nodo_id), combinazione_id, forza)
        s.registra(tipo, nodo_id, combinazione_id)


def _apri_oggetto(s, scene, ids):
    """Cliccare apre l'oggetto e basta: cosa si trova dipende da cosa chiede il
    gruppo. Tra quelli sotto il cursore vince il più alto che si può esaminare."""
    oggetti = {o["id"]: o for scena in scene for o in scena["oggetti"]}
    for i in ids:
        if i in oggetti and oggetti[i]["esaminabile"] and live.oggetto_presente(oggetti[i], s.stato):
            s.salva_live(esame=i, schede=[])
            return
    raise Conflitto("Qui non c'è nulla da esaminare.")


def clicca(partita_id, ids):
    with _lock:
        s = _Situazione(partita_id)
        _apri_oggetto(s, s.scene, ids)


def clicca_in_onda(partita_id, ids):
    """Dalla live si agisce solo su ciò che è davvero inquadrato."""
    with _lock:
        s = _Situazione(partita_id)
        scena = live.scena_in_onda(s.scene, s.live)
        if s.live.get("vista") == "scena" and scena:
            _apri_oggetto(s, [scena], ids)


def concedi(partita_id, esame_id):
    """Il gruppo ha chiesto la cosa giusta: mostra il risultato e dà ciò che c'è da dare."""
    with _lock:
        s = _Situazione(partita_id)
        oggetto, esame = next(((o, e) for scena in s.scene for o in scena["oggetti"] for e in o["esami"]
                               if e["id"] == esame_id), (None, None))
        if esame is None:
            raise idb.NonTrovato("Questo esame non esiste più.")
        if not live.oggetto_presente(oggetto, s.stato):
            raise Conflitto("Questo oggetto non è nella scena.")
        if esame["nodo_id"] is not None:
            _controlla_mossa(s, "completa", s.nodo(esame["nodo_id"]), None, False)
        schede = [{"tipo": "risultato", "esame_id": esame_id}] if esame["risultato"].strip() else []
        s.registra_esame(oggetto, esame["nodo_id"], schede)


def rispondi(partita_id, testo=None):
    """Hanno guardato nel posto sbagliato, o serve una risposta sul momento."""
    if testo is not None and not isinstance(testo, str):
        raise idb.DatiNonValidi("La risposta non è valida.")
    with _lock:
        s = _Situazione(partita_id)
        s.registra_esame(s.oggetto_in_esame(), None,
                         [{"tipo": "risposta", "testo": (testo or "").strip() or NIENTE}])


def piazza(partita_id, quesito_id, spazio, prova_id):
    """Mette una prova in uno spazio, o lo svuota se prova_id è None."""
    with _lock:
        s = _Situazione(partita_id)
        riga = s.riga_quesito(quesito_id)
        if not 0 <= spazio < len(riga):
            raise idb.DatiNonValidi("Questo spazio non esiste.")
        if prova_id is not None:
            if s.nodo(prova_id)["tipo"] != "prova" or s.stato.stati[prova_id] != COMPLETATO:
                raise Conflitto("Questa prova non è in archivio.")
            # Una prova sta in un solo spazio: ripiazzarla la sposta
            riga[:] = [None if p == prova_id else p for p in riga]
        riga[spazio] = prova_id
        idb.salva_piazzamenti(partita_id, s.piazzamenti)
        # Chi guarda deve vedere dove finisce la prova, anche se si gioca dalla regia
        if prova_id is not None and s.live.get("vista") == "tabellone" and s.live.get("fuoco") != quesito_id:
            s.salva_live(fuoco=quesito_id)


def conferma(partita_id, quesito_id):
    with _lock:
        s = _Situazione(partita_id)
        riga = s.riga_quesito(quesito_id)
        if None in riga:
            raise idb.DatiNonValidi("Riempi tutti gli spazi prima di confermare.")
        combinazione_id = motore.trova_combinazione(s.grafo, quesito_id, riga)
        if combinazione_id is None:
            # Il numero cambia a ogni tentativo: la live mostra l'avviso una volta sola
            s.salva_live(avviso=s.live.get("avviso", 0) + 1, schede=[])
            if quesito_id in s.stato.rimasti:
                s.registra("fallito", quesito_id)
            return {"esito": "non_regge"}
        s.registra("risolvi", quesito_id, combinazione_id)
        return {"esito": "regge", "deduzione": s.grafo["combinazioni"][combinazione_id]["testo"]}


def annulla(partita_id, mossa_id):
    """Toglie l'ultima mossa, se è ancora quella che la Master ha davanti."""
    with _lock:
        s = _Situazione(partita_id)
        if not s.mosse or s.mosse[-1]["id"] != mossa_id:
            raise Conflitto("La partita è cambiata nel frattempo.")
        idb.elimina_mossa(mossa_id)
        # Una scena vista "dopo" azioni che non ci sono più partirebbe in ritardo
        azioni = sum(m["tipo"] == "esame" for m in s.mosse[:-1])
        s.salva_live(schede=[], viste={k: min(v, azioni) for k, v in s.live.get("viste", {}).items()})


def azzera(partita_id):
    with _lock:
        idb.azzera_partita(partita_id)


# --- COSA VA IN ONDA ---

def inquadra(partita_id, vista, scena_id=None):
    if vista not in live.VISTE:
        raise idb.DatiNonValidi("Questa inquadratura non esiste.")
    with _lock:
        s = _Situazione(partita_id)
        if vista == "scena":
            if not s.scene:
                raise Conflitto("Questa indagine non ha ancora scene.")
            if scena_id is not None:
                if scena_id not in {x["id"] for x in s.scene}:
                    raise idb.NonTrovato("Questa scena non esiste più.")
                s.live["scena_id"] = scena_id
            s.segna_vista(live.scena_in_onda(s.scene, s.live)["id"])
        s.salva_live(vista=vista, fuoco=None)


def metti_a_fuoco(partita_id, quesito_id):
    """Apre sulla lavagna la vista in cui piazzare le prove; None la chiude."""
    with _lock:
        s = _Situazione(partita_id)
        if quesito_id is None:
            s.salva_live(fuoco=None)
        else:
            s.riga_quesito(quesito_id)
            s.salva_live(vista="tabellone", fuoco=quesito_id)


def mostra_prova(partita_id, prova_id):
    """Riporta in primo piano una prova già raccolta."""
    with _lock:
        s = _Situazione(partita_id)
        if s.nodo(prova_id)["tipo"] != "prova" or s.stato.stati[prova_id] != COMPLETATO:
            raise Conflitto("Si possono mostrare solo le prove raccolte.")
        if s.live.get("vista", "sipario") == "sipario":
            raise Conflitto("Il sipario è chiuso: metti in onda una scena o il tabellone.")
        s.salva_live(schede=[{"tipo": "prova", "nodo_id": prova_id}])


def chiudi_scheda(partita_id):
    """Chiude la scheda in primo piano; se ce n'è un'altra in fila, tocca a lei.
    Per ultimo si chiude l'oggetto in esame."""
    with _lock:
        s = _Situazione(partita_id)
        schede = live.schede_valide(s.grafo, s.stato, s.scene, s.live)
        s.salva_live(schede=schede[1:], esame=s.live.get("esame") if schede else None)


def annota(partita_id, testo):
    """Un messaggio per la sola regia, nato da qualcosa fatto nella live."""
    with _lock:
        s = _Situazione(partita_id)
        s.salva_live(nota={"n": (s.live.get("nota") or {"n": 0})["n"] + 1, "testo": testo})
