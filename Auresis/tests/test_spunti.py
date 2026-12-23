"""Spunti di conversazione: blocco @spunti del copione, stato e vista giocatrice."""
import json

import pytest

import copioni
import db
from blueprints import indagini as bp_indagini

BLOCCO = """@spunti: 4-18 | Il carrettiere
Il figlio di Berto.
- Il suo lavoro
- La visita di <Berto>
@fine-spunti"""


@pytest.fixture(autouse=True)
def senza_cache():
    bp_indagini._cache_polling.clear()
    yield
    bp_indagini._cache_polling.clear()


@pytest.fixture
def indagine():
    """Indagine visibile con un indizio in scena 1 e uno in scena 2."""
    conn = db.get_connection()
    cur = conn.cursor()
    cur.execute("INSERT INTO indagini (titolo, visibile_giocatrice) VALUES (%s, TRUE) RETURNING id", ("Prova",))
    iid = cur.fetchone()[0]
    conn.commit()
    conn.close()
    db.add_nodo(iid, 11, "Uno")
    db.add_nodo(iid, 21, "Due")
    return iid


def _mostra(master, iid, nome="Berto", voci=("La galleria",), promemoria="Un vecchio minatore."):
    return master.post(f"/indagini/{iid}/spunti", json={
        "azione": "mostra", "nome": nome, "promemoria": promemoria, "voci": list(voci)})


def _player(cliente, iid):
    bp_indagini._cache_polling.clear()
    return cliente.get(f"/indagini/{iid}/stato-player").get_json()


def _chiesto(master, iid, voce, chiesto=True, nome="Berto"):
    return master.post(f"/indagini/{iid}/spunti", json={
        "azione": "chiesto", "nome": nome, "voce": voce, "chiesto": chiesto})


def _html(testo, per_master=True):
    copioni.salva_testo_sessione(77, testo)
    return copioni.renderizza_sessione(77, per_master=per_master)


# --- Copione ---

def test_blocco_diventa_comandi_per_il_master():
    _, html, _ = _html(f"# T\n\n## SCENA 1\n\nPrima.\n\n{BLOCCO}\n\nDopo.\n\n## SCENA 2\n")
    assert 'data-indagine-id="4"' in html
    assert "Il carrettiere" in html and "Il figlio di Berto." in html
    assert "La visita di &lt;Berto&gt;" in html and "<Berto>" not in html
    assert "@spunti" not in html and "@fine-spunti" not in html and "@@" not in html
    assert "Prima." in html and "Dopo." in html


def test_titoli_dopo_il_blocco_restano_nell_indice():
    _, _, titoli = _html(f"# T\n\n## SCENA 1\n\n{BLOCCO}\n\n## SCENA 2\n")
    assert [t["testo"] for t in titoli] == ["SCENA 1", "SCENA 2"]


VARIANTI = f"@varianti: Quale?\n@versione: A\n{BLOCCO}\n\nTesto A.\n@versione: B\nTesto B.\n@fine-varianti"
NON_CHIUSO = BLOCCO.replace("\n@fine-spunti", "")


@pytest.mark.parametrize("testo", [BLOCCO, VARIANTI, NON_CHIUSO, BLOCCO.replace("\n", "\r\n")])
def test_copione_pubblico_senza_tracce_del_blocco(testo):
    _, html, _ = _html(f"# T\n\n{testo}\n\n**(Master)** Dopo il blocco.", per_master=False)
    for segreto in ("carrettiere", "figlio di Berto", "Il suo lavoro", "La visita", "spunti"):
        assert segreto not in html
    assert "Dopo il blocco." in html


def test_blocco_dentro_una_versione():
    _, html, _ = _html(f"# T\n\n{VARIANTI}")
    assert html.count('class="copione-spunti"') == 1
    assert "Testo A." in html and "Testo B." in html and "@@" not in html


@pytest.mark.parametrize("seguito", [
    "**(Master)** Continua.", "> \"Continua.\"", "_Se la giocatrice insiste: Continua._",
    "### Continua.", "@audio: Continua.", "---\n\nContinua."])
def test_blocco_non_chiuso_non_mangia_il_copione(seguito):
    _, html, _ = _html(f"# T\n\n{NON_CHIUSO}\n\n{seguito}")
    assert "Continua." in html.split("copione-spunti--errore")[1].split("</div>", 1)[1]


def test_la_ricerca_della_giocatrice_non_trova_gli_spunti(master, anonimo):
    copioni.salva_testo_sessione(77, f"# T\n\nTesto comune.\n\n{BLOCCO}")
    db.set_sessione_completata(77, True)
    assert "Il suo lavoro" not in anonimo.get("/cerca?q=suo+lavoro").get_data(as_text=True)
    assert "comune" in anonimo.get("/cerca?q=Testo+comune").get_data(as_text=True)
    assert "/copioni/77" in master.get("/cerca?q=suo+lavoro").get_data(as_text=True)


