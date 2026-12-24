import itertools

import pytest

import indagini_motore as motore


class Grafo:
    """Costruttore minimo di grafi per i test."""

    def __init__(self):
        self.dati = {"nodi": {}, "combinazioni": {}, "collegamenti": []}
        self._id = itertools.count(1)

    def nodo(self, tipo, titolo="x", spazi=2):
        nid = next(self._id)
        self.dati["nodi"][nid] = {"id": nid, "tipo": tipo, "titolo": titolo, "spazi": spazi, "tentativi": 0, "fallimento_id": None,
                                  "scadenza": 0, "scadenza_id": None}
        return nid

    def combinazione(self, quesito, *prove):
        cid = next(self._id)
        self.dati["combinazioni"][cid] = {
            "id": cid, "quesito_id": quesito, "testo": "", "prove": list(prove)}
        return cid

    def filo(self, a, tipo, da=None, comb=None):
        lid = next(self._id)
        self.dati["collegamenti"].append(
            {"id": lid, "da_nodo": da, "da_combinazione": comb, "a_nodo": a, "tipo": tipo})
        return lid

    def oggetto(self, *nodi, scadenza=0, conseguenza=None, vista=0, compare="sempre", dopo="resta"):
        """vista: quante azioni erano passate quando la scena è andata in onda; None = mai vista."""
        oid = next(self._id)
        self.dati.setdefault("oggetti", []).append(
            {"id": oid, "nodi": list(nodi), "scadenza": scadenza, "scadenza_id": conseguenza,
             "vista": vista, "compare": compare, "dopo": dopo})
        return oid

    def stato(self, *mosse):
        return motore.calcola_stato(self.dati, list(mosse))


def m(tipo, nodo=None, comb=None):
    return {"id": 0, "tipo": tipo, "nodo_id": nodo, "combinazione_id": comb}


@pytest.fixture
def g():
    return Grafo()


# --- disponibilità iniziale ---

def test_nodo_senza_ingressi_e_aperto(g):
    p = g.nodo("prova")
    q = g.nodo("quesito")
    assert g.stato().stati == {p: "aperto", q: "aperto"}


def test_nodo_con_ingresso_apre_e_nascosto(g):
    p, q = g.nodo("prova"), g.nodo("quesito")
    g.filo(q, "apre", da=p)
    assert g.stato().stati[q] == "nascosto"


def test_solo_ingresso_blocca_non_nasconde(g):
    a, q = g.nodo("azione"), g.nodo("quesito")
    g.filo(q, "blocca", da=a)
    assert g.stato().stati[q] == "aperto"


def test_esito_senza_ingressi_non_si_raggiunge(g):
    e = g.nodo("esito")
    assert g.stato().stati[e] == "nascosto"


# --- aperture ---

def test_completare_apre_la_destinazione(g):
    p, q = g.nodo("prova"), g.nodo("quesito")
    filo = g.filo(q, "apre", da=p)
    s = g.stato(m("completa", p))
    assert s.stati == {p: "completato", q: "aperto"}
    assert s.fili == {filo}


def test_di_due_ingressi_ne_basta_uno(g):
    p1, p2, q = g.nodo("prova"), g.nodo("prova"), g.nodo("quesito")
    g.filo(q, "apre", da=p1)
    g.filo(q, "apre", da=p2)
    assert g.stato(m("completa", p2)).stati[q] == "aperto"


# --- blocchi ---

@pytest.mark.parametrize("ordine", [(0, 1), (1, 0)])
def test_il_blocco_vince_in_qualunque_ordine(g, ordine):
    a, b, q = g.nodo("azione"), g.nodo("azione"), g.nodo("quesito")
    g.filo(q, "apre", da=a)
    g.filo(q, "blocca", da=b)
    mosse = [m("completa", a), m("completa", b)]
    assert g.stato(*[mosse[i] for i in ordine]).stati[q] == "bloccato"


def test_apre_e_blocca_dalla_stessa_origine(g):
    a, q = g.nodo("azione"), g.nodo("quesito")
    g.filo(q, "apre", da=a)
    g.filo(q, "blocca", da=a)
    s = g.stato(m("completa", a))
    assert s.stati[q] == "bloccato"
    assert q not in s.visti


def test_un_nodo_completato_non_si_blocca(g):
    p, a = g.nodo("prova"), g.nodo("azione")
    g.filo(p, "blocca", da=a)
    assert g.stato(m("completa", p), m("completa", a)).stati[p] == "completato"


