"""Sessione dal PC: copia della campagna, invio degli indizi, lavagna.

Il database "online" qui è un secondo file SQLite. Con TEST_POSTGRES_URL (un
Postgres di prova: lo schema public viene AZZERATO) gli stessi test girano
anche su Postgres, come in produzione.
"""
import json
import os
import sqlite3
import threading

import pytest

import db
import sincronia
from blueprints.indagini import _applica_op_lavagna

RADICE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
URL_PG = os.environ.get("TEST_POSTGRES_URL")


def _schema(nome):
    with open(os.path.join(RADICE, nome), encoding="utf-8") as f:
        return f.read()


class _Cursore(sqlite3.Cursor):
    """Come quello di db, ma un errore non annulla l'intera transazione: su
    Postgres si torna al SAVEPOINT."""

    def execute(self, query, params=()):
        return super().execute(db._adatta_query_sqlite(query), params)


class _Connessione(sqlite3.Connection):
    def cursor(self, *_, **__):
        return super().cursor(_Cursore)


class OnlineSQLite:
    def __init__(self, cartella):
        self.percorso = str(cartella / "online.db")
        conn = sqlite3.connect(self.percorso)
        conn.executescript(_schema("schema.sql"))
        conn.close()

    def connetti(self):
        conn = sqlite3.connect(self.percorso, factory=_Connessione, check_same_thread=False, timeout=5)
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

    @staticmethod
    def leggi_tabella(online, tabella):
        cur = online.cursor()
        cur.execute(f"SELECT * FROM {tabella}")
        return [d[0] for d in cur.description], cur.fetchall()


class OnlinePostgres:
    leggi_tabella = staticmethod(sincronia._leggi_tabella)

    def __init__(self, cartella):
        conn = self.connetti()
        cur = conn.cursor()
        cur.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public")
        cur.execute(_schema("schema_postgres.sql"))
        conn.commit()
        conn.close()

    def connetti(self):
        return sincronia.connetti_postgres(URL_PG)


@pytest.fixture(params=["sqlite", pytest.param("postgres", marks=pytest.mark.skipif(
    not URL_PG, reason="serve TEST_POSTGRES_URL"))])
def online(request, tmp_path):
    o = OnlineSQLite(tmp_path) if request.param == "sqlite" else OnlinePostgres(tmp_path)

    def sql(query, *parametri):
        conn = o.connetti()
        cur = conn.cursor()
        cur.execute(query, parametri)
        righe = [tuple(r) for r in cur.fetchall()] if cur.description else None
        conn.commit()
        conn.close()
        return righe

    o.sql = sql
    sql("ALTER TABLE cronologie_indagine DROP COLUMN spunti")  # il sito online è più indietro
    sql("INSERT INTO indagini (titolo, visibile_giocatrice) VALUES ('Le soglie', TRUE)")
    for n in (11, 12, 21, 31):
        sql("INSERT INTO nodi_indagine (indagine_id, numero_nodo, titolo) VALUES (1, %s, %s)", n, f"Indizio {n}")
    sql("INSERT INTO scene_indagine (indagine_id, numero_scena, solo_gif) VALUES (1, 3, TRUE)")
    sql("INSERT INTO cronologie_indagine (indagine_id, nome, attiva, scena_corrente, sipario_aperto)"
        " VALUES (1, 'Partita', TRUE, 1, FALSE)")
    sql("INSERT INTO stato_nodi_cronologia (cronologia_id, nodo_id, scoperto) VALUES (1, 1, TRUE)")
    sql("INSERT INTO sessioni_copioni (numero_sessione, testo_md) VALUES (6, 'Però «così»')")
    sql("INSERT INTO locations (nome) VALUES ('Forno')")
    sql("INSERT INTO sfondi_location (location_id, data, mime, aggiornato) VALUES (1, %s, 'image/png', NOW())"
        if request.param == "postgres" else
        "INSERT INTO sfondi_location (location_id, data, mime, aggiornato) VALUES (1, %s, 'image/png', CURRENT_TIMESTAMP)",
        b"\x89PNG\x00\xff")
    return o