# --- Stato ---

def test_senza_partita_non_c_e_nessun_biglietto(anonimo, indagine):
    assert _player(anonimo, indagine)["spunti"] is None


def test_mostra_arriva_alla_giocatrice(master, anonimo, indagine):
    assert _mostra(master, indagine).status_code == 200
    atteso = {"nome": "Berto", "promemoria": "Un vecchio minatore.",
              "voci": [{"testo": "La galleria", "chiesto": False}]}
    assert _player(anonimo, indagine)["spunti"] == atteso
    pagina = anonimo.get(f"/indagini/{indagine}/player").get_data(as_text=True)
    assert "La galleria" in pagina


def test_seconda_tappa_aggiunge_e_conserva(master, anonimo, indagine):
    _mostra(master, indagine)
    _chiesto(master, indagine, "La galleria")
    _mostra(master, indagine, voci=("la galleria", "La voce"), promemoria="")
    s = _player(anonimo, indagine)["spunti"]
    assert s["promemoria"] == "Un vecchio minatore."
    assert s["voci"] == [{"testo": "La galleria", "chiesto": True}, {"testo": "La voce", "chiesto": False}]


def test_tornare_da_un_personaggio_ritrova_il_suo_biglietto(master, anonimo, indagine):
    _mostra(master, indagine)
    _chiesto(master, indagine, "La galleria")
    _mostra(master, indagine, nome="Orsola", voci=("Il marito",))
    s = _player(anonimo, indagine)["spunti"]
    assert s["nome"] == "Orsola" and "galleria" not in json.dumps(s)
    _mostra(master, indagine)
    assert _player(anonimo, indagine)["spunti"]["voci"] == [{"testo": "La galleria", "chiesto": True}]


def test_chiesto_si_puo_annullare(master, anonimo, indagine):
    _mostra(master, indagine)
    _chiesto(master, indagine, "La galleria")
    _chiesto(master, indagine, "La galleria", False)
    assert _player(anonimo, indagine)["spunti"]["voci"][0]["chiesto"] is False


def test_voce_non_mostrata_rifiutata(master, anonimo, indagine):
    _mostra(master, indagine)
    risposta = _chiesto(master, indagine, "Segreto")
    assert risposta.status_code == 409
    assert "Segreto" not in json.dumps(_player(anonimo, indagine))


def test_chiudi_e_cambio_scena(master, anonimo, indagine):
    _mostra(master, indagine)
    master.post(f"/indagini/{indagine}/spunti", json={"azione": "chiudi"})
    assert _player(anonimo, indagine)["spunti"] is None
    _mostra(master, indagine)
    for scena in (2, 1):  # tornare indietro non lo fa ricomparire
        master.post(f"/indagini/{indagine}/avanza-scena", json={"scena_corrente": scena})
        assert _player(anonimo, indagine)["spunti"] is None


def test_scena_solo_gif_senza_biglietto(master, anonimo, indagine):
    _mostra(master, indagine)
    conn = db.get_connection()
    conn.cursor().execute(
        "INSERT INTO scene_indagine (indagine_id, numero_scena, solo_gif) VALUES (%s, 1, TRUE)", (indagine,))
    conn.commit()
    conn.close()
    assert _player(anonimo, indagine)["spunti"] is None


def test_solo_il_master_comanda(anonimo, indagine):
    assert anonimo.get(f"/indagini/{indagine}/spunti").status_code != 200
    assert _mostra(anonimo, indagine).status_code != 200
    assert _player(anonimo, indagine)["spunti"] is None


@pytest.mark.parametrize("dati", [
    {}, [], {"azione": "boh"}, {"azione": "mostra", "nome": "", "voci": ["a"]},
    {"azione": "mostra", "nome": "X", "voci": "abc"}, {"azione": "mostra", "nome": "X", "voci": [1]},
    {"azione": "mostra", "nome": "X", "voci": [], "promemoria": ""}])
def test_dati_non_validi(master, indagine, dati):
    assert master.post(f"/indagini/{indagine}/spunti", json=dati).status_code == 400


def test_indagine_inesistente(master):
    assert _mostra(master, 999999).status_code == 404


# --- Casi trovati in revisione ---