def test_visti_distingue_quesito_chiuso_da_segreto(g):
    a, aperto, segreto, apri = (g.nodo("azione"), g.nodo("quesito"),
                                g.nodo("quesito"), g.nodo("prova"))
    g.filo(segreto, "apre", da=apri)
    g.filo(aperto, "blocca", da=a)
    g.filo(segreto, "blocca", da=a)
    s = g.stato(m("completa", a))
    assert s.stati[aperto] == s.stati[segreto] == "bloccato"
    assert s.visti == {aperto}


# --- bivi ---

def test_ogni_combinazione_ha_la_sua_strada(g):
    a, b, c = g.nodo("prova"), g.nodo("prova"), g.nodo("prova")
    q, sx, dx = g.nodo("quesito"), g.nodo("quesito"), g.nodo("quesito")
    c1, c2 = g.combinazione(q, a, b), g.combinazione(q, a, c)
    f1, f2 = g.filo(sx, "apre", comb=c1), g.filo(dx, "apre", comb=c2)
    s = g.stato(m("risolvi", q, c2))
    assert (s.stati[q], s.stati[sx], s.stati[dx]) == ("completato", "nascosto", "aperto")
    assert s.risolti == {q: c2}
    assert s.fili == {f2} and f1 not in s.fili


def test_solo_la_prima_risoluzione_conta(g):
    a, b = g.nodo("prova"), g.nodo("prova")
    q = g.nodo("quesito", spazi=1)
    c1, c2 = g.combinazione(q, a), g.combinazione(q, b)
    assert g.stato(m("risolvi", q, c1), m("risolvi", q, c2)).risolti == {q: c1}


# --- esiti ---

def test_esiti_in_catena(g):
    p, e1, e2, q = g.nodo("prova"), g.nodo("esito"), g.nodo("esito"), g.nodo("quesito")
    g.filo(e1, "apre", da=p)
    g.filo(e2, "apre", da=e1)
    g.filo(q, "apre", da=e2)
    s = g.stato(m("completa", p))
    assert (s.stati[e1], s.stati[e2], s.stati[q]) == ("completato", "completato", "aperto")


def test_ciclo_di_esiti_termina(g):
    p, e1, e2 = g.nodo("prova"), g.nodo("esito"), g.nodo("esito")
    g.filo(e1, "apre", da=p)
    g.filo(e2, "apre", da=e1)
    g.filo(e1, "apre", da=e2)
    s = g.stato(m("completa", p))
    assert s.stati[e1] == s.stati[e2] == "completato"


def test_esito_bloccato_non_si_completa(g):
    p, a, e = g.nodo("prova"), g.nodo("azione"), g.nodo("esito")
    g.filo(e, "apre", da=p)
    g.filo(e, "blocca", da=a)
    assert g.stato(m("completa", a), m("completa", p)).stati[e] == "bloccato"


# --- forzature ---

def test_forza_apri_e_forza_blocca_vince_l_ultima(g):
    p, q = g.nodo("prova"), g.nodo("quesito")
    g.filo(q, "apre", da=p)
    assert g.stato(m("forza_apri", q)).stati[q] == "aperto"
    assert g.stato(m("forza_apri", q), m("forza_blocca", q)).stati[q] == "bloccato"
    assert g.stato(m("forza_blocca", q), m("forza_apri", q)).stati[q] == "aperto"


def test_la_forzatura_vince_sugli_effetti_successivi(g):
    a, q = g.nodo("azione"), g.nodo("quesito")
    g.filo(q, "blocca", da=a)
    assert g.stato(m("forza_apri", q), m("completa", a)).stati[q] == "aperto"
    b, r = g.nodo("azione"), g.nodo("quesito")
    g.filo(r, "apre", da=b)
    assert g.stato(m("forza_blocca", r), m("completa", b)).stati[r] == "bloccato"


def test_forza_sblocca_torna_allo_stato_naturale(g):
    a, p, q, r = g.nodo("azione"), g.nodo("prova"), g.nodo("quesito"), g.nodo("quesito")
    g.filo(q, "blocca", da=a)
    g.filo(r, "blocca", da=a)
    g.filo(r, "apre", da=p)
    s = g.stato(m("completa", a), m("forza_sblocca", q), m("forza_sblocca", r))
    assert (s.stati[q], s.stati[r]) == ("aperto", "nascosto")


def test_forza_apri_completa_un_esito(g):
    e = g.nodo("esito")
    assert g.stato(m("forza_apri", e)).stati[e] == "completato"