@pytest.fixture
def pc(online, tmp_path, monkeypatch):
    """La copia sul PC, usata anche dalle funzioni di db."""
    percorso = str(tmp_path / "pc.db")
    s = sincronia.Sincronia(percorso, online.connetti)

    def copia():
        conn = online.connetti()
        sincronia.copia_campagna(conn, percorso, _schema("schema.sql"), online.leggi_tabella)
        conn.close()

    s.copia = copia
    copia()
    monkeypatch.setenv("SQLITE_PATH", percorso)
    yield s
    s._chiudi_online()


def _scoperti(online, cronologia=1):
    return [r[0] for r in online.sql("SELECT nodo_id FROM stato_nodi_cronologia"
                                     " WHERE cronologia_id = %s AND scoperto = TRUE ORDER BY nodo_id", cronologia)]


def _riga(online, campi, cronologia=1):
    return online.sql(f"SELECT {campi} FROM cronologie_indagine WHERE id = %s", cronologia)[0]


def test_la_copia_e_fedele(pc, online):
    conn = sincronia.apri_copia(pc.percorso)
    assert conn.execute("SELECT testo_md FROM sessioni_copioni").fetchone()[0] == "Però «così»"
    assert conn.execute("SELECT data FROM sfondi_location").fetchone()[0] == b"\x89PNG\x00\xff"
    conn.close()
    assert db.get_cronologia_attiva(1)["scena_corrente"] == 1
    assert db.get_scene_info(1, con_sfondi=True)  # le date copiate si leggono
    assert pc.invia() is False  # appena copiata non c'è niente da mandare


def test_indizio_sbloccato_arriva_online(pc, online):
    db.sblocca_nodo(2, True, 1)
    assert pc.invia() is True
    assert _scoperti(online) == [1, 2]
    assert pc.invia() is False


def test_la_sua_lavagna_resta_sempre_usabile(pc, online):
    """Online non arrivano il sipario chiuso né le scene solo GIF."""
    db.sblocca_nodo(2, True, 1)
    pc.invia()
    assert _riga(online, "sipario_aperto") == (True,)
    db.set_sipario_aperto(1, True)
    pc.invia()
    db.set_sipario_aperto(1, False)
    db.avanza_scena_cronologia(1, 3)  # solo GIF
    pc.invia(finale=True)
    assert _riga(online, "sipario_aperto, scena_corrente") == (True, 1)
    db.avanza_scena_cronologia(1, 2)  # pronta dietro al sipario: niente anticipazioni
    pc.invia()
    assert _riga(online, "sipario_aperto, scena_corrente") == (True, 1)
    db.set_sipario_aperto(1, True)
    pc.invia()
    assert _riga(online, "scena_corrente") == (2,)


def test_lavagna_usabile_gia_all_avvio(pc, online):
    """Online il sipario era rimasto chiuso, con la scena nuova già pronta
    dietro: si apre, ma sull'ultima scena che lei ha già visto."""
    online.sql("UPDATE cronologie_indagine SET scena_corrente = 2 WHERE id = 1")
    pc.copia()
    pc.riprendi_lavagne()
    assert pc.invia() is True
    assert _riga(online, "sipario_aperto, scena_corrente") == (True, 1)
    c = db.get_cronologia_attiva(1)
    assert (c["scena_corrente"], bool(c["sipario_aperto"])) == (2, False)  # sul PC non cambia niente
    db.set_sipario_aperto(1, True)
    pc.invia()
    assert _riga(online, "scena_corrente") == (2,)


def test_senza_indizi_il_sipario_online_resta_chiuso(pc, online):
    """Un'indagine preparata e mai giocata non si scopre da sola."""
    online.sql("UPDATE stato_nodi_cronologia SET scoperto = FALSE")
    pc.copia()
    pc.riprendi_lavagne()
    assert pc.invia() is False and _riga(online, "sipario_aperto") == (False,)


def test_scena_solo_gif_gia_online_viene_tolta(pc, online):
    online.sql("UPDATE cronologie_indagine SET scena_corrente = 3, sipario_aperto = TRUE WHERE id = 1")
    pc.copia()
    pc.riprendi_lavagne()
    pc.invia()
    assert _riga(online, "scena_corrente") == (1,)
    assert db.get_cronologia_attiva(1)["scena_corrente"] == 3


