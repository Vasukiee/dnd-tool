"""Il testo dei ritrovamenti: censure, Markdown e ciò che ogni vista può leggere.

||così|| è censurato. In vista giocatori il testo diventa barre QUI, prima di
arrivare alle pagine: al browser non resta nulla da scoprire. Nel dubbio si
copre: una censura non chiusa arriva fino alla fine, e tre o più | di fila non
ne chiudono mai una."""
import hashlib
import re

import markdown
from markupsafe import Markup, escape

CAMPI = ("nome", "classe", "descrizione_breve", "didascalia", "fascicolo")

_STANGHETTE = re.compile(r"\|{2,}")
# Segni di Markdown a inizio riga: restano fuori dalla censura, così un titolo resta un titolo.
# Non i numeri degli elenchi: «1987. Fondazione» direbbe l'anno
_INIZIO_RIGA = re.compile(r"[ \t]*(?:(?:#{1,6}|>|[-*+])[ \t]+)*")
_BARRE = (4, 8, 16, 32)     # poche lunghezze, per non suggerire la parola
_APRE, _POI, _CHIUDE = "\ue000", "\ue001", "\ue002"     # segnaposto che il Markdown non tocca


def pulisci(testo):
    """A capo uniformi e niente segnaposto scritti a mano."""
    return re.sub("[\ue000-\ue002]", "", (testo or "").replace("\r\n", "\n").replace("\r", "\n"))


def _censure(testo):
    """[(inizio, inizio del contenuto, fine del contenuto, fine)] di ogni censura."""
    trovate, aperta = [], None
    for m in _STANGHETTE.finditer(testo):
        if aperta is None:
            aperta = m
            continue
        trovate.append((aperta.start(), aperta.end(), m.start(), m.end()))
        aperta = m if len(m[0]) > 2 else None
    if aperta is not None:
        trovate.append((aperta.start(), aperta.end(), len(testo), len(testo)))
    return trovate


def _sostituisci(testo, copri):
    """Riscrive ogni riga censurata con copri(indice, riga)."""
    pezzi, qui = [], 0
    for indice, (inizio, da, a, fine) in enumerate(_censure(testo)):
        pezzi.append(testo[qui:max(qui, inizio)])
        a_capo = inizio == 0 or testo[inizio - 1] == "\n"
        for n, riga in enumerate(testo[da:a].split("\n")):
            segni = _INIZIO_RIGA.match(riga)[0] if n or a_capo else ""
            pezzi.append(("\n" if n else "") + segni + (copri(indice, riga[len(segni):]) if riga[len(segni):].strip() else ""))
        qui = fine
    return "".join(pezzi) + testo[qui:]


def _barra(_, riga):
    return "█" * next((n for n in _BARRE if len(riga.strip()) <= n), _BARRE[-1])


def oscura(testo):
    return _sostituisci(pulisci(testo), _barra)


def senza_segni(testo):
    """Il testo in chiaro, senza stanghette: solo per la vista Master."""
    return _STANGHETTE.sub("", pulisci(testo))


# --- MODIFICHE ---

def versione(testo):
    return hashlib.sha256(pulisci(testo).encode()).hexdigest()[:16]


def _togli(testo, indice):
    censure = _censure(testo)
    inizio, da, a, fine = censure[indice]
    # Stanghette in comune con la censura vicina: a quella ne servono due
    prima = "||" if indice and censure[indice - 1][3] == da else ""
    dopo = "||" if indice + 1 < len(censure) and censure[indice + 1][0] == a else ""
    return testo[:inizio] + prima, testo[da:a], dopo + testo[fine:]


def svela(testo, indice, attesa):
    """Toglie una censura. None se il testo non è più quello che la pagina mostrava."""
    testo = pulisci(testo)
    if versione(testo) != attesa or not 0 <= indice < len(_censure(testo)):
        return None
    return "".join(_togli(testo, indice))


