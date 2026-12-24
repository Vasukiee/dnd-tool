import os
import re
import markdown as md_lib


COPIONI_DIR = os.path.join(os.path.dirname(__file__), "copioni")

# Esempi che deve riconoscere:
#   sessione_01.md
#   sessione_01_scena_00.md
#   sessione_12_qualunque_cosa.md
#   episodio_02_sessione_01.md
#   episodio_02_sessione_01_scena_00.md
PATTERN_NOME_FILE = re.compile(r"^(?:episodio_(\d+)_)?sessione_(\d+)((?:_.*)?\.md)$", re.IGNORECASE)

# Un copione si riconosce da un solo numero, il codice: episodio * 1000 + sessione.
# Senza episodio il codice è il numero della sessione, come è sempre stato.
MASSIMO = 999


def codice(episodio, sessione):
    return (episodio or 0) * (MASSIMO + 1) + sessione


def episodio_e_sessione(codice_):
    """(numero dell'episodio o None, numero della sessione)"""
    episodio, sessione = divmod(codice_, MASSIMO + 1)
    return episodio or None, sessione


def nome_sessione(codice_):
    episodio, sessione = episodio_e_sessione(codice_)
    return f"Episodio {episodio}, sessione {sessione}" if episodio else f"Sessione {sessione}"


def _assicura_cartella():
    os.makedirs(COPIONI_DIR, exist_ok=True)


def _estrai_codice(nome_file):
    """Il codice del copione a cui appartiene un file, o None se il nome non combacia."""
    m = PATTERN_NOME_FILE.match(nome_file)
    if not m or int(m[2]) > MASSIMO:
        return None
    return codice(int(m[1] or 0), int(m[2]))


def _estrai_titolo(testo_md):
    """Ritorna il primo H1 (# ...) trovato, con H2 come fallback.
    Ritorna None se non trova nessuno dei due."""
    primo_h2 = None
    for riga in testo_md.splitlines():
        riga = riga.strip()
        if not riga.startswith("#"):
            continue
        livello = len(riga) - len(riga.lstrip("#"))
        testo = riga[livello:].strip()
        if livello == 1:
            return testo
        if livello == 2 and primo_h2 is None:
            primo_h2 = testo
    return primo_h2


def estrai_titolo(testo_md):
    """Versione pubblica di _estrai_titolo."""
    return _estrai_titolo(testo_md)


def get_file_path_sessione(codice_):
    """Il percorso del primo file .md del copione, o None se non esiste."""
    _assicura_cartella()
    nomi = _file_del_copione(codice_)
    return os.path.join(COPIONI_DIR, nomi[0]) if nomi else None


class NumeroNonValido(ValueError):
    """Il messaggio è già scritto per chi usa la pagina."""


def _file_del_copione(codice_):
    return sorted(f for f in os.listdir(COPIONI_DIR) if _estrai_codice(f) == codice_)


def _nome_file(codice_, resto=".md"):
    episodio, sessione = episodio_e_sessione(codice_)
    return (f"episodio_{episodio:02d}_" if episodio else "") + f"sessione_{sessione:02d}{resto}"


def _controlla_libero(codice_):
    if not 1 <= episodio_e_sessione(codice_)[1] <= MASSIMO:
        raise NumeroNonValido(f"Il numero della sessione va da 1 a {MASSIMO}.")
    if _file_del_copione(codice_):
        dove = nome_sessione(codice_)
        dove = f"per la sessione {codice_}" if dove.startswith("S") else f"in {dove[0].lower() + dove[1:]}"
        raise NumeroNonValido(f"C'è già un copione {dove}: cambia prima il numero di quello.")


def crea_copione(codice_, titolo=""):
    _assicura_cartella()
    _controlla_libero(codice_)
    titolo = " ".join(titolo.split()) or f"Sessione {episodio_e_sessione(codice_)[1]}"
    with open(os.path.join(COPIONI_DIR, _nome_file(codice_)), "x", encoding="utf-8") as f:
        f.write(f"# {titolo}\n")


def _titolo_rinumerato(testo, vecchio, nuovo):
    """Cambia "Sessione 3" solo nella riga da cui si legge il titolo."""
    titolo = _estrai_titolo(testo)
    if not titolo:
        return testo
    cambiato = re.sub(rf"\b(sessione\s+)0*{vecchio}\b", rf"\g<1>{nuovo}", titolo, flags=re.IGNORECASE)
    return re.sub(rf"(?m)^(\s*#{{1,2}}\s*){re.escape(titolo)}", lambda m: m.group(1) + cambiato, testo, count=1)


