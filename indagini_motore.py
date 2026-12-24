"""Regole delle indagini a bivi. Nessun accesso a database o web.

Il grafo ha questa forma:
    {"nodi": {id: {"id", "tipo", "titolo", "spazi", ...}},
     "combinazioni": {id: {"id", "quesito_id", "testo", "prove": [id]}},
     "collegamenti": [{"id", "da_nodo", "da_combinazione", "a_nodo", "tipo"}],
     "oggetti": [{"id", "nodi", "compare", "dopo", "scadenza", "scadenza_id", "vista"}]}
"oggetti" è facoltativo: serve per ciò che sparisce col tempo. "nodi" sono le
prove e azioni che un oggetto può dare; "vista" quante azioni erano passate
quando la sua scena è andata in onda (None = non ancora).

Lo stato di una partita non viene mai salvato: si ricava rileggendo le mosse
dall'inizio. Annullare significa quindi togliere l'ultima mossa.
"""
from dataclasses import dataclass, field

NASCOSTO = "nascosto"
APERTO = "aperto"
COMPLETATO = "completato"
BLOCCATO = "bloccato"

TIPI_NODO = ("prova", "quesito", "azione", "esito")
SPAZI_MIN, SPAZI_MAX = 1, 6


@dataclass
class Stato:
    stati: dict = field(default_factory=dict)    # nodo -> nascosto | aperto | completato | bloccato
    risolti: dict = field(default_factory=dict)  # quesito -> combinazione scelta
    visti: set = field(default_factory=set)      # quesiti che il gruppo ha visto aperti
    fili: set = field(default_factory=set)       # collegamenti percorsi
    rimasti: dict = field(default_factory=dict)  # quesito aperto -> tentativi rimasti, se limitati
    esauriti: set = field(default_factory=set)   # quesiti chiusi perché i tentativi sono finiti
    azioni: int = 0                              # risposte date a "Cosa fate?"
    restano: dict = field(default_factory=dict)  # ("oggetto" | "quesito", id) -> azioni prima che sparisca
    scaduti: set = field(default_factory=set)    # oggetti spariti
    tardi: set = field(default_factory=set)      # quesiti chiusi perché scaduti


