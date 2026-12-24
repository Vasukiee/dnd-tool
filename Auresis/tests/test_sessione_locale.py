"""Avvio della sessione dal PC: una copia di una versione precedente o una copia
nuova che non riesce non devono impedire di giocare, né far perdere qualcosa."""
import glob
import json
import sqlite3

import pytest

import db
import sessione_locale
import sincronia
from test_sincronia import _riga, _scoperti, online, pc  # noqa: F401 - online e pc sono fixture


@pytest.fixture
def avvio(pc, online, tmp_path, monkeypatch):
    """_prepara_copia sulla copia di prova. `avvio.copie` conta le copie nuove."""
    copia_vera = sincronia.copia_campagna
    monkeypatch.setattr(sessione_locale, "COPIA", pc.percorso)
    monkeypatch.setattr(sessione_locale, "CARTELLA", str(tmp_path))

    def avvia(*argomenti):
        # Il programma parte ogni volta da zero, con la copia che trova
        avvia.sincronia = sincronia.Sincronia(pc.percorso, online.connetti)
        sessione_locale._prepara_copia(avvia.sincronia, "--senza-copia" in argomenti, {})
        return avvia.sincronia

    def copia(conn, destinazione, schema):
        avvia.copie += 1
        copia_vera(conn, destinazione, schema, online.leggi_tabella)

    avvia.copie = 0
    monkeypatch.setattr(sincronia, "copia_campagna", copia)
    yield avvia
    avvia.sincronia._chiudi_online()


def _invecchia(percorso, *campi):
    """Riporta la copia a prima che l'app conoscesse questi campi della partita."""
    conn = sincronia.apri_copia(percorso)
    for campo in campi:
        conn.execute(f"ALTER TABLE cronologie_indagine DROP COLUMN {campo}")
    for r in conn.execute("SELECT locale_id, confermato FROM _sincronia").fetchall():
        conf = json.loads(r["confermato"])
        for campo in campi:
            del conf["visto"][campo], conf["base"][campo]
        conn.execute("UPDATE _sincronia SET confermato = ? WHERE locale_id = ?",
                     (json.dumps(conf), r["locale_id"]))
    conn.commit()
    conn.close()


@pytest.mark.parametrize("argomenti", [(), ("--senza-copia",)])
def test_parte_con_una_copia_di_una_versione_precedente(avvio, pc, online, argomenti):
    db.sblocca_nodo(2, True, 1)
    _invecchia(pc.percorso, "alba_tacche", "alba_attiva", "spunti")
    s = avvio(*argomenti)
    assert _scoperti(online) == [1, 2]  # ciò che mancava online è partito
    assert not s.avvisi
    assert db.get_cronologia_attiva(1)["alba_tacche"] == 0
    assert avvio.copie == (0 if argomenti else 1)


def test_campo_nuovo_cambiato_durante_la_sessione_arriva_online(avvio, pc, online):
    """I valori di partenza si fissano una volta sola: se si ricalcolassero a
    ogni lettura, il campo sembrerebbe sempre già inviato."""
    _invecchia(pc.percorso, "alba_tacche")
    s = avvio("--senza-copia")
    assert _riga(online, "alba_tacche") == (0,)
    conn = sincronia.apri_copia(pc.percorso)
    conn.execute("UPDATE cronologie_indagine SET alba_tacche = 3 WHERE id = 1")
    conn.commit()
    conn.close()
    s.stato()
    s.invia()
    s.invia(finale=True)
    assert _riga(online, "alba_tacche") == (3,)
    assert not s.avvisi


def test_campo_nuovo_gia_cambiato_online_non_viene_coperto(avvio, pc, online):
    _invecchia(pc.percorso, "alba_tacche")
    online.sql("UPDATE cronologie_indagine SET alba_tacche = 5 WHERE id = 1")
    db.sblocca_nodo(2, True, 1)
    avvio("--senza-copia")
    assert _riga(online, "alba_tacche") == (5,)


def test_partita_senza_campi_nuovi_ed_eliminata_sul_pc(avvio, pc, online):
    _invecchia(pc.percorso, "alba_tacche")
    db.elimina_cronologia(1)
    avvio("--senza-copia")
    assert _riga(online, "nome") == ("Partita",)


@pytest.mark.parametrize("errore, detto", [
    (sqlite3.IntegrityError("NOT NULL constraint failed: npc.nome"), "npc.nome"),
    (sqlite3.OperationalError("database or disk is full"), "disco del PC è pieno"),
    (OSError(28, "No space left on device"), "disco del PC è pieno"),
    (KeyError("campo_nuovo"), "KeyError: 'campo_nuovo'"),
])
def test_copia_nuova_non_riuscita_si_gioca_con_quella_vecchia(
        avvio, pc, online, monkeypatch, capsys, errore, detto):
    db.sblocca_nodo(2, True, 1)

    def si_rompe(conn, tabella):
        if tabella == "nodi_indagine":
            raise errore
        return type(online).leggi_tabella(conn, tabella)
    monkeypatch.setattr(online, "leggi_tabella", si_rompe)
    s = avvio()
    uscita = capsys.readouterr().out
    assert avvio.copie == 1 and detto in uscita and "copia già sul PC" in uscita
    assert db.get_stato_nodi_cronologia(1)[2]["scoperto"]
    # La copia vecchia è intera e il collegamento continua a funzionare
    db.sblocca_nodo(3, True, 1)
    s.invia()
    assert _scoperti(online) == [1, 2, 3]


