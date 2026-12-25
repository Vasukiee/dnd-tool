"""La cronaca divisa in episodi e sessioni."""
import re

import pytest

import app as registro
import cronaca
import db


@pytest.fixture
def storia(database):
    """Episodio 1 con due sessioni, episodio 2 in cui il conto riparte da 1, e un evento sciolto."""
    uno, due = db.add_episodio(1, "La baia"), db.add_episodio(2, "La cattedrale")
    db.add_evento(1, "Sbarco", episodio_id=uno)
    db.add_evento(2, "Naufragio", episodio_id=uno)
    db.add_evento(1, "Portone", episodio_id=due)
    db.add_evento(1, "Custode", episodio_id=due)
    db.add_evento(9, "Prologo")
    return uno, due


def leggi(risposta):
    return risposta.get_data(as_text=True)


def test_per_episodi(storia):
    gruppi = cronaca.per_episodi(db.get_all_eventi(), db.get_all_episodi())
    assert [(g["numero"], g["quanti"], [(s["sessione"], [e["riassunto"] for e in s["eventi"]]) for s in g["sessioni"]])
            for g in gruppi] == [
        (2, 2, [(1, ["Custode", "Portone"])]),
        (1, 2, [(2, ["Naufragio"]), (1, ["Sbarco"])]),
        (None, 1, [(9, ["Prologo"])])]


def test_per_sessioni_non_mescola_numeri_uguali(storia):
    assert [(g["episodio_numero"], g["sessione"]) for g in cronaca.per_sessioni(db.get_all_eventi())] == [
        (2, 1), (1, 2), (1, 1), (None, 9)]


def test_un_episodio_vuoto_si_vede_e_quello_senza_no(database):
    db.add_episodio(1)
    assert [g["numero"] for g in cronaca.per_episodi([], db.get_all_episodi())] == [1]


def corrente(pagina):
    """La voce accesa nell'archivio degli episodi."""
    archivio = pagina.split('class="archivio"')[1].split("</nav>")[0]
    return re.sub(r"<[^>]+>|\s+", " ", re.search(r'<a [^>]*aria-current="page"[^>]*>(.*?)</a>', archivio, re.S)[1])


def test_le_due_viste_e_la_scelta_resta(client, storia):
    assert "La cattedrale" in corrente(leggi(client.get("/eventi")))
    assert "Tutte le sessioni" in corrente(leggi(client.get("/eventi?vista=sessioni")))
    tutte = leggi(client.get("/eventi"))
    assert "Tutte le sessioni" in corrente(tutte)
    assert all(e in tutte for e in ("Sbarco", "Naufragio", "Portone", "Custode", "Prologo"))
    assert client.get("/eventi?vista=altro").status_code == 200


def test_il_rapporto_mostra_solo_l_episodio_scelto(client, storia):
    uno, due = storia
    pagina = leggi(client.get(f"/eventi?aperto={uno}"))
    assert "La baia" in corrente(pagina) and "Sbarco" in pagina and "Portone" not in pagina
    assert "Archiviato" in pagina and "In corso" not in pagina
    assert "In corso" in leggi(client.get(f"/eventi?aperto={due}"))
    sciolti = leggi(client.get("/eventi?aperto=0"))
    assert "Prologo" in sciolti and "Sbarco" not in sciolti and "In corso" not in sciolti
    assert "Portone" in leggi(client.get("/eventi?aperto=999"))      # non esiste: il più recente


def test_nel_rapporto_gli_eventi_vanno_in_ordine_di_gioco(client, storia):
    pagina = leggi(client.get("/eventi"))
    assert pagina.index("Portone") < pagina.index("Custode")
    assert pagina.index("02-1") < pagina.index("Portone")


@pytest.mark.parametrize("valore, attesa", [("2026-07-15 12:00:00", "15/07/2026"), (None, ""), ("ieri", "")])
def test_data_breve(valore, attesa):
    assert cronaca.data_breve(valore) == attesa


def test_dopo_un_episodio_si_resta_su_quello(client, storia):
    uno, _ = storia
    pagina = leggi(client.post(f"/episodi/{uno}/modifica", data={"numero": "1", "titolo": "La baia"}, follow_redirects=True))
    assert "La baia" in corrente(pagina)
    pagina = leggi(client.post("/episodi/nuovo", data={"numero": "7", "titolo": "Il faro"}, follow_redirects=True))
    assert "Il faro" in corrente(pagina) and "Ancora nessun evento" in pagina


