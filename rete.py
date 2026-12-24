"""La rete attorno a un personaggio, ricavata da ciò che ha in comune con gli
altri: fazione, luogo, incarichi. Non c'è nulla da compilare."""
import math

MASSIMO = 9         # oltre, i nomi si coprirebbero
RAGGIO = 200        # del cerchio su cui stanno i nodi, nelle unità del disegno


def legami(npc, tutti, incarichi):
    """Chi ha qualcosa in comune con npc, prima chi ha di più.
    incarichi: {id del personaggio: nomi dei suoi incarichi}."""
    miei = incarichi.get(npc["id"], set())
    risultato = []
    for altro in tutti:
        if altro["id"] == npc["id"]:
            continue
        motivi = []
        if npc["fazione_id"] and altro["fazione_id"] == npc["fazione_id"]:
            motivi.append("stessa fazione")
        if npc["location_attuale_id"] and altro["location_attuale_id"] == npc["location_attuale_id"]:
            motivi.append("stesso luogo")
        motivi += sorted(miei & incarichi.get(altro["id"], set()))
        if motivi:
            risultato.append({"id": altro["id"], "nome": altro["nome"], "stato": altro.get("stato"), "motivi": motivi})
    risultato.sort(key=lambda n: (-len(n["motivi"]), n["nome"]))
    return risultato


def posto(indice, quanti):
    """Dove sta un nodo: distribuiti in cerchio, mai esattamente in cima o in
    fondo, dove i nomi finirebbero uno sull'altro."""
    angolo = -math.pi / 2 + (indice + 0.5) * 2 * math.pi / quanti
    return {"x": round(RAGGIO * math.cos(angolo), 1), "y": round(RAGGIO * math.sin(angolo), 1)}


def disegna(npc, tutti, incarichi):
    trovati = legami(npc, tutti, incarichi)[:MASSIMO]
    return [{**n, **posto(i, len(trovati))} for i, n in enumerate(trovati)]