def test_mossa_registrata_vale_anche_su_nodo_bloccato(g):
    a, p = g.nodo("azione"), g.nodo("prova")
    g.filo(p, "blocca", da=a)
    assert g.stato(m("completa", a), m("completa", p)).stati[p] == "completato"


# --- annullo e modifiche a partita in corso ---

def test_togliere_l_ultima_mossa_ripristina_lo_stato(g):
    p, a, q, e = g.nodo("prova"), g.nodo("azione"), g.nodo("quesito"), g.nodo("esito")
    g.filo(q, "apre", da=p)
    g.filo(q, "blocca", da=a)
    g.filo(e, "apre", da=a)
    prima = g.stato(m("completa", p))
    g.stato(m("completa", p), m("completa", a))
    assert g.stato(m("completa", p)) == prima


def test_mosse_su_elementi_inesistenti_ignorate(g):
    p = g.nodo("prova")
    s = g.stato(m("completa", 999), m("risolvi", 998, 997), m("forza_apri", 996))
    assert s.stati == {p: "aperto"}


# --- combinazioni ---

def test_trova_combinazione(g):
    a, b, c = g.nodo("prova"), g.nodo("prova"), g.nodo("prova")
    q = g.nodo("quesito", spazi=2)
    c1 = g.combinazione(q, a, b)
    g.combinazione(q, c)  # incompleta
    trova = lambda *p: motore.trova_combinazione(g.dati, q, list(p))
    assert trova(a, b) == trova(b, a) == c1
    assert trova(a, c) is None
    assert trova(a) is None
    assert trova(c) is None
    assert trova(a, a) is None
    assert trova(a, None) is None


def test_combinazione_di_un_altro_quesito_non_vale(g):
    a, b, q, r = g.nodo("prova"), g.nodo("prova"), g.nodo("quesito"), g.nodo("quesito")
    g.combinazione(r, a, b)
    assert motore.trova_combinazione(g.dati, q, [a, b]) is None


# --- piazzamenti ---

def test_pulisci_piazzamenti(g):
    a, b, c = g.nodo("prova"), g.nodo("prova"), g.nodo("prova")
    q, chiuso, vuoto = g.nodo("quesito", spazi=2), g.nodo("quesito"), g.nodo("quesito", spazi=1)
    g.filo(chiuso, "apre", da=c)
    s = g.stato(m("completa", a), m("completa", b))
    pulisci = lambda p: motore.pulisci_piazzamenti(g.dati, s, p)
    assert pulisci({}) == {q: [None, None], vuoto: [None]}
    assert pulisci({q: [a, b, c]})[q] == [a, b]          # spazi ridotti
    assert pulisci({q: [None, b]})[q] == [None, b]       # posizione conservata
    assert pulisci({q: [c, a]})[q] == [None, a]          # c non raccolta
    assert pulisci({q: [a, a]})[q] == [a, None]          # doppione
    assert chiuso not in pulisci({chiuso: [a]})
    assert 999 not in pulisci({999: [a]})


# --- vicoli ciechi ---

def test_vicolo_cieco(g):
    a, b, c, az = g.nodo("prova"), g.nodo("prova"), g.nodo("prova"), g.nodo("azione")
    q = g.nodo("quesito", spazi=2)
    g.combinazione(q, a, b)
    g.filo(b, "blocca", da=az)
    vicoli = lambda *mosse: motore.vicoli_ciechi(g.dati, g.stato(*mosse))
    assert vicoli() == []
    assert vicoli(m("completa", az)) == [q]
    assert vicoli(m("completa", b), m("completa", az)) == []   # già raccolta
    g.combinazione(q, a, c)
    assert vicoli(m("completa", az)) == []                     # resta un'altra via


def test_quesito_senza_combinazioni_non_e_un_vicolo(g):
    g.nodo("quesito")
    assert motore.vicoli_ciechi(g.dati, g.stato()) == []


# --- avvisi ---

def codici(g):
    return {(a["nodo_id"], a["codice"]) for a in motore.avvisi(g.dati)}


def test_indagine_corretta_senza_avvisi(g):
    a, b, q, e = g.nodo("prova"), g.nodo("prova"), g.nodo("quesito"), g.nodo("esito")
    g.filo(e, "apre", comb=g.combinazione(q, a, b))
    assert codici(g) == set()