def calcola_stato(grafo, mosse):
    nodi = grafo["nodi"]
    combinazioni = grafo["combinazioni"]

    con_apertura = {c["a_nodo"] for c in grafo["collegamenti"] if c["tipo"] == "apre"}
    oggetti = {o["id"]: o for o in grafo.get("oggetti", [])}
    con_apertura |= _conseguenze(grafo)
    uscite_nodo, uscite_combinazione = {}, {}
    for c in grafo["collegamenti"]:
        if c["da_combinazione"] is not None:
            uscite_combinazione.setdefault(c["da_combinazione"], []).append(c)
        else:
            uscite_nodo.setdefault(c["da_nodo"], []).append(c)

    completati, aperti, bloccati = set(), set(), set()
    forzature, risolti, visti, fili = {}, {}, set(), set()
    fallimenti, esauriti = {}, set()
    azioni, partenze = 0, {}                     # partenze: a quante azioni è iniziato ogni conto
    scaduti, tardi = set(), set()

    def stato_di(nid):
        if nid in completati:
            return COMPLETATO
        forzatura = forzature.get(nid)
        if forzatura == "forza_blocca":
            return BLOCCATO
        if forzatura == "forza_apri":
            return APERTO
        if nid in bloccati and forzatura != "forza_sblocca":
            return BLOCCATO
        if nid in con_apertura:
            return APERTO if nid in aperti else NASCOSTO
        # Senza ingressi un nodo è disponibile da subito; un esito invece
        # deve essere raggiunto, altrimenti si completerebbe da solo.
        return NASCOSTO if nodi[nid]["tipo"] == "esito" else APERTO

    def completa(nid, uscite):
        completati.add(nid)
        for c in uscite:
            fili.add(c["id"])
            (aperti if c["tipo"] == "apre" else bloccati).add(c["a_nodo"])

    def fallisci(nid):
        if stato_di(nid) != APERTO or not nodi[nid]["tentativi"]:
            return
        fallimenti[nid] = fallimenti.get(nid, 0) + 1
        if fallimenti[nid] < nodi[nid]["tentativi"]:
            return
        esauriti.add(nid)
        bloccati.add(nid)
        forzature.pop(nid, None)
        avviene(nodi[nid]["fallimento_id"])

    def avviene(conseguenza):
        if conseguenza in nodi and stato_di(conseguenza) not in (COMPLETATO, BLOCCATO):
            completa(conseguenza, uscite_nodo.get(conseguenza, []))

    def conti():
        """Ciò che ha una scadenza e può ancora sparire: (chiave, limite)."""
        for oid, o in oggetti.items():
            preso = o["dopo"] == "sparisce" and o["nodi"] and all(stato_di(n) == COMPLETATO for n in o["nodi"])
            if o["scadenza"] and oid not in scaduti and not preso:
                yield ("oggetto", oid), o["scadenza"]
        for nid, n in nodi.items():
            if n["tipo"] == "quesito" and n["scadenza"] and stato_di(nid) == APERTO:
                yield ("quesito", nid), n["scadenza"]

    def in_vista(chiave):
        tipo, id_ = chiave
        if tipo == "quesito":
            return True
        o = oggetti[id_]
        return (o["vista"] is not None and azioni >= o["vista"]
                and (o["compare"] == "sempre" or not o["nodi"]
                     or any(stato_di(n) in (APERTO, COMPLETATO) for n in o["nodi"])))

    def passa_il_tempo():
        nonlocal azioni
        azioni += 1
        for chiave, limite in list(conti()):
            if chiave not in partenze or azioni - partenze[chiave] < limite:
                continue
            tipo, id_ = chiave
            if tipo == "quesito":
                tardi.add(id_)
                bloccati.add(id_)
                forzature.pop(id_, None)
                avviene(nodi[id_]["scadenza_id"])
            else:
                scaduti.add(id_)
                altrove = {n for oid, o in oggetti.items() if oid not in scaduti for n in o["nodi"]}
                bloccati.update(set(oggetti[id_]["nodi"]) - altrove)
                avviene(oggetti[id_]["scadenza_id"])

    def applica(mossa):
        nid = mossa["nodo_id"]
        if mossa["tipo"] == "esame":
            # Prima l'effetto, poi il tempo: ciò che prendono all'ultimo è loro
            if nid in nodi and nid not in completati:
                completa(nid, uscite_nodo.get(nid, []))
            assesta_esiti()
            passa_il_tempo()
            return
        if mossa["tipo"] == "risolvi":
            combinazione = combinazioni.get(mossa["combinazione_id"])
            if combinazione is None or combinazione["quesito_id"] in completati:
                return
            quesito = combinazione["quesito_id"]
            risolti[quesito] = combinazione["id"]
            completa(quesito, uscite_combinazione.get(combinazione["id"], []))
        elif nid not in nodi:
            return
        elif mossa["tipo"] == "completa":
            if nid not in completati:
                completa(nid, uscite_nodo.get(nid, []))
        elif mossa["tipo"] == "fallito":
            fallisci(nid)
        else:
            forzature[nid] = mossa["tipo"]
            if mossa["tipo"] != "forza_blocca":
                # Riaprire a mano restituisce tutti i tentativi e tutto il tempo
                fallimenti.pop(nid, None)
                esauriti.discard(nid)
                tardi.discard(nid)
                partenze.pop(("quesito", nid), None)

    def assesta_esiti():
        cambiato = True
        while cambiato:
            cambiato = False
            for nid, nodo in nodi.items():
                if nodo["tipo"] == "esito" and stato_di(nid) == APERTO:
                    completa(nid, uscite_nodo.get(nid, []))
                    cambiato = True

    def assesta():
        """Completa gli esiti aperti finché nulla cambia, poi annota i quesiti
        in vista e fa partire i conti: ciò che si apre e si blocca nella stessa
        catena non è mai stato visibile al gruppo."""
        assesta_esiti()
        for chiave, _ in conti():
            if chiave not in partenze and in_vista(chiave):
                partenze[chiave] = azioni
        visti.update(nid for nid, nodo in nodi.items()
                     if nodo["tipo"] == "quesito" and stato_di(nid) == APERTO)

    assesta()
    for mossa in mosse:
        applica(mossa)
        assesta()

    stati = {nid: stato_di(nid) for nid in nodi}
    rimasti = {nid: n["tentativi"] - fallimenti.get(nid, 0) for nid, n in nodi.items()
               if n["tipo"] == "quesito" and n["tentativi"] and stati[nid] == APERTO}
    restano = {chiave: limite - (azioni - partenze[chiave]) for chiave, limite in conti() if chiave in partenze}
    return Stato(stati, risolti, visti, fili, rimasti, esauriti, azioni, restano, scaduti, tardi)


