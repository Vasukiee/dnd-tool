import pytest

from revisione import accettati, applica, valida


def cand():
    return [
        {"nome": "Silenzio 1", "tipo": "silenzio", "tempo": 152.8, "loop_da": 137.9, "confidenza": 0.9},
        {"nome": "Climax 1 (colpo)", "tipo": "climax_colpo", "tempo": 159.8, "loop_da": None, "confidenza": 1.0},
        {"nome": "Salita 1", "tipo": "salita", "tempo": 14.2, "loop_da": None, "confidenza": 0.3},
    ]


def test_accetta_scarta_e_copia_solo_accettati():
    c = cand()
    applica(c, "a 1 2")
    applica(c, "s 3")
    assert [m["nome"] for m in accettati(c)] == ["Silenzio 1", "Climax 1 (colpo)"]
    applica(c, "r 2")
    assert len(accettati(c)) == 1


def test_ritocchi_e_formati_di_tempo():
    c = cand()
    applica(c, "t 1 2:32,5")
    applica(c, "l 1 140")
    applica(c, 'n 2 "Climax finale"')
    assert c[0]["tempo"] == 152.5 and c[0]["loop_da"] == 140.0 and c[0]["ritoccato"]
    assert c[1]["nome"] == "Climax finale"
    applica(c, "l 1 -")
    assert c[0]["loop_da"] is None


def test_aggiunta_manuale_accettata_e_ordinata():
    c = cand()
    applica(c, '+ "Entrano le percussioni" 75.095')
    assert c[1]["nome"] == "Entrano le percussioni" and c[1]["stato"] == "accettato"


def test_valida_come_app():
    ok = valida([{"nome": "B", "tempo": 20, "loop_da": 15}, {"nome": "A", "tempo": 5.12345}])
    assert [m["nome"] for m in ok] == ["A", "B"] and ok[0]["tempo"] == 5.123
    with pytest.raises(ValueError):
        valida([{"nome": "X", "tempo": 1}, {"nome": "x", "tempo": 2}])  # nomi uguali
    with pytest.raises(ValueError):
        valida([{"nome": "X", "tempo": 10, "loop_da": 9.95}])  # loop troppo a ridosso
    with pytest.raises(ValueError):
        valida([{"nome": f"m{i}", "tempo": i} for i in range(101)])


def test_errori_di_comando():
    c = cand()
    with pytest.raises(ValueError):
        applica(c, "a 9")
    with pytest.raises(ValueError):
        applica(c, "zz 1")
