"""Suono nel copione: la soundboard non tocca la musica e uscire dalla pagina non la spegne."""
import pytest

import copioni
import db

CON_SCENE = "# T\n\n## Una scena\n\nTesto."
SENZA_SCENE = "# T\n\nSolo testo."


def _pagina(cliente, testo):
    copioni.salva_testo_sessione(77, testo)
    db.set_sessione_completata(77, True)  # solo quelle finite sono aperte alla giocatrice
    r = cliente.get("/copioni/77")
    assert r.status_code == 200
    return r.get_data(as_text=True)


@pytest.mark.parametrize("testo", [CON_SCENE, SENZA_SCENE])
def test_master_non_perde_la_musica_uscendo(master, testo):
    pagina = _pagina(master, testo)
    assert "beforeunload" in pagina and "window.open(" in pagina
    # Il backup è un download: va riconosciuto, non aperto in una scheda
    assert "const BACKUP = '/esporta-backup'" in pagina


@pytest.mark.parametrize("testo", [CON_SCENE, SENZA_SCENE])
def test_giocatrice_senza_soundboard_ne_domande_in_uscita(anonimo, testo):
    pagina = _pagina(anonimo, testo)
    assert 'id="soundboard-grid"' not in pagina
    assert "beforeunload" not in pagina and "window.open(" not in pagina


@pytest.mark.parametrize("testo", [CON_SCENE, SENZA_SCENE])
def test_effetti_fuori_dal_riquadro_della_musica(master, testo):
    pagina = _pagina(master, testo)
    soundboard = pagina.split("const SESSION_KEY", 1)[1].split("</script>", 1)[0]
    assert "new Audio()" in soundboard
    assert "audio-widget-content" not in soundboard
