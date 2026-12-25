"""Le censure dei ritrovamenti: nel dubbio si copre."""
import random

import pytest

import fascicoli as f


def test_oscura():
    assert f.oscura("L'ago indica ||Atlantide|| sempre") == "L'ago indica " + "█" * 16 + " sempre"
    assert f.oscura("nessun segreto | qui") == "nessun segreto | qui"
    assert f.oscura(None) == ""


def test_le_barre_non_dicono_la_lunghezza():
    assert {len(f.oscura(f"||{'x' * n}||")) for n in range(1, 200)} == {4, 8, 16, 32}


@pytest.mark.parametrize("testo", [
    "||SEGRETO",                            # mai chiusa
    "||a\n\nSEGRETO\n\nb||",                # su più paragrafi
    "||a\r\nSEGRETO\r\nb||",                # a capo di Windows
    "||||SEGRETO||||", "|||SEGRETO|||", "||a||||SEGRETO||", "||a|||SEGRETO||",
    "**grassetto ||SEGRETO** ancora||",
    "[x](||SEGRETO||)", "[x]: http://a \"||SEGRETO||\"", "`||SEGRETO||`", "    ||SEGRETO||", "<b title='||SEGRETO||'>",
    "<!-- ||SEGRETO|| -->", "||# SEGRETO||", "- ||SEGRETO||\n> ||SEGRETO||", "\\||SEGRETO||",
    "\ue0000\ue001||SEGRETO||\ue002", "|\ue000|SEGRETO||",
])
def test_nessuna_via_d_uscita(testo):
    vista = f.oscura(testo)
    assert "SEGRETO" not in vista
    assert "SEGRETO" not in f.html_fascicolo(vista) and "SEGRETO" not in f.html_riga(vista)
    assert "SEGRETO" in f.html_fascicolo(testo) and "SEGRETO" in f.html_riga(testo)       # la Master lo legge


def test_un_titolo_censurato_resta_un_titolo():
    assert f.html_fascicolo(f.oscura("||## Uno\ntesto||")).startswith("<h2><span")
    assert f.html_fascicolo("||## Uno||").startswith("<h2><span")


def test_niente_html_link_o_codice():
    html = f.html_fascicolo("<script>x</script> [a](javascript:x) ![i](http://x/y.png) <http://x.it> &amp;\n\n<div>\n\n    rientro")
    assert not any(t in html for t in ("<script", "<a ", "<img", "<div", "<code", "<pre"))
    assert "&lt;script&gt;" in html


def test_impaginazione():
    html = f.html_fascicolo("## Descrizione\nTesto **forte** e *piano*\n- uno\n- due\n\n> nota\n\nfine\n---")
    assert "<h2>Descrizione</h2>" in html and "<strong>forte</strong>" in html and "<em>piano</em>" in html
    assert html.count("<li>") == 2 and "<blockquote>" in html and "<hr" in html


def test_svela():
    testo = "a ||b|| c ||d||"
    assert f.svela(testo, 1, f.versione(testo)) == "a ||b|| c d"
    assert f.svela(testo, 0, "vecchia") is None and f.svela(testo, 2, f.versione(testo)) is None
    assert f.svela(testo, -1, f.versione(testo)) is None
    unite = "||a||||b||"
    assert f.svela(unite, 0, f.versione(unite)) == "a||b||"
    assert f.svela(unite, 1, f.versione(unite)) == "||a||b"
    aperta = "a ||b"
    assert f.svela(aperta, 0, f.versione(aperta)) == "a b"