def test_avviso_irraggiungibile(g):
    e = g.nodo("esito")
    q1, q2 = g.nodo("prova"), g.nodo("prova")
    g.filo(q1, "apre", da=q2)
    g.filo(q2, "apre", da=q1)
    assert codici(g) == {(n, "irraggiungibile") for n in (e, q1, q2)}


def test_avviso_irraggiungibile_per_prova_impossibile(g):
    a, b, q, e = g.nodo("prova"), g.nodo("prova"), g.nodo("quesito"), g.nodo("esito")
    g.filo(b, "apre", da=e)                       # b serve per e, e serve per b
    g.filo(e, "apre", comb=g.combinazione(q, a, b))
    assert codici(g) == {(b, "irraggiungibile"), (e, "irraggiungibile")}


def test_avvisi_sulle_combinazioni(g):
    a, b, q1, q2, q3 = (g.nodo("prova"), g.nodo("prova"), g.nodo("quesito"),
                        g.nodo("quesito"), g.nodo("quesito", spazi=1))
    g.combinazione(q2, a)
    g.combinazione(q3, b)
    g.combinazione(q3, b)
    assert codici(g) == {(q1, "senza_combinazioni"), (q2, "combinazione_incompleta"),
                         (q3, "combinazione_doppia")}


# --- tentativi ---

@pytest.fixture
def limitato(g):
    """Due tentativi; finiti quelli avviene az, che apre alt."""
    g.a = g.nodo("prova")
    g.q, g.az, g.alt = g.nodo("quesito", spazi=1), g.nodo("azione"), g.nodo("quesito")
    g.c = g.combinazione(g.q, g.a)
    g.filo(g.alt, "apre", da=g.az)
    g.dati["nodi"][g.q].update(tentativi=2, fallimento_id=g.az)
    return g


def test_tentativi_rimasti(limitato):
    g, no = limitato, m("fallito", limitato.q)
    assert g.stato().rimasti == {g.q: 2}
    s = g.stato(no)
    assert s.rimasti == {g.q: 1} and s.stati[g.q] == "aperto"


def test_finiti_i_tentativi_la_strada_si_chiude_e_succede_qualcosa(limitato):
    g, no = limitato, m("fallito", limitato.q)
    assert g.stato(no).stati[g.az] == "nascosto"        # fino ad allora non è un'azione possibile
    s = g.stato(no, no)
    assert (s.stati[g.q], s.stati[g.az], s.stati[g.alt]) == ("bloccato", "completato", "aperto")
    assert s.esauriti == {g.q} and g.q in s.visti and s.rimasti == {}


def test_tentativi_esauriti_senza_conseguenza_scelta(limitato):
    limitato.dati["nodi"][limitato.q]["fallimento_id"] = None
    no = m("fallito", limitato.q)
    assert limitato.stato(no, no).stati[limitato.q] == "bloccato"


def test_risolvere_ferma_il_conto(limitato):
    g, no = limitato, m("fallito", limitato.q)
    s = g.stato(no, m("risolvi", g.q, g.c), no)
    assert s.stati[g.q] == "completato" and s.esauriti == set() and s.rimasti == {}


@pytest.mark.parametrize("forzatura", ["forza_apri", "forza_sblocca"])
def test_riaprire_restituisce_i_tentativi(limitato, forzatura):
    g, no = limitato, m("fallito", limitato.q)
    riaperto = [no, no, m(forzatura, g.q)]
    s = g.stato(*riaperto)
    assert s.stati[g.q] == "aperto" and s.rimasti == {g.q: 2} and s.esauriti == set()
    assert g.stato(*riaperto, no, no).stati[g.q] == "bloccato"


def test_azione_di_fallimento_raggiungibile(limitato):
    assert codici(limitato) == {(limitato.alt, "senza_combinazioni")}      # nessun "irraggiungibile"


# --- scadenze ---

def esame(nodo=None):
    return m("esame", nodo)


def test_un_esame_puo_dare_una_prova_e_conta_come_azione(g):
    p, q = g.nodo("prova"), g.nodo("quesito")
    g.filo(q, "apre", da=p)
    s = g.stato(esame(p), esame())
    assert (s.stati[p], s.stati[q], s.azioni) == ("completato", "aperto", 2)
    assert g.stato(m("completa", p)).azioni == 0             # segnata dal grafo: non è un'azione