def test_episodi_nuovo_modifica_elimina(client, storia):
    uno, due = storia
    client.post("/episodi/nuovo", data={"numero": "3", "titolo": " Il faro "})
    assert [(e["numero"], e["titolo"]) for e in db.get_all_episodi()][0] == (3, "Il faro")
    assert "già un episodio 2" in leggi(client.post(f"/episodi/{uno}/modifica", data={"numero": "2", "titolo": "x"},
                                                     follow_redirects=True))
    client.post(f"/episodi/{uno}/modifica", data={"numero": "1", "titolo": "La baia perduta"})
    assert db.get_all_episodi()[-1]["titolo"] == "La baia perduta"
    client.post(f"/episodi/{due}/elimina")
    eventi = {e["riassunto"]: e["episodio_numero"] for e in db.get_all_eventi()}
    assert eventi["Custode"] is None and eventi["Sbarco"] == 1 and len(eventi) == 5     # gli eventi restano


@pytest.mark.parametrize("numero", ["", "0", "-2", "abc", "10000"])
def test_numeri_sbagliati(client, storia, numero):
    prima = (db.get_all_episodi(), db.get_all_eventi())
    client.post("/episodi/nuovo", data={"numero": numero})
    client.post("/eventi/nuovo", data={"sessione": numero, "riassunto": "No"})
    client.post("/eventi/sposta", data={"da_sessione": "9", "sessione": numero})
    assert (db.get_all_episodi(), db.get_all_eventi()) == prima


def test_sposta_una_sessione_intera(client, storia):
    uno, due = storia
    client.post("/eventi/sposta", data={"da_episodio": "", "da_sessione": "9", "episodio_id": due, "sessione": "2"})
    client.post("/eventi/sposta", data={"da_episodio": due, "da_sessione": "1", "episodio_id": due, "sessione": "4"})
    dove = {e["riassunto"]: (e["episodio_numero"], e["sessione"]) for e in db.get_all_eventi()}
    assert dove == {"Prologo": (2, 2), "Portone": (2, 4), "Custode": (2, 4), "Sbarco": (1, 1), "Naufragio": (1, 2)}


def test_un_episodio_inesistente_non_rompe_nulla(client, storia):
    client.post("/eventi/nuovo", data={"sessione": "1", "riassunto": "Fantasma", "episodio_id": "999"})
    client.post("/eventi/sposta", data={"da_sessione": "9", "sessione": "9", "episodio_id": "999"})
    assert {e["riassunto"]: e["episodio_id"] for e in db.get_all_eventi()}["Prologo"] is None
    assert client.post("/episodi/999/elimina").status_code == 302
    assert client.get("/eventi/999/modifica").status_code == 302


def test_modulo_propone_l_ultima_sessione_e_modifica(client, storia):
    uno, due = storia
    pagina = leggi(client.get("/eventi/nuovo"))
    assert re.search(rf'<option value="{due}" selected', pagina) and 'name="sessione" min="1" max="9999" required value="1"' in pagina
    evento = next(e for e in db.get_all_eventi() if e["riassunto"] == "Sbarco")
    assert "Sbarco" in leggi(client.get(f"/eventi/{evento['id']}/modifica"))
    client.post(f"/eventi/{evento['id']}/modifica",
                data={"sessione": "3", "riassunto": "Sbarco all'alba", "episodio_id": due, "conseguenze_attive": ""})
    dopo = next(e for e in db.get_all_eventi() if e["id"] == evento["id"])
    assert (dopo["riassunto"], dopo["episodio_id"], dopo["sessione"], dopo["conseguenze_attive"]) == ("Sbarco all'alba", due, 3, None)


def test_sommario(client, storia, monkeypatch):
    pagina = leggi(client.get("/"))
    assert "Episodio 2" in pagina and "La cattedrale" in pagina and "01" in pagina
    monkeypatch.setattr(registro, "modalita_giocatrice_attiva", True)
    assert client.get("/eventi").status_code == 200


def test_senza_episodi_niente_archivio(client):
    assert "La cronaca è vuota" in leggi(client.get("/eventi"))
    db.add_evento(3, "Il Custode")
    assert "Episodio" not in leggi(client.get("/")).split("<main")[1]
    pagina = leggi(client.get("/eventi?vista=episodi"))
    assert "Il Custode" in pagina and 'class="archivio"' not in pagina