def test_partita_nuova_su_un_indagine_che_inizia_con_una_solo_gif(pc, online):
    online.sql("INSERT INTO scene_indagine (indagine_id, numero_scena, solo_gif) VALUES (1, 1, TRUE)")
    pc.copia()
    nuova = db.crea_cronologia(1, "Dal PC")["id"]  # scena 0: vale la prima, che è solo GIF
    db.sblocca_nodo(3, True, nuova)
    pc.invia()
    assert _riga(online, "sipario_aperto, scena_corrente", nuova) == (True, 2)


def test_scena_e_sipario_veri_sopravvivono_alla_nuova_copia(pc, online):
    db.sblocca_nodo(2, True, 1)
    db.avanza_scena_cronologia(1, 3)
    pc.invia(finale=True)
    pc.copia()
    c = db.get_cronologia_attiva(1)
    assert (c["scena_corrente"], bool(c["sipario_aperto"])) == (3, False)
    assert pc.invia(finale=True) is False
    # Se nel frattempo si è giocato online, vale quello online
    online.sql("UPDATE cronologie_indagine SET scena_corrente = 5 WHERE id = 1")
    pc.copia()
    assert db.get_cronologia_attiva(1)["scena_corrente"] == 5


def test_scena_del_pc_non_torna_se_online_si_e_andati_avanti(pc, online):
    """PC chiuso di colpo su una solo GIF, poi si cambia scena sul sito."""
    db.sblocca_nodo(2, True, 1)
    db.avanza_scena_cronologia(1, 3)
    pc.invia()
    db.modifica_alba(1, lambda attiva, tacche: (True, 4))  # rimasta da mandare
    online.sql("UPDATE cronologie_indagine SET scena_corrente = 2 WHERE id = 1")
    pc.invia(finale=True)
    pc.copia()
    assert db.get_cronologia_attiva(1)["scena_corrente"] == 2


def test_sipario_chiuso_online_resta_chiuso_sul_pc(pc, online):
    db.set_sipario_aperto(1, True)
    pc.invia(finale=True)
    online.sql("UPDATE cronologie_indagine SET sipario_aperto = FALSE WHERE id = 1")
    pc.copia()
    assert not db.get_cronologia_attiva(1)["sipario_aperto"]


def test_scena_vera_anche_con_un_nodo_eliminato_online(pc, online):
    online.sql("DELETE FROM nodi_indagine WHERE id = 2")
    db.sblocca_nodo(2, True, 1)
    db.avanza_scena_cronologia(1, 3)
    pc.invia(finale=True)
    pc.copia()
    assert db.get_cronologia_attiva(1)["scena_corrente"] == 3


def test_orologio_e_liste_solo_a_fine_sessione(pc, online):
    db.modifica_alba(1, lambda attiva, tacche: (True, 4))
    db.modifica_orologio_offset(1, 1, lambda o: 2)
    pc.invia()
    assert _riga(online, "alba_tacche") == (0,)
    pc.invia(finale=True)
    assert _riga(online, "alba_attiva, alba_tacche") == (True, 4)
    assert json.loads(_riga(online, "orologio_offset")[0]) == {"1": 2}


def test_spunti_senza_colonna_online_non_bloccano(pc, online):
    db.modifica_spunti(1, lambda stato, _: {"aperta": None, "schede": {}})
    spunti = db.get_cronologia_attiva(1)["spunti"]
    assert spunti
    db.sblocca_nodo(2, True, 1)
    pc.invia(finale=True)
    assert _scoperti(online) == [1, 2]
    pc.copia()  # restano sul PC, finché il sito non è aggiornato
    assert db.get_cronologia_attiva(1)["spunti"] == spunti
    online.sql("ALTER TABLE cronologie_indagine ADD COLUMN spunti TEXT")
    pc._colonne = None
    pc.invia(finale=True)
    assert _riga(online, "spunti") == (spunti,)


def test_partita_nuova_con_id_gia_preso_online(pc, online):
    online.sql("INSERT INTO cronologie_indagine (indagine_id, nome) VALUES (1, 'Altra, nata online')")
    nuova = db.crea_cronologia(1, "Dal PC")
    assert nuova["id"] == 2  # lo stesso id della partita nata online
    db.sblocca_nodo(3, True, 2)
    pc.invia()
    assert online.sql("SELECT id, nome, attiva FROM cronologie_indagine ORDER BY id") == [
        (1, "Partita", False), (2, "Altra, nata online", False), (3, "Dal PC", True)]
    assert (_scoperti(online, 2), _scoperti(online, 3)) == ([], [3])
    assert _riga(online, "sipario_aperto", 3) == (True,)


