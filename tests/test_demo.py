"""La demo deve essere giocabile: nessun avviso e tutti i finali raggiungibili."""
import pytest

import crea_demo
import indagini_db as idb
import indagini_motore as motore
import indagini_scene_db as sdb


@pytest.fixture
def demo(database):
    indagine = crea_demo.crea_demo()
    scene = sdb.get_scene(indagine)
    grafo = {**idb.get_grafo(indagine), "oggetti": sdb.oggetti_per_motore(scene, {s["id"]: 0 for s in scene})}
    # I nodi si creano nell'ordine di NODI: due testimonianze hanno lo stesso titolo
    return grafo, dict(zip(crea_demo.NODI, sorted(grafo["nodi"])))


def gioca(demo, *passi):
    """Un passo è un nodo da completare o (quesito, prove). Ogni passo deve essere ammesso."""
    grafo, id_ = demo[:2]
    mosse = []
    for passo in passi:
        stato = motore.calcola_stato(grafo, mosse)
        nodo, prove = passo if isinstance(passo, tuple) else (passo, None)
        assert stato.stati[id_[nodo]] == "aperto", passo
        if prove:
            assert all(stato.stati[id_[p]] == "completato" for p in prove), passo
            combinazione = motore.trova_combinazione(grafo, id_[nodo], [id_[p] for p in prove])
            assert combinazione, passo
            mosse.append({"id": 0, "tipo": "risolvi", "nodo_id": id_[nodo], "combinazione_id": combinazione})
        else:
            mosse.append({"id": 0, "tipo": "completa", "nodo_id": id_[nodo], "combinazione_id": None})
    return motore.calcola_stato(grafo, mosse)


SERRA = ["calice", "oleandro", "guanti", "orologio", ("morto", ["calice", "oleandro"])]
FIALA = ["calice", "cassetto", "fiala", "guanti", ("morto", ["calice", "fiala"])]


def test_nessun_avviso(demo):
    grafo, _ = demo
    [indagine] = idb.elenca_indagini()
    in_scena = {e["nodo_id"] for s in sdb.get_scene(indagine["id"]) for o in s["oggetti"] for e in o["esami"]}
    assert motore.avvisi(grafo, in_scena) == []


@pytest.mark.parametrize("finale,passi", [
    ("fine_tobia", [*SERRA, "accusa", ("elena_serra", ["guanti"]), ("chi_serra", ["orologio", "oleandro"])]),
    ("fine_elena", [*SERRA, ("elena_serra", ["guanti"]), "spilla", ("chi_serra", ["guanti", "spilla"])]),
    ("fine_medico", [*FIALA, "lettera", ("elena_fiala", ["lettera"]), ("chi_fiala", ["fiala", "lettera"])]),
    ("fine_vera", [*FIALA, ("elena_fiala", ["guanti"]), "spilla", ("chi_fiala", ["fiala", "spilla"])])])
def test_ogni_finale_si_raggiunge(demo, finale, passi):
    stato = gioca(demo, *passi)
    raggiunti = [f for f in crea_demo.SOLUZIONI if stato.stati[demo[1][f]] == "completato"]
    assert raggiunti == [finale]


@pytest.mark.parametrize("strada,muta,risposta,parla", [
    (SERRA, "tobia", ["orologio"], "elena_serra"), (FIALA, "morandi", ["calice"], "elena_fiala")])
def test_solo_una_testimonianza_porta_avanti(demo, strada, muta, risposta, parla):
    aperti = lambda *passi: {n for n, i in demo[1].items() if n in crea_demo.NODI
                             and crea_demo.NODI[n][0] == "quesito" and gioca(demo, *passi).stati[i] == "aperto"}
    assert aperti(*strada) == {muta, parla}
    assert aperti(*strada, (muta, risposta)) == {parla}
    assert len(aperti(*strada, (parla, ["guanti"]))) == 2