def _conseguenze(grafo):
    """Azioni che avvengono da sole, a tentativi o tempo finiti: non sono
    possibili prima di allora, a meno che si ottengano anche esaminando."""
    oggetti = grafo.get("oggetti", [])
    da_sole = {n["fallimento_id"] for n in grafo["nodi"].values() if n["tentativi"]}
    da_sole |= {x["scadenza_id"] for x in (*grafo["nodi"].values(), *oggetti) if x["scadenza"]}
    return da_sole - {None} - {n for o in oggetti for n in o["nodi"]}


def novita(grafo, prima, dopo):
    """Cosa mostrare al gruppo dopo una mossa, nell'ordine in cui raccontarlo."""
    def completati(tipo):
        return [nid for nid, n in grafo["nodi"].items()
                if n["tipo"] == tipo and dopo.stati[nid] == COMPLETATO and prima.stati[nid] != COMPLETATO]

    chiusi = [nid for nid, n in grafo["nodi"].items()
              if n["tipo"] == "quesito" and prima.stati[nid] == APERTO and dopo.stati[nid] == BLOCCATO]
    return [{"tipo": tipo, "nodo_id": nid} for tipo, ids in (
        ("prova", completati("prova")), ("deduzione", completati("quesito")),
        ("esito", completati("esito")), ("chiusa", chiusi)) for nid in ids]


def _combinazioni_complete(grafo, quesito_id):
    spazi = grafo["nodi"][quesito_id]["spazi"]
    return [c for c in grafo["combinazioni"].values()
            if c["quesito_id"] == quesito_id and len(c["prove"]) == spazi]


def trova_combinazione(grafo, quesito_id, prove):
    """Id della combinazione che corrisponde alle prove, in qualsiasi ordine."""
    if len(set(prove)) != len(prove):
        return None
    for c in _combinazioni_complete(grafo, quesito_id):
        if set(c["prove"]) == set(prove):
            return c["id"]
    return None


def pulisci_piazzamenti(grafo, stato, piazzamenti):
    """Una riga per ogni quesito aperto, lunga quanto i suoi spazi, con le sole
    prove ancora valide: grafo e partita possono essere cambiati nel frattempo."""
    risultato = {}
    for nid, nodo in grafo["nodi"].items():
        if nodo["tipo"] != "quesito" or stato.stati[nid] != APERTO:
            continue
        riga = []
        for prova in (piazzamenti.get(nid) or [])[:nodo["spazi"]]:
            valida = (prova in grafo["nodi"]
                      and grafo["nodi"][prova]["tipo"] == "prova"
                      and stato.stati[prova] == COMPLETATO
                      and prova not in riga)
            riga.append(prova if valida else None)
        risultato[nid] = riga + [None] * (nodo["spazi"] - len(riga))
    return risultato


