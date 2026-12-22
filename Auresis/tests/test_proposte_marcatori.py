"""Pulsante "Imposta i marcatori proposti" nell'editor dei marcatori."""
import json

import db

CANDIDATI = [
    {"nome": "Silenzio 1", "tipo": "silenzio", "tempo": 152.8, "loop_da": 137.9, "confidenza": 0.9},
    {"nome": "Salita 1", "tipo": "salita", "tempo": 14.2, "loop_da": None, "confidenza": 0.3,
     "stato": "scartato"},
    {"nome": "Climax 2 (colpo)", "tipo": "climax_colpo", "tempo": 159.8, "loop_da": None, "confidenza": 1.0},
]


def test_proposte_da_jsonb_o_testo_senza_scartati():
    attese = [
        {"nome": "Silenzio 1", "tempo": 152.8, "loop_da": 137.9},
        {"nome": "Climax 2 (colpo)", "tempo": 159.8, "loop_da": None},
    ]
    assert db.get_proposte_marcatori({"marcatori_auto": {"candidati": CANDIDATI}}) == attese
    assert db.get_proposte_marcatori({"marcatori_auto": json.dumps({"candidati": CANDIDATI})}) == attese
    assert db.get_proposte_marcatori({"marcatori_auto": None}) == []
    assert db.get_proposte_marcatori({}) == []
    assert db.get_proposte_marcatori({"marcatori_auto": "non è json"}) == []


def _traccia_file(proposte):
    file_path = db.get_file_audio_disponibili()[0]
    tid = db.add_traccia_audio("Prova proposte", "Test", tipo_sorgente="file", file_path=file_path)
    conn = db.get_connection()
    cur = conn.cursor()
    cur.execute("UPDATE tracce_audio SET marcatori_auto = ? WHERE id = ?",
                (json.dumps({"candidati": proposte}) if proposte is not None else None, tid))
    conn.commit()
    conn.close()
    return tid


def test_editor_mostra_il_pulsante_con_le_proposte(master):
    tid = _traccia_file(CANDIDATI)
    pagina = master.get(f"/audio/{tid}/marcatori").get_data(as_text=True)
    assert "Imposta i marcatori proposti" in pagina
    assert "<strong>2</strong> marcatori" in pagina  # lo scartato non conta
    assert "Salita 1" not in pagina


def test_editor_senza_proposte_niente_pulsante(master):
    tid = _traccia_file(None)
    pagina = master.get(f"/audio/{tid}/marcatori").get_data(as_text=True)
    assert "Imposta i marcatori proposti" not in pagina


def test_proposte_non_valide_niente_pulsante(master):
    doppioni = [{"nome": "Climax", "tempo": 10}, {"nome": "climax", "tempo": 20}]
    tid = _traccia_file(doppioni)
    pagina = master.get(f"/audio/{tid}/marcatori").get_data(as_text=True)
    assert "Imposta i marcatori proposti" not in pagina