@pytest.mark.parametrize("riga", ["@indizio: 4-181 | La chiave", "@audio: Brano", "@tempo: 4 | Passa"])
def test_direttiva_dentro_il_blocco_esce_e_non_scopre_le_voci(anonimo, riga):
    testo = f"# T\n\n@spunti: 4-18 | Berto\nIl minatore.\n- Il lavoro\n{riga}\n- La visita notturna\n@fine-spunti\n\nDopo."
    _, html, _ = _html(testo)
    assert 'data-voce="Il lavoro"' in html and 'data-voce="La visita notturna"' in html
    assert riga.split("| ")[-1].split(": ")[-1] in html
    _, pubblico, _ = _html(testo, per_master=False)
    assert "visita notturna" not in pubblico and "minatore" not in pubblico
    db.set_sessione_completata(77, True)
    assert "La visita notturna" not in anonimo.get("/cerca?q=visita+notturna").get_data(as_text=True)


@pytest.mark.parametrize("corpo", [
    "Promemoria\n- La visita alla\n  galleria SEGRETA\n- Altro SEGRETA",
    "_Promemoria SEGRETA_\n- a", "Uno SEGRETA\n\nDue SEGRETA\n- a SEGRETA"])
@pytest.mark.parametrize("chiusura", ["", "\n@finespunti", "\n@fine-spunti."])
def test_blocco_non_chiuso_mai_pubblico(corpo, chiusura):
    _, html, _ = _html(f"# T\n\n@spunti: 4-18 | X\n{corpo}{chiusura}\n\n**(Master)** Dopo.", per_master=False)
    assert "SEGRETA" not in html and "spunti" not in html and "Dopo." in html


def test_blocco_non_chiuso_non_si_puo_mostrare():
    """Un elenco del copione che segue non deve finire tra le voci da mostrare."""
    _, html, _ = _html(f"# T\n\n{NON_CHIUSO}\n\n- Segreto del master\n\n**(Master)** Dopo.")
    assert "@fine-spunti" in html and "Segreto del master" in html and "Dopo." in html
    assert "data-voce=" not in html and 'data-spunti="mostra"' not in html


@pytest.mark.parametrize("corpo", ["", "- " + "a" * 401, "\n".join(f"- v{i}" for i in range(41)), "![x](y.png)\n- a"])
def test_blocco_che_il_server_rifiuterebbe_avvisa_subito(corpo):
    _, html, _ = _html(f"# T\n\n@spunti: 4-1 | X\n{corpo}\n@fine-spunti")
    assert "copione-spunti--errore" in html and 'data-spunti="mostra"' not in html


def test_niente_marcatori_di_formattazione_sul_biglietto():
    _, html, _ = _html("# T\n\n@spunti: 4 | **Berto**\nFiglio di _Tino_.\n- **Lavoro** e *casa*\n@fine-spunti")
    assert 'data-nome="Berto"' in html and 'data-promemoria="Figlio di Tino."' in html
    assert 'data-voce="Lavoro e casa"' in html


def test_chiudi_senza_partita_non_ne_crea_una(master, indagine):
    risposta = master.post(f"/indagini/{indagine}/spunti", json={"azione": "chiudi"})
    assert risposta.get_json() == {"spunti": None}
    assert db.get_cronologia_attiva(indagine) is None


def test_solo_gif_il_master_lo_sa(master, indagine):
    _mostra(master, indagine)
    conn = db.get_connection()
    conn.cursor().execute(
        "INSERT INTO scene_indagine (indagine_id, numero_scena, solo_gif) VALUES (%s, 1, TRUE)", (indagine,))
    conn.commit()
    conn.close()
    assert master.get(f"/indagini/{indagine}/spunti").get_json() == {"spunti": None}
    risposta = _mostra(master, indagine)
    assert risposta.status_code == 409 and "GIF" in risposta.get_json()["error"]


def test_mostra_mentre_cambia_scena(master, anonimo, indagine, monkeypatch):
    """Il cambio scena arriva mentre "mostra" sta già lavorando: il biglietto
    va nella scena nuova e non riaffiora in quella vecchia."""
    _mostra(master, indagine, nome="Altro")
    vera = db.modifica_spunti

    def in_ritardo(cid, applica):
        monkeypatch.setattr(db, "modifica_spunti", vera)
        master.post(f"/indagini/{indagine}/avanza-scena", json={"scena_corrente": 2})
        return vera(cid, applica)

    monkeypatch.setattr(db, "modifica_spunti", in_ritardo)
    assert _mostra(master, indagine).get_json()["spunti"]["nome"] == "Berto"
    assert _player(anonimo, indagine)["spunti"]["nome"] == "Berto"
    master.post(f"/indagini/{indagine}/avanza-scena", json={"scena_corrente": 1})
    assert _player(anonimo, indagine)["spunti"] is None
