"""Cosa può vedere la finestra live, che viene trasmessa su Discord.

Tutto ciò che arriva alla live passa da vista_live: si parte da una pagina
vuota e si aggiunge solo ciò che il gruppo ha scoperto. Un segreto che non è
qui non può comparire, nemmeno nel sorgente della pagina.
"""
from indagini_motore import APERTO, BLOCCATO, COMPLETATO

VISTE = ("sipario", "scena", "tabellone")


def oggetto_presente(oggetto, stato):
    """Se l'oggetto si vede nella scena in questo momento della partita."""
    if oggetto["id"] in stato.scaduti:
        return False
    stati = [stato.stati[e["nodo_id"]] for e in oggetto["esami"] if e["nodo_id"] is not None]
    if not stati:
        return True
    if all(x == COMPLETATO for x in stati):
        return oggetto["dopo"] == "resta"
    # Un oggetto comparso resta finché ha dato tutto, anche se una parte è bloccata
    return oggetto["compare"] == "sempre" or any(x in (APERTO, COMPLETATO) for x in stati)


def scena_in_onda(scene, live):
    """La scena scelta, o la prima se quella scelta è stata eliminata."""
    scelta = [s for s in scene if s["id"] == live.get("scena_id")]
    return (scelta or scene or [None])[0]


def _chiuso(grafo, stato, nid):
    """Un quesito che il gruppo aveva davanti e che ora è bloccato."""
    return (nid in grafo["nodi"] and grafo["nodi"][nid]["tipo"] == "quesito"
            and stato.stati[nid] == BLOCCATO and nid in stato.visti)


def _scena(scena, stato):
    campi = ("id", "immagine_id", "x", "y", "larghezza", "altezza", "rotazione",
             "specchio_x", "specchio_y", "opacita")
    return {
        "id": scena["id"], "sfondo_id": scena["sfondo_id"], "adattamento": scena["adattamento"],
        "oggetti": [{c: o[c] for c in campi} for o in scena["oggetti"] if oggetto_presente(o, stato)],
    }


def _base(nodo):
    return {c: nodo[c] for c in ("id", "tipo", "titolo", "immagine_id")}


def _causa(grafo, stato, nid):
    """Cosa ha chiuso la strada, se il gruppo lo conosce."""
    if nid in stato.esauriti:
        return "Tentativi esauriti"
    if nid in stato.tardi:
        return "Troppo tardi"
    for c in grafo["collegamenti"]:
        if c["tipo"] == "blocca" and c["a_nodo"] == nid and c["id"] in stato.fili:
            da = c["da_nodo"] or grafo["combinazioni"][c["da_combinazione"]]["quesito_id"]
            if not grafo["nodi"][da]["segreta"]:
                return grafo["nodi"][da]["titolo"]
    return None


def _tabellone(grafo, stato, piazzamenti, live):
    """Note e fili. Le prove non sono note: stanno in archivio, e la pagina le
    appende tra un quesito e ciò che ne nasce."""
    archivio = [{**_base(n), "testo": n["testo"]} for nid, n in grafo["nodi"].items()
                if n["tipo"] == "prova" and stato.stati[nid] == COMPLETATO]
    note, azioni = {}, {}
    for nid, nodo in grafo["nodi"].items():
        nota = {**_base(nodo), "x": nodo["x"], "y": nodo["y"], "stato": stato.stati[nid], "testo": nodo["testo"]}
        if nodo["tipo"] == "quesito":
            if nid in piazzamenti:
                note[nid] = {**nota, "spazi": piazzamenti[nid], "tentativi": nodo["tentativi"],
                             "rimasti": stato.rimasti.get(nid)}
            elif nid in stato.risolti:
                combinazione = grafo["combinazioni"][stato.risolti[nid]]
                # Una risposta forzata può usare prove che il gruppo non ha mai trovato
                spazi = [p if stato.stati[p] == COMPLETATO else None for p in combinazione["prove"]]
                note[nid] = {**nota, "stato": "risolto", "spazi": spazi, "deduzione": combinazione["testo"]}
            elif _chiuso(grafo, stato, nid):
                note[nid] = {**nota, "stato": "chiuso", "causa": _causa(grafo, stato, nid)}
        elif stato.stati[nid] == COMPLETATO:
            if nodo["tipo"] == "esito":
                note[nid] = {**nota, "esito_tipo": nodo["esito_tipo"]}
            elif nodo["tipo"] == "azione" and not nodo["segreta"]:
                # Il testo delle azioni resta alla regia: spesso sono appunti
                azioni[nid] = {**nota, "testo": ""}

    origini = {*note, *azioni, *(p["id"] for p in archivio)}
    fili = []
    for c in grafo["collegamenti"]:
        da = c["da_nodo"] or grafo["combinazioni"][c["da_combinazione"]]["quesito_id"]
        if c["tipo"] == "apre" and c["id"] in stato.fili and da in origini and c["a_nodo"] in note:
            fili.append({"da_nodo": da, "a_nodo": c["a_nodo"]})
    aprono = {f["da_nodo"] for f in fili}
    fuoco = live.get("fuoco")
    return {
        "archivio": archivio,
        "nodi": [*note.values(), *(a for nid, a in azioni.items() if nid in aprono)],
        "collegamenti": fili,
        "fuoco": fuoco if fuoco in piazzamenti else None,
    }