def rinumera(vecchio, nuovo):
    """Sposta un copione a un altro codice, rinominando tutti i suoi file."""
    _assicura_cartella()
    if not _file_del_copione(vecchio):
        raise NumeroNonValido(f"Nessun copione trovato: {nome_sessione(vecchio)}.")
    if nuovo != vecchio:
        _controlla_libero(nuovo)
        _rinomina({vecchio: nuovo})


def rinumera_episodio(vecchio, nuovo):
    """I copioni seguono l'episodio che cambia numero. Restituisce {codice: codice nuovo}."""
    _assicura_cartella()
    spostati = {c: codice(nuovo, episodio_e_sessione(c)[1])
                for c in {_estrai_codice(f) for f in os.listdir(COPIONI_DIR)}
                if c is not None and episodio_e_sessione(c)[0] == vecchio}
    for arrivo in spostati.values():
        _controlla_libero(arrivo)
    _rinomina(spostati)
    return spostati


def _rinomina(spostati):
    """Rinomina i file di uno o più copioni e, se cambia, il numero nel loro titolo.
    Se qualcosa va storto a metà, i file tornano come prima."""
    fatti = []      # (percorso di prima, percorso nuovo, contenuto di prima)
    try:
        for nome, vecchio, nuovo in [(f, v, n) for v, n in spostati.items() for f in _file_del_copione(v)]:
            prima = os.path.join(COPIONI_DIR, nome)
            dopo = os.path.join(COPIONI_DIR, _nome_file(nuovo, PATTERN_NOME_FILE.match(nome)[3]))
            # newline="": gli a capo del file restano quelli che erano
            with open(prima, "r", encoding="utf-8", newline="") as f:
                testo = f.read()
            os.rename(prima, dopo)
            fatti.append((prima, dopo, testo))
            rinumerato = _titolo_rinumerato(testo, episodio_e_sessione(vecchio)[1], episodio_e_sessione(nuovo)[1])
            if rinumerato != testo:
                with open(dopo, "w", encoding="utf-8", newline="") as f:
                    f.write(rinumerato)
    except (OSError, UnicodeDecodeError) as errore:
        for prima, dopo, testo in reversed(fatti):
            with open(dopo, "w", encoding="utf-8", newline="") as f:
                f.write(testo)
            os.rename(dopo, prima)
        raise NumeroNonValido("Non riesco a rinominare il copione: forse è aperto in un altro programma. "
                              "Chiudilo e riprova.") from errore


def elenca_sessioni():
    """Scansiona la cartella copioni/ e ritorna una lista di dict:
    [{"codice": 2001, "episodio": 2, "numero": 1, "nome": "Episodio 2, sessione 1",
      "titolo": "...", "file_count": 2}, ...]
    dalla più recente: prima l'episodio, poi la sessione."""
    _assicura_cartella()
    sessioni = {}  # codice -> {"titolo": str|None, "files": [nomi_file ordinati]}

    nomi_file = sorted(os.listdir(COPIONI_DIR))  # ordine alfabetico, garantisce scena_00 prima di scena_01
    for nome_file in nomi_file:
        chiave = _estrai_codice(nome_file)
        if chiave is None:
            continue  # file che non segue la convenzione, ignorato silenziosamente
        sessioni.setdefault(chiave, {"titolo": None, "files": []})
        sessioni[chiave]["files"].append(nome_file)

    risultato = []
    for chiave, dati in sessioni.items():
        if dati["titolo"] is None and dati["files"]:
            primo_file = dati["files"][0]
            path = os.path.join(COPIONI_DIR, primo_file)
            try:
                with open(path, "r", encoding="utf-8") as f:
                    testo = f.read()
                dati["titolo"] = _estrai_titolo(testo)
            except OSError:
                pass
        episodio, numero = episodio_e_sessione(chiave)
        risultato.append({
            "codice": chiave,
            "episodio": episodio,
            "numero": numero,
            "nome": nome_sessione(chiave),
            "titolo": dati["titolo"] or f"Sessione {numero}",
            "file_count": len(dati["files"]),
        })

    risultato.sort(key=lambda s: s["codice"], reverse=True)
    return risultato


_RE_IMG = re.compile(r'!\[([^\]|]*)((?:\|[^\]|]+)*)\]\(([^)]+)\)')

_ALIGN_MAP = {
    "sx": "left", "left": "left",
    "centro": "center", "center": "center",
    "dx": "right", "right": "right",
}