def vicoli_ciechi(grafo, stato):
    """Quesiti aperti che non si possono più risolvere, perché ogni
    combinazione richiede una prova non raccolta e ormai bloccata."""
    risultato = []
    for nid, nodo in grafo["nodi"].items():
        if nodo["tipo"] != "quesito" or stato.stati[nid] != APERTO:
            continue
        complete = _combinazioni_complete(grafo, nid)
        if complete and all(any(stato.stati[p] == BLOCCATO for p in c["prove"]) for c in complete):
            risultato.append(nid)
    return risultato


def _raggiungibili(grafo):
    """Nodi che almeno una partita può completare, ignorando i blocchi."""
    nodi = grafo["nodi"]
    ingressi = {}
    for c in grafo["collegamenti"]:
        if c["tipo"] == "apre":
            ingressi.setdefault(c["a_nodo"], []).append(c)

    # nodo -> quesiti che lo fanno avvenire a tentativi o tempo finiti
    da_quesiti = {}
    for nid, n in nodi.items():
        for limite, conseguenza in (("tentativi", "fallimento_id"), ("scadenza", "scadenza_id")):
            if n[limite] and n[conseguenza]:
                da_quesiti.setdefault(n[conseguenza], []).append(nid)

    condizionati = {*ingressi, *_conseguenze(grafo)}
    raggiunti = {nid for nid, n in nodi.items() if nid not in condizionati and n["tipo"] != "esito"}
    raggiunti |= {o["scadenza_id"] for o in grafo.get("oggetti", []) if o["scadenza"]} & set(nodi)

    def attivabile(filo):
        if filo["da_combinazione"] is None:
            return filo["da_nodo"] in raggiunti
        combinazione = grafo["combinazioni"][filo["da_combinazione"]]
        # Le combinazioni incomplete hanno già il loro avviso: qui contano solo
        # le prove impossibili, per non segnalare a cascata tutto ciò che segue.
        return (combinazione["quesito_id"] in raggiunti
                and all(p in raggiunti for p in combinazione["prove"]))

    cambiato = True
    while cambiato:
        cambiato = False
        for nid in condizionati:
            if nid not in raggiunti and (any(attivabile(f) for f in ingressi.get(nid, []))
                                         or any(q in raggiunti for q in da_quesiti.get(nid, []))):
                raggiunti.add(nid)
                cambiato = True
    return raggiunti


def avvisi(grafo, nodi_in_scena=None):
    """Problemi di costruzione da segnalare nell'editor. Non impediscono di giocare.
    nodi_in_scena: i nodi collegati a un oggetto, o None se non ci sono ancora scene."""
    risultato = []

    def avvisa(nid, codice, testo):
        risultato.append({"nodo_id": nid, "codice": codice, "testo": testo})

    raggiunti = _raggiungibili(grafo)
    for nid, nodo in grafo["nodi"].items():
        if nid not in raggiunti:
            avvisa(nid, "irraggiungibile", "Nessuna strada porta a questo nodo.")
        if nodo["tipo"] == "prova" and nodi_in_scena is not None and nid not in nodi_in_scena:
            avvisa(nid, "fuori_scena", "Non è in nessuna scena: potrai raccoglierla solo dalla regia.")
        if nodo["tipo"] != "quesito":
            continue
        proprie = [c for c in grafo["combinazioni"].values() if c["quesito_id"] == nid]
        if not proprie:
            avvisa(nid, "senza_combinazioni", "Il quesito non ha ancora combinazioni valide.")
        if any(len(c["prove"]) != nodo["spazi"] for c in proprie):
            avvisa(nid, "combinazione_incompleta",
                   f"Una combinazione non ha esattamente {nodo['spazi']} "
                   f"{'prova' if nodo['spazi'] == 1 else 'prove'}.")
        insiemi = [frozenset(c["prove"]) for c in proprie if len(c["prove"]) == nodo["spazi"]]
        if len(set(insiemi)) != len(insiemi):
            avvisa(nid, "combinazione_doppia", "Due combinazioni usano le stesse prove.")
    return risultato