@pytest.fixture
def conferma_persa(pc, monkeypatch):
    """invia() la cui risposta si perde: online è tutto salvato, il PC non lo sa
    (la rete cade durante la conferma, o il programma viene ucciso)."""
    vera = sincronia.Sincronia._annota

    def perdi():
        chiamate = []

        def _annota(conn, partite, accese, tolte=()):
            chiamate.append(1)
            if len(chiamate) == 2:
                raise KeyboardInterrupt
            vera(conn, partite, accese, tolte)

        monkeypatch.setattr(sincronia.Sincronia, "_annota", staticmethod(_annota))
        with pytest.raises(KeyboardInterrupt):
            pc.invia(finale=True)
        monkeypatch.setattr(sincronia.Sincronia, "_annota", staticmethod(vera))
    return perdi


def test_conferma_persa_non_crea_doppioni(pc, online, conferma_persa):
    nuova = db.crea_cronologia(1, "Dal PC")["id"]
    db.sblocca_nodo(3, True, nuova)
    conferma_persa()
    db.rinomina_cronologia(nuova, "Altro nome")  # si ritrova anche così
    # ...e la lavagna che lei ha riordinato nel frattempo arriva sul PC
    online.sql("UPDATE cronologie_indagine SET lavagna = %s, lavagna_versione = 3 WHERE id = 2",
               json.dumps({"posizioni": {"3": [0.4, 0.4]}, "rimossi": [], "fili": []}))
    pc.invia()
    assert online.sql("SELECT nome, attiva FROM cronologie_indagine ORDER BY id") == [
        ("Partita", False), ("Altro nome", True)]
    assert pc.riprendi_lavagne() == 1
    assert db.get_lavagna(db.get_cronologia_attiva(1))["posizioni"] == {"3": [0.4, 0.4]}


def test_conferma_persa_e_partita_eliminata(pc, online, conferma_persa):
    nuova = db.crea_cronologia(1, "Dal PC")["id"]
    conferma_persa()
    db.elimina_cronologia(nuova)
    pc.invia()
    assert online.sql("SELECT nome, attiva FROM cronologie_indagine ORDER BY id") == [
        ("Partita", False), ("Dal PC", False)]


def test_conferma_persa_non_sembra_una_modifica_altrui(pc, online, conferma_persa):
    db.set_sipario_aperto(1, True)
    db.avanza_scena_cronologia(1, 2)
    db.modifica_alba(1, lambda attiva, tacche: (True, 3))
    conferma_persa()
    db.avanza_scena_cronologia(1, 4)
    db.modifica_alba(1, lambda attiva, tacche: (True, 7))
    pc.invia(finale=True)
    assert _riga(online, "scena_corrente, alba_tacche") == (4, 7) and pc.avvisi == []


def test_conferma_persa_non_copre_una_modifica_altrui(pc, online, conferma_persa):
    """Il conflitto va riconosciuto anche al secondo tentativo."""
    db.set_sipario_aperto(1, True)
    pc.invia()
    online.sql("UPDATE cronologie_indagine SET scena_corrente = 7, alba_tacche = 9 WHERE id = 1")
    db.avanza_scena_cronologia(1, 2)
    db.modifica_alba(1, lambda attiva, tacche: (True, 4))
    conferma_persa()
    pc.invia(finale=True)
    assert _riga(online, "scena_corrente, alba_tacche") == (7, 9)
    pc.copia()
    assert db.get_cronologia_attiva(1)["scena_corrente"] == 7


def test_due_conferme_perse_di_fila(pc, online, conferma_persa):
    db.set_sipario_aperto(1, True)
    for scena in (2, 4):
        db.avanza_scena_cronologia(1, scena)
        conferma_persa()
    db.avanza_scena_cronologia(1, 5)
    pc.invia()
    assert _riga(online, "scena_corrente") == (5,) and pc.avvisi == []