def _scheda(grafo, stato, scene, scheda):
    """La scheda in evidenza, o None se non è più vera (annullo, nodo eliminato)."""
    tipo = scheda["tipo"]
    if tipo in ("risultato", "risposta"):
        testo = scheda.get("testo", "")
        if tipo == "risultato":
            esame = next((e for s in scene for o in s["oggetti"] for e in o["esami"]
                          if e["id"] == scheda["esame_id"]), None)
            if esame is None or (esame["nodo_id"] and stato.stati[esame["nodo_id"]] != COMPLETATO):
                return None
            testo = esame["risultato"]
        return {"tipo": tipo, "titolo": "", "testo": testo, "immagine_id": None}
    nid = scheda["nodo_id"]
    nodo = grafo["nodi"].get(nid)
    if nodo is None:
        return None
    base = {**_base(nodo), "tipo": tipo, "testo": ""}
    if tipo in ("prova", "esito"):
        if nodo["tipo"] != tipo or stato.stati[nid] != COMPLETATO:
            return None
        return {**base, "testo": nodo["testo"], "esito_tipo": nodo["esito_tipo"] if tipo == "esito" else None}
    if tipo == "deduzione":
        if nid not in stato.risolti:
            return None
        return {**base, "testo": grafo["combinazioni"][stato.risolti[nid]]["testo"]}
    return {**base, "testo": _causa(grafo, stato, nid) or ""} if _chiuso(grafo, stato, nid) else None


def schede_valide(grafo, stato, scene, live):
    return [s for s in live.get("schede", []) if _scheda(grafo, stato, scene, s)]


def oggetto_in_esame(scene, stato, live):
    """L'oggetto aperto, se è ancora al suo posto; anche fuori onda, per la regia."""
    return next((o for s in scene for o in s["oggetti"]
                 if o["id"] == live.get("esame") and o["esaminabile"] and oggetto_presente(o, stato)), None)


def _scheda_oggetto(oggetto):
    """Uguale per ogni oggetto: non deve dire se nasconde qualcosa."""
    return {"tipo": "oggetto", "titolo": oggetto["nome"], "testo": oggetto["descrizione"],
            "immagine_id": oggetto["immagine_id"]}


def vista_live(titolo, grafo, stato, piazzamenti, scene, live):
    risultato = {"vista": "sipario", "titolo": titolo, "scena": None, "tabellone": None,
                 "scheda": None, "avviso": live.get("avviso", 0)}
    scena = scena_in_onda(scene, live)
    vista = live.get("vista", "sipario")
    if vista == "scena" and scena:
        risultato.update(vista="scena", scena=_scena(scena, stato))
    elif vista == "tabellone":
        risultato.update(vista="tabellone", tabellone=_tabellone(grafo, stato, piazzamenti, live))
    if risultato["vista"] != "sipario":
        schede = schede_valide(grafo, stato, scene, live)
        esame = oggetto_in_esame([scena], stato, live) if risultato["scena"] else None
        if schede:
            risultato["scheda"] = _scheda(grafo, stato, scene, schede[0])
        elif esame:
            risultato["scheda"] = _scheda_oggetto(esame)
    return risultato