def censura(prima, scelta, dopo):
    """Copre la scelta, o la scopre se è già coperta. Senza scelta vale la parola
    sotto il cursore. Restituisce di nuovo (prima, scelta, dopo)."""
    prima, scelta, dopo = pulisci(prima), pulisci(scelta), pulisci(dopo)
    testo, da, a = prima + scelta + dopo, len(prima), len(prima) + len(scelta)
    if not scelta.strip():
        da -= len(re.search(r"\w*$", prima)[0])
        a = len(prima + scelta) + (len(re.match(r"\w*", dopo)[0]) if not scelta else 0)
    da += len(testo[da:a]) - len(testo[da:a].lstrip())
    a = max(da, da + len(testo[da:a].rstrip()))

    censure = _censure(testo)
    for indice, (inizio, _, _, fine) in enumerate(censure):
        if inizio <= da and a <= fine and (da < a or inizio < da < fine):
            return _togli(testo, indice)
    if da == a:
        return prima, scelta, dopo
    # Quelle toccate si fondono in una sola: due censure annidate si invertirebbero
    # (si ripete: allargandosi se ne possono toccare altre)
    larga = None
    while larga != (da, a):
        larga = da, a
        for inizio, _, _, fine in censure:
            if inizio <= a and da <= fine:
                da, a = min(da, inizio), max(a, fine)
    # Un | rimasto accanto alle stanghette nuove ne cambierebbe il numero
    dentro = testo[da:a]
    dentro = _STANGHETTE.sub(lambda m: " " if len(m[0]) > 2 and 0 < m.start() and m.end() < len(dentro) else "", dentro)
    dentro = (" " if dentro.startswith("|") else "") + dentro + (" " if dentro.endswith("|") else "")
    prima, dopo = testo[:da], testo[a:]
    return prima + (" " if prima.endswith("|") else "") + "||", dentro, "||" + (" " if dopo.startswith("|") else "") + dopo


# --- DA TESTO A PAGINA ---

def _convertitore():
    """Solo impaginazione: niente HTML, link, immagini o codice."""
    md = markdown.Markdown(extensions=["nl2br", "sane_lists"])
    md.preprocessors.deregister("html_block")
    for nome in ("code", "indent", "reference", "setextheader"):
        md.parser.blockprocessors.deregister(nome)
    for nome in ("backtick", "reference", "link", "image_link", "image_reference", "short_reference",
                 "short_image_ref", "autolink", "automail", "html", "entity"):
        md.inlinePatterns.deregister(nome)
    return md


# Un elenco subito sotto una riga di testo: Markdown vorrebbe una riga vuota
_ELENCO_ATTACCATO = re.compile(r"(?m)^(?![ \t]*(?:[-*+]|\d+\.)[ \t])(.*\S.*)\n(?=(?:[-*+]|\d+\.)[ \t])")


def _segna(testo):
    return _sostituisci(testo, lambda indice, riga: f"{_APRE}{indice}{_POI}{riga}{_CHIUDE}")


def _vesti(html, testo, svelabile):
    """Segnaposto e barre diventano etichette. svelabile: il campo da cui un clic toglie la censura."""
    clic = (f' role="button" tabindex="0" title="Svela" data-campo="{svelabile}" data-versione="{versione(testo)}"'
            if svelabile else "")
    pezzi, indice = [], None
    for pezzo in re.split(f"(<[^>]*>|{_APRE}\\d+{_POI}|{_CHIUDE})", html):
        if pezzo.startswith(_APRE):
            indice = pezzo[1:-1]
        elif pezzo == _CHIUDE:
            indice = None
        elif indice is None or pezzo.startswith("<") or not pezzo.strip():
            pezzi.append(pezzo)
        else:       # un'etichetta per ogni pezzo di testo: una censura può finire a metà di un grassetto
            pezzi.append(f'<span class="censura censura--letta"{clic} data-indice="{indice}">{pezzo}</span>')
    html = "".join(pezzi)
    return Markup(re.sub("█+", r'<span class="censura" role="img" aria-label="testo censurato">\g<0></span>', html))


def html_riga(testo, svelabile=None):
    testo = pulisci(testo)
    return _vesti(str(escape(_segna(testo))), testo, svelabile)


def html_fascicolo(testo, svelabile=None):
    testo = pulisci(testo)
    return _vesti(_convertitore().convert(_ELENCO_ATTACCATO.sub(r"\1\n\n", _segna(testo))), testo, svelabile)


# --- CHI VEDE COSA ---

def per_vista(ritrovamento, giocatrice):
    """Il ritrovamento pronto per le pagine, o None se questa vista non deve sapere che esiste.
    Dopo di qui, in vista giocatori, il testo censurato non c'è più."""
    if ritrovamento is None or (giocatrice and not ritrovamento["visibile_giocatrice"]):
        return None
    campi = {c: pulisci(ritrovamento[c]) for c in CAMPI}
    timbro = ("Riservato" if any(_censure(t) for t in campi.values())
              else "Declassificato" if campi["fascicolo"].strip() else "In analisi")
    if giocatrice:
        campi = {c: oscura(t) for c, t in campi.items()}
    return {**ritrovamento, **campi, "timbro": timbro, "titolo": senza_segni(campi["nome"]),
            "codice": f"RIT-{ritrovamento['id']:03d}" if ritrovamento.get("id") else "RIT-···"}


def elenco_per_vista(ritrovamenti, giocatrice):
    return [r for r in (per_vista(r, giocatrice) for r in ritrovamenti) if r]