def test_liste_e_punti_esaminati_tornano_uguali(pc, online):
    """Il testo salvato online deve rileggersi identico, o sembrerebbe cambiato da altri."""
    db.toggle_punto_extra_esaminato(1, "1|porta")
    db.set_lista_mostrata(1, 1, True)
    pc.invia(finale=True)
    pc.copia()
    db.toggle_punto_extra_esaminato(1, "1|finestra")
    pc.invia(finale=True)
    assert "finestra" in _riga(online, "punti_extra_esaminati")[0] and pc.avvisi == []


def test_conferma_persa_e_ritorno_indietro(pc, online, conferma_persa):
    """Il PC torna com'era prima dell'invio: online deve tornarci anche lui."""
    altra = online.sql("INSERT INTO cronologie_indagine (indagine_id, nome) VALUES (1, 'B') RETURNING id")[0][0]
    pc.copia()
    db.set_sipario_aperto(1, True)
    pc.invia()
    db.avanza_scena_cronologia(1, 2)
    db.attiva_cronologia(altra, 1)
    conferma_persa()
    assert _riga(online, "attiva", altra) == (True,)
    db.avanza_scena_cronologia(1, 1)
    db.attiva_cronologia(1, 1)
    pc.invia()
    assert _riga(online, "attiva, scena_corrente") == (True, 1)
    assert _riga(online, "attiva", altra) == (False,)


# --- PC e sito online usati a turno ---

def _seconda_indagine(online):
    online.sql("INSERT INTO indagini (titolo, visibile_giocatrice) VALUES ('Seconda', TRUE)")
    online.sql("INSERT INTO nodi_indagine (indagine_id, numero_nodo, titolo) VALUES (2, 11, 'Altro')")
    online.sql("INSERT INTO cronologie_indagine (indagine_id, nome, attiva) VALUES (2, 'Seconda partita', TRUE)")


def test_indagine_eliminata_online_non_blocca_le_altre(pc, online):
    _seconda_indagine(online)
    pc.copia()
    nuova = db.crea_cronologia(1, "Mai arrivata")["id"]
    db.sblocca_nodo(2, True, nuova)
    db.sblocca_nodo(5, True, 2)
    online.sql("DELETE FROM indagini WHERE id = 1")
    pc.invia(finale=True)
    assert _scoperti(online, 2) == [5] and pc.non_inviate
    assert pc.stato()["online"] is True and pc.stato()["in_attesa"] == 0
    assert pc.invia(finale=True) is False


def test_partita_rifiutata_dal_database_non_blocca_le_altre(pc, online, monkeypatch):
    _seconda_indagine(online)
    pc.copia()
    vera = pc._crea_online

    def rifiuta(cur, c):
        cur.execute("INSERT INTO cronologie_indagine (indagine_id, nome) VALUES (1, NULL)")
        return vera(cur, c)

    monkeypatch.setattr(pc, "_crea_online", rifiuta)
    db.crea_cronologia(1, "Rifiutata")
    db.sblocca_nodo(5, True, 2)
    pc.invia()
    assert _scoperti(online, 2) == [5]
    assert pc.stato()["online"] is True and pc.non_inviate and "Rifiutata" in pc.avvisi[0]


def test_partita_eliminata_online_non_risorge(pc, online):
    pc.invia()
    db.modifica_alba(1, lambda attiva, tacche: (True, 4))
    online.sql("DELETE FROM cronologie_indagine WHERE id = 1")
    online.sql("INSERT INTO cronologie_indagine (indagine_id, nome, attiva) VALUES (1, 'Vera', TRUE)")
    pc.invia(finale=True)
    assert online.sql("SELECT nome, attiva FROM cronologie_indagine") == [("Vera", True)]
    assert pc.avvisi


def test_partita_scelta_dopo_online_non_viene_spenta(pc, online):
    b = db.crea_cronologia(1, "B")["id"]  # rimasta sul PC: mancava la rete
    online.sql("UPDATE cronologie_indagine SET attiva = FALSE")
    online.sql("INSERT INTO cronologie_indagine (indagine_id, nome, attiva) VALUES (1, 'Dopo', TRUE)")
    db.sblocca_nodo(2, True, b)
    pc.invia(finale=True)
    assert online.sql("SELECT nome FROM cronologie_indagine WHERE attiva = TRUE") == [("Dopo",)]
    assert pc.avvisi
    pc.riprendi_lavagne()
    assert any("attiva un'altra partita" in a for a in pc.stato()["avvisi"])
    pc.copia()
    assert db.get_cronologia_attiva(1)["nome"] == "Dopo"