def _processa_immagini(testo_md):
    """Converte la sintassi immagine Markdown in tag <img> con larghezza e
    allineamento opzionali. Gli attributi vanno dopo l'alt, separati da '|',
    in qualsiasi ordine:
      ![alt](url)                → max-width:100%, allineata a sinistra
      ![alt|400](url)            → larghezza max 400px
      ![alt|centro](url)         → centrata
      ![alt|400|dx](url)         → larghezza 400px, allineata a destra
    Allineamenti accettati: sx/left, centro/center, dx/right.
    """
    def sostituisci(m):
        alt, opts, src = m.group(1), m.group(2), m.group(3)
        larghezza = None
        align = "left"
        for tok in opts.split("|"):
            tok = tok.strip()
            if not tok:
                continue
            if tok.isdigit():
                larghezza = tok
            elif tok.lower() in _ALIGN_MAP:
                align = _ALIGN_MAP[tok.lower()]
        stile = ["display:block"]
        if larghezza:
            stile += [f"max-width:{larghezza}px", "width:100%"]
        else:
            stile.append("max-width:100%")
        if align == "center":
            stile += ["margin-left:auto", "margin-right:auto"]
        elif align == "right":
            stile += ["margin-left:auto", "margin-right:0"]
        else:
            stile += ["margin-left:0", "margin-right:auto"]
        return f'<img src="{src}" alt="{alt}" style="{";".join(stile)}">'
    return _RE_IMG.sub(sostituisci, testo_md)


def _proteggi_blocchi_master_e_personaggi(testo_md):
    """Sostituisce **(Master)** e **NomePersonaggio** con marcatori HTML
    PRIMA della conversione markdown, così il convertitore li lascia stare
    e possiamo applicarci classi CSS dedicate.

    Regola di distinzione: se il contenuto dentro **...** inizia con "(",
    è un blocco Master. Altrimenti è il nome di un personaggio.
    """

    def sostituisci(m):
        contenuto = m.group(1)
        if contenuto.startswith("("):
            return f'<span class="copione-master">{contenuto}</span>'
        else:
            return f'<span class="copione-personaggio">{contenuto}</span>'

    # **qualcosa** ma non a inizio riga di un titolo (#...) - i titoli non
    # usano ** quindi questo pattern semplice va bene per il nostro caso.
    pattern = re.compile(r"\*\*([^*]+)\*\*")
    return pattern.sub(sostituisci, testo_md)


def renderizza_sessione(codice_):
    """Legge e concatena tutti i file di una sessione, applica il
    riconoscimento Master/personaggio, converte in HTML, ed estrae la
    lista degli heading H2 (per l'indice di navigazione laterale).

    Ritorna (titolo, html, heading_list) oppure (None, None, None) se la
    sessione non esiste. heading_list è una lista di dict:
    [{"id": "scena-0-...", "testo": "SCENA 0: ..."}, ...]

    Nota tecnica: l'estensione 'toc' di python-markdown si interrompe
    silenziosamente (smette di popolare toc_tokens dopo il primo titolo)
    quando il testo contiene tag HTML grezzi inline come i nostri <span>
    di Master/personaggio - è un comportamento limite della libreria
    quando mescola HTML raw con il parsing dei titoli. Per questo motivo
    estraiamo gli heading H2 parsando direttamente l'HTML già generato con
    BeautifulSoup, invece di fidarci di toc_tokens.
    """
    sessioni = elenca_sessioni()
    info = next((s for s in sessioni if s["codice"] == codice_), None)
    if info is None:
        return None, None, None

    _assicura_cartella()
    nomi_file = _file_del_copione(codice_)

    testo_completo = []
    for nome_file in nomi_file:
        path = os.path.join(COPIONI_DIR, nome_file)
        with open(path, "r", encoding="utf-8") as f:
            testo_completo.append(f.read())
    testo_unito = "\n\n---\n\n".join(testo_completo)  # separatore visivo tra file/scene

    testo_protetto = _processa_immagini(testo_unito)
    testo_protetto = _proteggi_blocchi_master_e_personaggi(testo_protetto)

    # toc ci serve solo per assegnare id univoci agli heading (gestisce da
    # sola le collisioni, es. titoli duplicati -> id_1, id_2...), anche se
    # non possiamo fidarci della sua lista toc_tokens per il motivo sopra.
    html = md_lib.markdown(testo_protetto, extensions=["nl2br", "toc"])

    heading_list = _estrai_h2_da_html(html)

    return info["titolo"], html, heading_list


def _estrai_h2_da_html(html):
    """Estrae {id, testo} di ogni <h2> dall'HTML già renderizzato,
    usando BeautifulSoup invece dei toc_tokens (vedi nota in
    renderizza_sessione sul perché)."""
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(html, "html.parser")
    risultato = []
    for h2 in soup.find_all("h2"):
        risultato.append({
            "id": h2.get("id", ""),
            "testo": h2.get_text(strip=True),
        })
    return risultato