def test_riga_che_lo_schema_locale_rifiuta(avvio, pc, online, monkeypatch, capsys):
    """Il caso vero: un valore che online c'è e qui non è ammesso."""
    def con_un_nome_vuoto(conn, tabella):
        colonne, righe = type(online).leggi_tabella(conn, tabella)
        if tabella == "locations":
            i = colonne.index("nome")
            righe = [tuple(None if j == i else v for j, v in enumerate(r)) for r in righe]
        return colonne, righe
    monkeypatch.setattr(online, "leggi_tabella", con_un_nome_vuoto)
    avvio()
    assert "locations.nome" in capsys.readouterr().out
    assert db.get_cronologia_attiva(1)["nome"] == "Partita"


def test_se_l_invio_si_rompe_la_copia_non_viene_sostituita(avvio, pc, online, monkeypatch, capsys):
    db.sblocca_nodo(2, True, 1)
    manda = sincronia.Sincronia._manda

    def si_rompe(*_):
        raise KeyError("campo")
    monkeypatch.setattr(sincronia.Sincronia, "_manda", si_rompe)
    s = avvio()
    assert avvio.copie == 0 and "KeyError: 'campo'" in capsys.readouterr().out
    assert _scoperti(online) == [1]
    monkeypatch.setattr(sincronia.Sincronia, "_manda", manda)
    s.invia(finale=True)  # l'indizio era ancora lì, e parte
    assert _scoperti(online) == [1, 2]


def _messe_da_parte(cartella):
    """Gli indizi delle partite conservate prima di rifare la copia."""
    out = []
    for percorso in glob.glob(str(cartella / "non-inviata-*.db")):
        conn = sqlite3.connect(percorso)
        out.append([r[0] for r in conn.execute(
            "SELECT nodo_id FROM stato_nodi_cronologia WHERE scoperto = 1 ORDER BY nodo_id")])
        conn.close()
    return out


def test_partita_eliminata_online_in_sessione_si_conserva_al_riavvio(avvio, pc, online, tmp_path):
    """Che online non ci sia più lo si è scoperto in una sessione precedente:
    al riavvio va messa da parte lo stesso, prima di sostituire la copia."""
    online.sql("DELETE FROM cronologie_indagine WHERE id = 1")
    db.sblocca_nodo(2, True, 1)
    pc.invia()
    avvio()
    assert avvio.copie == 1 and _messe_da_parte(tmp_path) == [[1, 2]]
    avvio()  # la copia nuova non la contiene più: non si ripete
    assert avvio.copie == 2 and len(_messe_da_parte(tmp_path)) == 1


def test_se_non_si_puo_conservare_la_partita_la_copia_resta(avvio, pc, online, monkeypatch, tmp_path, capsys):
    """Online la partita non è entrata: senza averla messa da parte la copia
    nuova la cancellerebbe."""
    online.sql("DELETE FROM cronologie_indagine WHERE id = 1")
    db.sblocca_nodo(2, True, 1)
    monkeypatch.setattr(sessione_locale, "CARTELLA", str(tmp_path / "non-esiste"))
    for _ in range(2):  # neanche al secondo avvio
        avvio()
        assert avvio.copie == 0 and "copia già sul PC" in capsys.readouterr().out
        assert db.get_cronologia_attiva(1)["nome"] == "Partita"
    monkeypatch.setattr(sessione_locale, "CARTELLA", str(tmp_path))
    avvio()
    assert avvio.copie == 1 and _messe_da_parte(tmp_path) == [[1, 2]]


def test_copia_messa_da_parte_a_meta_non_resta(avvio, pc, online, monkeypatch, tmp_path, capsys):
    """Il disco si riempie mentre si conserva: un file incompleto sembrerebbe buono."""
    online.sql("DELETE FROM cronologie_indagine WHERE id = 1")
    db.sblocca_nodo(2, True, 1)

    class Pieno(sqlite3.Connection):
        def backup(self, a, **_):
            a.execute("CREATE TABLE a_meta (x)")
            raise sqlite3.OperationalError("database or disk is full")
    monkeypatch.setattr(sessione_locale, "_conserva_copia", lambda s, vera=sessione_locale._conserva_copia: (
        monkeypatch.setattr(s, "apri_copia", lambda p: sqlite3.connect(p, factory=Pieno)), vera(s)))
    avvio()
    assert avvio.copie == 0 and "disco del PC è pieno" in capsys.readouterr().out
    assert not glob.glob(str(tmp_path / "non-inviata-*"))


def test_senza_nessuna_copia_l_errore_e_leggibile(avvio, pc, online, monkeypatch, tmp_path):
    monkeypatch.setattr(sessione_locale, "COPIA", str(tmp_path / "mai-fatta.db"))

    def si_rompe(conn, tabella):
        raise KeyError("campo")
    monkeypatch.setattr(online, "leggi_tabella", si_rompe)
    with pytest.raises(SystemExit) as uscita:
        avvio()
    assert "KeyError: 'campo'" in str(uscita.value) and "non c'è ancora" in str(uscita.value)


def test_rete_caduta_dopo_la_copia_non_e_una_copia_fallita(avvio, pc, online, monkeypatch, capsys):
    connetti = online.connetti

    def connetti_e_cadi():
        conn = connetti()

        class Cade:
            def __getattr__(self, nome):
                return getattr(conn, nome)

            def rollback(self):
                raise sincronia.psycopg2.OperationalError("connessione caduta")
        return Cade()
    monkeypatch.setattr(online, "connetti", connetti_e_cadi)
    avvio()
    uscita = capsys.readouterr().out
    assert "Copia pronta" in uscita and "copia già sul PC" not in uscita


def test_avviso_se_manca_l_indirizzo_del_sito():
    for conf in ({}, {"REGISTRO_URL": ""}, {"REGISTRO_URL": "  "}):
        assert "REGISTRO_URL=" in sessione_locale._avviso_sito(conf)
    assert sessione_locale._avviso_sito({"REGISTRO_URL": "https://sito.example"}) is None