def test_copia_vecchia_e_partita_diversa_online_avvisa(pc, online):
    online.sql("UPDATE cronologie_indagine SET attiva = FALSE")
    online.sql("INSERT INTO cronologie_indagine (indagine_id, nome, attiva) VALUES (1, 'Nuova', TRUE)")
    db.sblocca_nodo(2, True, 1)
    pc.invia()
    pc.riprendi_lavagne()
    assert any("attiva un'altra partita" in a for a in pc.stato()["avvisi"])


def test_indagine_nascosta_avvisa_il_master(pc, online):
    online.sql("UPDATE indagini SET visibile_giocatrice = FALSE")
    pc.riprendi_lavagne()
    assert pc.stato()["avvisi"] == []  # finché non la si gioca, niente avvisi
    db.sblocca_nodo(2, True, 1)
    pc.invia()
    pc.riprendi_lavagne()
    assert "visibile" in pc.stato()["avvisi"][-1]
    online.sql("UPDATE indagini SET visibile_giocatrice = TRUE")
    pc.riprendi_lavagne()
    assert pc.stato()["avvisi"] == []


def test_indizi_sbloccati_solo_online(pc, online):
    """Copia vecchia: spostare una carta dal PC non deve buttare via le carte e
    i fili di un indizio che il PC non conosce ancora. Poi arriva anche lui."""
    online.sql("INSERT INTO stato_nodi_cronologia (cronologia_id, nodo_id, scoperto) VALUES (1, 2, TRUE)")
    online.sql("UPDATE cronologie_indagine SET lavagna = %s, lavagna_versione = 4 WHERE id = 1",
               json.dumps({"posizioni": {"1": [0.2, 0.3], "2": [0.5, 0.5]}, "rimossi": [], "fili": [[1, 2]]}))
    _, stato = pc.modifica_lavagna(1, _sposta(1, 0.9, 0.9, {1}))
    assert stato["posizioni"] == {"1": [0.9, 0.9], "2": [0.5, 0.5]} and stato["fili"]
    pc.riprendi_lavagne()
    assert db.get_stato_nodi_cronologia(1)[2]["scoperto"]


def test_terminale_chiuso_non_ferma_l_invio(pc, online, monkeypatch):
    db.modifica_alba(1, lambda attiva, tacche: (True, 4))
    db.sblocca_nodo(2, True, 1)
    online.sql("UPDATE cronologie_indagine SET alba_tacche = 9 WHERE id = 1")

    def rotto(*_, **__):
        raise OSError("terminale chiuso")

    monkeypatch.setattr("builtins.print", rotto)
    pc.chiudi()
    assert _scoperti(online) == [1, 2] and _riga(online, "alba_tacche") == (9,)


def test_partita_eliminata_sul_pc_online_resta(pc, online):
    db.elimina_cronologia(1)
    pc.invia()
    assert _riga(online, "nome, attiva") == ("Partita", False)
    assert _scoperti(online) == [1]


def test_modifica_fatta_anche_online_non_viene_coperta(pc, online):
    online.sql("UPDATE cronologie_indagine SET scena_corrente = 7 WHERE id = 1")
    db.set_sipario_aperto(1, True)
    db.avanza_scena_cronologia(1, 2)
    pc.invia()
    assert _riga(online, "scena_corrente") == (7,)
    assert pc.avvisi


def test_nodo_eliminato_online_non_blocca_gli_altri(pc, online):
    online.sql("DELETE FROM nodi_indagine WHERE id = 2")
    db.sblocca_nodo(2, True, 1)
    db.sblocca_nodo(3, True, 1)
    pc.invia()
    assert _scoperti(online) == [1, 3]


def _sposta(nodo, x, y, scoperti):
    return lambda stato, altri=(): _applica_op_lavagna(
        stato, {"op": "sposta", "posizioni": {str(nodo): [x, y]}}, scoperti | set(altri))


def test_la_lavagna_di_lei_torna_sul_pc(pc, online):
    online.sql("UPDATE cronologie_indagine SET lavagna = %s, lavagna_versione = lavagna_versione + 1 WHERE id = 1",
               json.dumps({"posizioni": {"1": [0.2, 0.3]}, "rimossi": [], "fili": []}))
    assert pc.riprendi_lavagne() == 1
    c = db.get_cronologia_attiva(1)
    assert db.get_lavagna(c)["posizioni"] == {"1": [0.2, 0.3]} and c["lavagna_versione"] == 1
    assert pc.riprendi_lavagne() == 0


