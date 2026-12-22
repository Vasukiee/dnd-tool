from esporta import finestra, in_tempo_video, nome_file


def test_finestra_intera_o_da_timestamp_inizio():
    assert finestra(245, 82, 900) == (0.0, 245.0)
    assert finestra(7450, 2106, 900) == (2106.0, 3006.0)
    assert finestra(1000, 500, 900) == (500.0, 1000.0)


def test_tempi_del_video_e_nomi_rinumerati():
    c = [
        {"nome": "Silenzio 1", "tempo": 5.0, "loop_da": None, "confidenza": 1},
        {"nome": "Silenzio 2", "tempo": 40.0, "loop_da": 3.0, "confidenza": 1},
        {"nome": "Climax 1 (onda)", "tempo": 50.0, "loop_da": 45.0, "confidenza": 1},
    ]
    out = in_tempo_video(c, 100, 110)
    assert [(m["nome"], m["tempo"], m["loop_da"]) for m in out] == [
        ("Silenzio 1", 140.0, None), ("Climax 1 (onda)", 150.0, 145.0)]


def test_oltre_cento_restano_i_piu_sicuri_in_ordine():
    c = [{"nome": f"Salita {i + 1}", "tempo": float(i), "loop_da": None, "confidenza": i / 200}
         for i in range(130)]
    out = in_tempo_video(c, 0, 0)
    assert len(out) == 100 and out[0]["tempo"] == 30.0 and out[0]["nome"] == "Salita 1"


def test_nome_file():
    assert nome_file({"id": 8, "nome": "Bloodborne OST - Hunter's Dream + Ambience"}) == \
        "08_bloodborne-ost-hunter-s-dream-ambience.json"
