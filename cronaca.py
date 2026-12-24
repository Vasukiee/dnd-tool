"""Raggruppa gli eventi della cronaca. Qui non si legge il database: gli eventi
arrivano già in ordine, dal più recente (vedi db.get_all_eventi).

Una sessione è la coppia (episodio, numero): così "Sessione 1" può esistere in
ogni episodio."""
from itertools import groupby


def per_sessioni(eventi):
    """[{episodio_id, episodio_numero, episodio_titolo, sessione, eventi}]"""
    gruppi = []
    for (episodio_id, sessione), voci in groupby(eventi, key=lambda e: (e["episodio_id"], e["sessione"])):
        voci = list(voci)
        gruppi.append({"episodio_id": episodio_id, "sessione": sessione, "eventi": voci,
                       "episodio_numero": voci[0]["episodio_numero"], "episodio_titolo": voci[0]["episodio_titolo"]})
    return gruppi


def per_episodi(eventi, episodi):
    """[{id, numero, titolo, sessioni, quanti}] con gli episodi ancora vuoti; in
    fondo, se serve, un gruppo con id None per gli eventi senza episodio."""
    sessioni = per_sessioni(eventi)
    risultato = []
    for episodio in [*episodi, {"id": None, "numero": None, "titolo": ""}]:
        sue = [s for s in sessioni if s["episodio_id"] == episodio["id"]]
        if sue or episodio["id"] is not None:
            risultato.append({**episodio, "sessioni": sue, "quanti": sum(len(s["eventi"]) for s in sue)})
    return risultato