def test_master_e_giocatrice_insieme_sulla_lavagna(pc, online):
    """La modifica del master si somma a quella di lei, non la copre, e può
    riguardare un indizio sbloccato un attimo prima."""
    online.sql("UPDATE cronologie_indagine SET lavagna = %s, lavagna_versione = 9 WHERE id = 1",
               json.dumps({"posizioni": {"1": [0.2, 0.3]}, "rimossi": [], "fili": []}))
    db.sblocca_nodo(2, True, 1)
    versione, stato = pc.modifica_lavagna(1, _sposta(2, 0.7, 0.8, {1, 2}))
    assert stato["posizioni"] == {"1": [0.2, 0.3], "2": [0.7, 0.8]}
    assert json.loads(_riga(online, "lavagna")[0])["posizioni"] == stato["posizioni"]
    assert _riga(online, "lavagna_versione") == (10,) and _scoperti(online) == [1, 2]
    assert db.get_cronologia_attiva(1)["lavagna_versione"] == versione
    assert pc.riprendi_lavagne() == 0


def test_rete_caduta_non_perde_niente(pc, online):
    vera = pc.connetti

    def giu():
        raise OSError("rete assente")

    pc._chiudi_online()
    pc.connetti = giu
    db.sblocca_nodo(2, True, 1)
    with pytest.raises(sincronia.NonRaggiungibile):
        pc.invia()
    db.sblocca_nodo(3, True, 1)
    assert pc.stato()["online"] is False and pc.stato()["in_attesa"] == 2
    with pytest.raises(sincronia.NonRaggiungibile):
        pc.modifica_lavagna(1, _sposta(1, 0.5, 0.5, {1}))
    pc.connetti = vera
    pc.invia()
    assert _scoperti(online) == [1, 2, 3] and pc.stato() == {"online": True, "in_attesa": 0, "avvisi": []}


def test_copia_interrotta_lascia_quella_di_prima(pc, online):
    db.sblocca_nodo(2, True, 1)

    def si_rompe(conn, tabella):
        if tabella == "nodi_indagine":
            raise OSError("rete caduta a metà copia")
        return online.leggi_tabella(conn, tabella)

    conn = online.connetti()
    with pytest.raises(OSError):
        sincronia.copia_campagna(conn, pc.percorso, _schema("schema.sql"), si_rompe)
    conn.close()
    assert db.get_stato_nodi_cronologia(1)[2]["scoperto"]
    assert not os.path.exists(pc.percorso + ".nuovo")


def test_in_sottofondo_mentre_si_gioca(pc, online):
    """Sblocchi del master e modifiche di lei nello stesso momento."""
    pc.avvia()
    lei = threading.Thread(target=lambda: [online.sql(
        "UPDATE cronologie_indagine SET lavagna = %s, lavagna_versione = lavagna_versione + 1 WHERE id = 1",
        json.dumps({"posizioni": {"1": [i / 10, 0.5]}, "rimossi": [], "fili": []})) for i in range(1, 6)])
    lei.start()
    for nodo in (2, 3, 4):
        db.sblocca_nodo(nodo, True, 1)
    lei.join()
    fatto = threading.Event()
    for _ in range(50):
        c = db.get_cronologia_attiva(1)
        if _scoperti(online) == [1, 2, 3, 4] and db.get_lavagna(c).get("posizioni") == {"1": [0.5, 0.5]}:
            break
        fatto.wait(0.1)
    else:
        pytest.fail("non si sono allineati")
    pc.chiudi()
    assert pc.avvisi == []


@pytest.mark.parametrize("url", [
    "postgresql://utente:SEG%RETO@127.0.0.1/x",
    "postgresql://utente:pa@SEGRETO@127.0.0.1/x",
    "xpostgresql://utente:SEGRETO@127.0.0.1/x",
])
def test_la_password_non_finisce_nei_messaggi(url):
    with pytest.raises(sincronia.psycopg2.OperationalError) as e:
        sincronia.connetti_postgres(url)
    assert "RETO" not in str(e.value) and "DATABASE_URL" in str(e.value)