def test_finiti_i_tentativi_arriva_l_alba(demo):
    grafo, id_ = demo
    fallito = {"id": 0, "tipo": "fallito", "nodo_id": id_["morto"], "combinazione_id": None}
    stato = motore.calcola_stato(grafo, [fallito] * 3)
    assert stato.stati[id_["alba"]] == stato.stati[id_["fine_vuota"]] == "completato"
    assert motore.calcola_stato(grafo, [fallito] * 2).stati[id_["morto"]] == "aperto"


def test_ogni_oggetto_della_demo_si_presenta_da_se():
    """Nome e descrizione si vedono in live: nessuno deve restare vuoto."""
    for _, _, oggetti in crea_demo.SCENE:
        for o in oggetti:
            assert o[5] and o[6] and o[8]


def esami(quanti, nodo=None):
    return [{"id": 0, "tipo": "esame", "nodo_id": nodo, "combinazione_id": None}] * quanti


def test_la_lettera_brucia_se_nessuno_la_prende(demo):
    grafo, id_ = demo
    stato = motore.calcola_stato(grafo, esami(4))
    assert (stato.stati[id_["lettera"]], stato.stati[id_["cenere"]]) == ("bloccato", "completato")
    presa = motore.calcola_stato(grafo, [*esami(3), *esami(1, id_["lettera"]), *esami(3)])
    assert (presa.stati[id_["lettera"]], presa.stati[id_["cenere"]]) == ("completato", "nascosto")


def test_tobia_se_ne_va(demo):
    grafo, id_ = demo
    assert motore.calcola_stato(grafo, esami(7)).stati[id_["tobia"]] == "bloccato"


def test_vicolo_cieco_segnalato(demo):
    grafo, id_ = demo
    passo = lambda n: {"id": 0, "tipo": "completa", "nodo_id": id_[n], "combinazione_id": None}
    mosse = [passo(n) for n in ("fiala", "guanti", "accusa")] + esami(4) + [
        {"id": 0, "tipo": "forza_apri", "nodo_id": id_["chi_fiala"], "combinazione_id": None}]
    assert id_["chi_fiala"] in motore.vicoli_ciechi(grafo, motore.calcola_stato(grafo, mosse))


def test_la_partita_in_live_non_cambia(database):
    mia = idb.crea_partita(idb.crea_indagine("Mia"), "Vera")
    crea_demo.crea_demo()
    assert idb.get_partita_attiva() == mia


def test_immagini_mancanti_non_lasciano_una_demo_a_meta(database, monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(crea_demo, "CARTELLA", str(tmp_path / "demo"))
    assert crea_demo.installa() is False
    assert idb.elenca_indagini() == []
    assert "calice.png" in capsys.readouterr().out


def test_un_errore_a_meta_non_lascia_nulla(database, monkeypatch):
    def guasto(*_):
        raise RuntimeError("guasto")
    monkeypatch.setattr(crea_demo.sdb, "crea_oggetto", guasto)
    with pytest.raises(RuntimeError):
        crea_demo.installa()
    assert idb.elenca_indagini() == []


def test_una_demo_rimasta_a_meta_viene_sostituita(database):
    """Quella lasciata dalla prima versione dello script: solo nodi, senza collegamenti."""
    monca = idb.crea_indagine(crea_demo.TITOLO)
    idb.crea_nodo(monca, "prova", "Il calice")
    assert crea_demo.installa() is True
    [i] = idb.elenca_indagini()
    assert i["id"] != monca and i["numero_nodi"] == len(crea_demo.NODI)


def test_una_demo_completa_non_si_tocca(database):
    crea_demo.installa()
    [prima] = idb.elenca_indagini()
    idb.elimina_partita(prima["partite"][0]["id"])
    assert crea_demo.installa() is False
    assert [i["id"] for i in idb.elenca_indagini()] == [prima["id"]]


def test_rifai_la_ricrea_da_capo(database):
    altra = idb.crea_indagine("Mia")
    crea_demo.installa()
    vecchia = max(i["id"] for i in idb.elenca_indagini())
    assert crea_demo.installa(rifai=True) is True
    ids = {i["id"] for i in idb.elenca_indagini()}
    assert altra in ids and vecchia not in ids and len(ids) == 2