def test_resta_aperto_l_episodio_su_cui_si_lavora(client, storia):
    uno, _ = storia
    risposta = client.post("/eventi/nuovo", data={"sessione": "2", "riassunto": "Relitto", "episodio_id": uno})
    pagina = leggi(client.get(risposta.headers["Location"]))
    assert "La baia" in corrente(pagina) and "Relitto" in pagina
    assert "La cattedrale" in corrente(leggi(client.get("/eventi")))


@pytest.fixture
def eventi(storia):
    return {e["riassunto"]: e["id"] for e in db.get_all_eventi()}


def colonna(pagina):
    return re.sub(r"<[^>]+>|\s+", " ", pagina.split('class="ritrovamenti"')[1].split("</ul>")[0])


def test_sigle(storia, eventi):
    sigle = cronaca.sigle(cronaca.per_sessioni(db.get_all_eventi()))
    assert {n: sigle[i] for n, i in eventi.items()} == {
        "Portone": ("02-1", "A"), "Custode": ("02-1", "B"), "Naufragio": ("01-2", "A"), "Sbarco": ("01-1", "A"),
        "Prologo": ("9", "A")}
    molti = [{"episodio_numero": 1, "sessione": 1, "eventi": [{"id": i} for i in range(28, 0, -1)]}]
    assert [cronaca.sigle(molti)[i][1] for i in (1, 26, 27, 28)] == ["A", "Z", "AA", "BB"]


def test_ritrovamenti_aggiungi_modifica_elimina(client, storia, eventi):
    uno, due = storia
    client.post("/ritrovamenti/nuovo", data={"nome": " Chiave ", "evento_id": eventi["Custode"]})
    risposta = client.post("/ritrovamenti/nuovo", data={"nome": "Bussola", "evento_id": eventi["Sbarco"]})
    pagina = leggi(client.get(risposta.headers["Location"]))
    assert "La baia" in corrente(pagina) and "Bussola" in colonna(pagina) and "Chiave" not in colonna(pagina)
    assert "Chiave 02-1 B" in " ".join(colonna(leggi(client.get("/eventi"))).split())
    tutte = colonna(leggi(client.get("/eventi?vista=sessioni")))
    assert tutte.index("Chiave") < tutte.index("Bussola")

    chiave = next(r["id"] for r in db.get_all_ritrovamenti() if r["nome"] == "Chiave")
    client.post(f"/ritrovamenti/{chiave}/modifica", data={"nome": "Chiave rotta", "evento_id": eventi["Sbarco"]})
    assert [(r["nome"], r["episodio_id"]) for r in db.get_all_ritrovamenti()] == [("Bussola", uno), ("Chiave rotta", uno)]
    client.post(f"/ritrovamenti/{chiave}/elimina")
    assert [r["nome"] for r in db.get_all_ritrovamenti()] == ["Bussola"]
    assert client.post("/ritrovamenti/999/elimina").status_code == 302


@pytest.mark.parametrize("nome, evento", [("", "1"), ("  ", "1"), ("Chiave", ""), ("Chiave", "999"), ("Chiave", "abc")])
def test_ritrovamenti_incompleti(client, storia, nome, evento):
    assert "Servono il nome" in leggi(client.post("/ritrovamenti/nuovo", data={"nome": nome, "evento_id": evento},
                                                  follow_redirects=True))
    assert db.get_all_ritrovamenti() == []


def test_un_evento_con_ritrovamenti_non_si_elimina(client, storia, eventi):
    client.post("/ritrovamenti/nuovo", data={"nome": "Bussola", "evento_id": eventi["Sbarco"]})
    pagina = leggi(client.post(f"/eventi/{eventi['Sbarco']}/elimina", follow_redirects=True))
    assert "1 ritrovamento" in pagina and "Sbarco" in pagina
    assert len(db.get_all_ritrovamenti()) == 1


def test_i_ritrovamenti_seguono_la_sessione_spostata(client, storia, eventi):
    _, due = storia
    client.post("/ritrovamenti/nuovo", data={"nome": "Mappa", "evento_id": eventi["Prologo"]})
    client.post("/eventi/sposta", data={"da_episodio": "", "da_sessione": "9", "episodio_id": due, "sessione": "2"})
    assert "Mappa 02-2 A" in " ".join(colonna(leggi(client.get("/eventi"))).split())
