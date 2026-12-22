"""Tracce YouTube: editor dei marcatori, importazione da file, dati per il copione."""
import html
import io
import json
import re

import pytest

import copioni
import db

VIDEO = "Y3UH_9ZV1-A"
MARCATORI = [
    {"nome": "Silenzio 1", "tempo": 118.6, "loop_da": 103.2},
    {"nome": "Rientro 1", "tempo": 124.3, "loop_da": None},
]


@pytest.fixture
def traccia():
    tid = db.add_traccia_audio("In The Pool", "Test", youtube_id=VIDEO, timestamp_inizio=82)
    yield tid
    db.delete_traccia_audio(tid)


def _file(**extra):
    return {"formato": "auresis-marcatori", "versione": 1, "traccia": "In The Pool",
            "youtube_id": VIDEO, "marcatori": MARCATORI, **extra}


def _importa(cliente, tid, contenuto):
    if not isinstance(contenuto, bytes):
        contenuto = json.dumps(contenuto).encode()
    return cliente.post(f"/audio/{tid}/marcatori/importa",
                        {"file": (io.BytesIO(contenuto), "m.json")}, content_type="multipart/form-data")


def _salvati(tid):
    return db.get_marcatori(db.get_traccia_audio(tid))


def test_editor_aperto_anche_a_youtube(master, traccia):
    r = master.get(f"/audio/{traccia}/marcatori")
    pagina = r.get_data(as_text=True)
    assert r.status_code == 200
    assert f'data-youtube="{VIDEO}"' in pagina and 'data-inizio="82"' in pagina
    assert "Carica file marcatori" in pagina and "musica-youtube.js" in pagina
    assert f"/audio/{traccia}/marcatori" in master.get("/audio").get_data(as_text=True)


def test_importa_salva_i_marcatori(master, traccia):
    r = _importa(master, traccia, _file())
    assert r.status_code == 200 and r.get_json()["marcatori"] == MARCATORI
    assert _salvati(traccia) == MARCATORI


def test_importa_lista_semplice_e_json_di_batch(master, traccia):
    assert _importa(master, traccia, MARCATORI).status_code == 200
    candidati = [dict(MARCATORI[0], tipo="silenzio"), dict(MARCATORI[1], stato="scartato")]
    assert _importa(master, traccia, {"candidati": candidati}).status_code == 200
    assert _salvati(traccia) == MARCATORI[:1]


@pytest.mark.parametrize("contenuto, messaggio", [
    (_file(youtube_id="altro-video"), "altro video"),
    (_file(marcatori=[]), "non contiene marcatori"),
    ({"a": 1}, "non contiene marcatori"),
    (_file(marcatori="ciao"), "non valida"),
    (_file(marcatori=[{"nome": "X", "tempo": 1}, {"nome": "x", "tempo": 2}]), "due volte"),
    (_file(marcatori=[{"nome": "X", "tempo": float("nan")}]), "fuori dal brano"),
    (_file(marcatori=[{"nome": "X", "tempo": 10 ** 400}]), "Tempi non validi"),
    ({"candidati": 5}, "non contiene marcatori"),
    (b'[{"nome": "\\ud800", "tempo": 1}]', "bisogno di un nome"),
    (b"\xff\xfe non json", "JSON"),
    (b"[" * 200000, "JSON"),
    (b" " * (1024 * 1024 + 1), "troppo grande"),
    (b"42", "non valida"),
])
def test_file_sbagliato_non_tocca_quelli_salvati(master, traccia, contenuto, messaggio):
    db.set_marcatori(traccia, MARCATORI)
    r = _importa(master, traccia, contenuto)
    assert r.status_code == 400 and messaggio in r.get_json()["errore"]
    assert _salvati(traccia) == MARCATORI


def test_importa_solo_master_e_solo_youtube(anonimo, master, traccia):
    assert _importa(anonimo, traccia, _file()).status_code != 200
    assert _salvati(traccia) == []
    tid = db.add_traccia_audio("File", "Test", tipo_sorgente="file",
                               file_path=db.get_file_audio_disponibili()[0])
    assert _importa(master, tid, _file()).status_code == 400
    assert "Carica file marcatori" not in master.get(f"/audio/{tid}/marcatori").get_data(as_text=True)
    assert _importa(master, 999999, _file()).status_code == 404


def test_copione_porta_i_marcatori_youtube(traccia):
    nome = 'Climax "forte" <b>'
    db.set_marcatori(traccia, [{"nome": nome, "tempo": 5, "loop_da": None}])
    pagina = copioni._processa_audio_tags("@audio: In The Pool\n")
    grezzo = re.search(r'data-audio-marcatori="([^"]*)"', pagina).group(1)
    assert json.loads(html.unescape(grezzo))[0]["nome"] == nome
    assert "data-audio-src" not in pagina and "<b>" not in pagina


def test_nomi_dei_marcatori_mai_nel_copione_pubblico(anonimo, master, traccia):
    db.set_marcatori(traccia, [{"nome": "Morte di Aldric", "tempo": 50, "loop_da": 40}])
    db.upsert_sessione_testo(971, "# Sessione 971: Prova\n\n## SCENA 1: UNO\n\n@audio: In The Pool\n")
    db.set_sessione_completata(971, True)
    pubblico = anonimo.get("/copioni/971")
    assert pubblico.status_code == 200 and VIDEO in pubblico.get_data(as_text=True)
    assert "Morte di Aldric" not in pubblico.get_data(as_text=True)
    assert "Morte di Aldric" in master.get("/copioni/971").get_data(as_text=True)


@pytest.mark.parametrize("video, avvisa", [(VIDEO, False), ("altro-video", True)])
def test_avviso_se_cambia_il_video(master, traccia, video, avvisa):
    db.set_marcatori(traccia, MARCATORI)
    r = master.post(f"/audio/{traccia}/modifica", {
        "nome": "In The Pool", "tipo_sorgente": "youtube", "youtube_id": video, "timestamp_inizio": "10"})
    assert r.status_code == 302 and r.location.endswith("/marcatori") == avvisa
    assert _salvati(traccia) == MARCATORI


def test_file_enorme_ha_un_errore_leggibile(master, traccia):
    r = master.post(f"/audio/{traccia}/marcatori/importa",
                    {"file": (io.BytesIO(b" " * (17 * 1024 * 1024)), "m.json")},
                    content_type="multipart/form-data", headers={"Accept": "application/json"})
    assert r.status_code == 413 and "troppo grande" in r.get_json()["errore"]