def test_oggetto_che_sparisce(g):
    lettera, brucia, q = g.nodo("prova"), g.nodo("azione"), g.nodo("quesito")
    g.filo(q, "apre", da=brucia)
    o = g.oggetto(lettera, scadenza=2, conseguenza=brucia)
    assert g.stato().restano == {("oggetto", o): 2}
    assert g.stato().stati[brucia] == "nascosto"
    s = g.stato(esame())
    assert s.restano == {("oggetto", o): 1} and s.scaduti == set()
    s = g.stato(esame(), esame())
    assert s.scaduti == {o} and s.restano == {}
    assert (s.stati[lettera], s.stati[brucia], s.stati[q]) == ("bloccato", "completato", "aperto")


def test_l_ultima_azione_ha_effetto_prima_che_il_tempo_passi(g):
    lettera, brucia = g.nodo("prova"), g.nodo("azione")
    g.oggetto(lettera, scadenza=2, conseguenza=brucia, dopo="sparisce")
    s = g.stato(esame(), esame(lettera), esame(), esame())
    assert s.stati[lettera] == "completato"
    assert s.stati[brucia] == "nascosto"                     # l'hanno presa: non brucia più nulla


def test_un_testimone_se_ne_va_anche_se_ha_gia_parlato(g):
    p = g.nodo("prova")
    o = g.oggetto(p, scadenza=2)
    s = g.stato(esame(p), esame())
    assert s.scaduti == {o} and s.stati[p] == "completato"


def test_il_conto_parte_quando_si_vede(g):
    o, mai = g.oggetto(scadenza=2, vista=3), g.oggetto(scadenza=1, vista=None)
    assert g.stato(esame(), esame()).restano == {}
    assert g.stato(*[esame()] * 4).restano == {("oggetto", o): 1}
    assert g.stato(*[esame()] * 9).scaduti == {o} and mai not in g.stato(*[esame()] * 9).scaduti


def test_il_conto_parte_quando_l_oggetto_compare(g):
    chiave, fiala = g.nodo("prova"), g.nodo("prova")
    g.filo(fiala, "apre", da=chiave)
    o = g.oggetto(fiala, scadenza=2, compare="disponibile")
    assert g.stato(esame(), esame(), esame()).restano == {}
    assert g.stato(esame(), esame(chiave)).restano == {("oggetto", o): 2}      # l'azione che lo fa comparire non conta


def test_una_prova_data_anche_altrove_non_si_blocca(g):
    p = g.nodo("prova")
    a, _ = g.oggetto(p, scadenza=1), g.oggetto(p)
    s = g.stato(esame())
    assert s.scaduti == {a} and s.stati[p] == "aperto"


def test_un_azione_che_si_ottiene_anche_esaminando_resta_possibile(g):
    fuga = g.nodo("azione")
    g.oggetto(fuga)
    g.oggetto(scadenza=3, conseguenza=fuga)
    assert g.stato().stati[fuga] == "aperto"


def test_quesito_che_scade(g):
    a, q, via = g.nodo("prova"), g.nodo("quesito", spazi=1), g.nodo("azione")
    c = g.combinazione(q, a)
    g.filo(q, "apre", da=a)
    g.dati["nodi"][q].update(scadenza=2, scadenza_id=via)
    assert g.stato(esame()).restano == {}
    aperto = [esame(a)]
    assert g.stato(*aperto).restano == {("quesito", q): 2}
    s = g.stato(*aperto, esame(), esame())
    assert (s.stati[q], s.stati[via]) == ("bloccato", "completato") and s.tardi == {q} and q in s.visti
    assert g.stato(*aperto, esame(), m("risolvi", q, c), esame(), esame()).tardi == set()
    s = g.stato(*aperto, esame(), esame(), m("forza_apri", q))
    assert s.stati[q] == "aperto" and s.restano == {("quesito", q): 2}          # riaprirlo ridà il tempo


def test_azioni_di_scadenza_raggiungibili(g):
    via = g.nodo("azione")
    g.oggetto(scadenza=1, conseguenza=via)
    assert codici(g) == set()


def test_conseguenza_senza_limite_resta_un_azione_normale(g):
    """Se la Master toglie tentativi o scadenza, l'azione scelta torna possibile."""
    a, b, q = g.nodo("azione"), g.nodo("azione"), g.nodo("quesito")
    g.dati["nodi"][q].update(tentativi=0, fallimento_id=a, scadenza=0)
    g.oggetto(scadenza=0, conseguenza=b)
    s = g.stato()
    assert s.stati[a] == s.stati[b] == "aperto"
    assert not {(a, "irraggiungibile"), (b, "irraggiungibile")} & codici(g)