@pytest.mark.parametrize("pezzi, atteso", [
    (("a ", "b", " c"), "a ||b|| c"),
    (("a", " b ", "c"), "a ||b|| c"),               # gli spazi ai bordi restano fuori
    (("una par", "", "ola qui"), "una ||parola|| qui"),
    (("a ", "", " b"), "a  b"),                     # nulla da coprire
    (("", "a ||b|| c", ""), "||a b c||"),           # mai annidate
    (("||a ", "b|| c", ""), "||a b c||"),
    (("||a||", "b", "||c||"), "||abc||"),
    (("||", "a", "||"), "a"), (("", "||a||", ""), "a"), (("x ||a", "", "b||"), "x ab"),     # di nuovo: scopre
    (("", "uno\n\ndue", ""), "||uno\n\ndue||"),
    (("", "a|", ""), "||a| ||"),
    (("", "codice", "|nome ||segreto||"), "||codice|| |nome ||segreto||"),
    (("x|", "a", ""), "x| ||a||"),
    (("||uno||||du", "e|| tre", " fine"), "||uno due tre|| fine"),
])
def test_pulsante_censura(pezzi, atteso):
    assert "".join(f.censura(*pezzi)) == atteso


def visibili(testo):
    return {c for c in f.oscura(testo) if c.isalnum()}


def test_censura_non_scopre_mai_altro():
    """Lettere tutte diverse, stanghette a caso: dopo il pulsante la scelta è coperta e nulla si è scoperto."""
    caso = random.Random(7)
    coperte = 0
    for _ in range(20000):
        lettere = iter("abcdefghijklmnopqrstuvwxyz0123456789")
        pezzi = [caso.choice(["|", "||", "|||", "||||", " ", "\n", "- ", "1", None, None, None, None]) for _ in range(caso.randint(1, 14))]
        testo = "".join(next(lettere) if p is None else p.replace("1", next(lettere) + ". ") for p in pezzi)
        da, a = sorted(caso.randint(0, len(testo)) for _ in "xx")
        prima, scelta, dopo = testo[:da], testo[da:a], testo[a:]
        if not scelta.strip():
            continue
        risultato = f.censura(prima, scelta, dopo)
        lette = visibili(testo)
        if visibili("".join(risultato)) > lette:
            # l'unico caso in cui si scopre: la scelta stava tutta dentro una censura già fatta
            assert not {c for c in scelta if c.isalnum()} & lette, testo
            continue
        coperte += 1
        assert visibili("".join(risultato)) <= lette, (testo, scelta)
        assert not {c for c in scelta if c.isalnum()} & visibili("".join(risultato)), (testo, scelta, risultato)
    assert coperte > 5000


@pytest.mark.parametrize("testo", ["||1987. Fondazione||", "||4. 7. 1. codice||", "a\n||4471. ||\nb", "||- 3. x||"])
def test_i_numeri_a_inizio_riga_si_coprono(testo):
    assert not any(c.isdigit() for c in f.oscura(testo))


def test_censura_a_cavallo_del_grassetto():
    """La Master deve vedere coperto tutto ciò che lo è."""
    import re
    html = f.html_fascicolo("**Il porto ||e** la spia|| fine", "fascicolo")
    assert "spia" not in re.sub(r"<span class=\"censura.*?</span>", "", html) and html.count('data-indice="0"') == 2


def test_censurare_due_volte_torna_come_prima():
    una = f.censura("a ", "b", " c")
    assert f.censura(*una) == ("a ", "b", " c")


def oggetto(**campi):
    return {"id": 7, "visibile_giocatrice": 1, "nome": "Bussola", "classe": "", "descrizione_breve": "",
            "didascalia": "", "fascicolo": "", **campi}


def test_per_vista():
    assert f.per_vista(None, False) is None
    assert f.per_vista(oggetto(visibile_giocatrice=0), True) is None
    assert f.per_vista(oggetto(visibile_giocatrice=0), False)["titolo"] == "Bussola"
    segreto = oggetto(**{c: "x ||SEGRETO||" for c in f.CAMPI})
    assert "SEGRETO" not in repr(f.per_vista(segreto, True))
    assert f.per_vista(segreto, False)["titolo"] == "x SEGRETO"
    assert f.per_vista(segreto, True)["codice"] == "RIT-007"
    assert [f.per_vista(oggetto(**c), True)["timbro"] for c in ({}, {"fascicolo": "a"}, {"nome": "||a||"})] == [
        "In analisi", "Declassificato", "Riservato"]
