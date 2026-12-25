"""Raggruppa gli eventi della cronaca. Qui non si legge il database: gli eventi
arrivano già in ordine, dal più recente (vedi db.get_all_eventi).

Una sessione è la coppia (episodio, numero): così "Sessione 1" può esistere in
ogni episodio."""
from datetime import datetime, timezone
from itertools import groupby


def data_breve(valore):
    """La data di inserimento, che il database tiene in UTC, come 13/12/2026. Vuota se manca."""
    try:
        return datetime.fromisoformat(valore).replace(tzinfo=timezone.utc).astimezone().strftime("%d/%m/%Y")
    except (TypeError, ValueError):
        return ""


def per_sessioni(eventi):
    """[{episodio_id, episodio_numero, episodio_titolo, sessione, eventi}]"""
    gruppi = []
    for (episodio_id, sessione), voci in groupby(eventi, key=lambda e: (e["episodio_id"], e["sessione"])):
        voci = list(voci)
        gruppi.append({"episodio_id": episodio_id, "sessione": sessione, "eventi": voci,
                       "episodio_numero": voci[0]["episodio_numero"], "episodio_titolo": voci[0]["episodio_titolo"]})
    return gruppi


def sigle(sessioni):
    """{id evento: (sessione, lettera)}, per esempio ("03-2", "B"): la lettera segue
    l'ordine di gioco e si raddoppia dopo la Z."""
    risultato = {}
    for s in sessioni:
        numero = f"{s['episodio_numero']:02d}-{s['sessione']}" if s["episodio_numero"] else str(s["sessione"])
        for i, evento in enumerate(reversed(s["eventi"])):
            risultato[evento["id"]] = (numero, chr(ord("A") + i % 26) * (i // 26 + 1))
    return risultato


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
