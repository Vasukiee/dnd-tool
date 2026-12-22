import numpy as np

from analisi import carica_config, loop_silenzioso

CFG = carica_config()
FPS = 50


def _brano(durata, buchi=()):
    """Curve di un brano a volume costante, con buchi (da, a, dB sotto il resto)."""
    t = np.arange(int(durata * FPS)) / FPS
    db = np.full(len(t), -20.0)
    for da, a, giu in buchi:
        db[(t >= da) & (t < a)] -= giu
    return {"t": t, "pot": 10 ** (db / 10), "lento": db}


def test_loop_sui_punti_silenziosi():
    f = _brano(100, [(60.0, 60.4, 12), (79.2, 79.6, 12)])
    da, fine = loop_silenzioso(f, 0, 80.0, CFG)
    assert 59.95 <= da <= 60.1
    assert 79.7 <= fine <= 79.85  # il player sfuma fra fine-0.5 e fine-0.2


def test_inizio_mai_dentro_un_silenzio_lungo():
    f = _brano(100, [(55.0, 62.0, 40)])
    da, _ = loop_silenzioso(f, 0, 80.0, CFG)
    assert not 54 < da < 60.9


def test_a_parita_di_livello_vince_il_loop_lungo():
    da, fine = loop_silenzioso(_brano(100), 0, 80.0, CFG)
    assert fine == 80.0 and abs(fine - da - CFG["loop_youtube"]["durata_max_s"]) < 0.1


def test_rispetta_il_limite_e_rinuncia_se_non_c_e_spazio():
    f = _brano(100)
    assert loop_silenzioso(f, 70.0, 80.0, CFG)[0] >= 70.0
    assert loop_silenzioso(f, 76.0, 80.0, CFG) is None
