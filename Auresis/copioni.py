import hashlib
import json
import os
import re

import markdown as md_lib
from markupsafe import escape
from urllib.parse import quote

import db

COPIONI_DIR = os.path.join(os.path.dirname(__file__), "copioni")

# Esempi che deve riconoscere:
#   sessione_01.md
#   sessione_01_scena_00.md
#   sessione_12_qualunque_cosa.md
PATTERN_NOME_FILE = re.compile(r"^sessione_(\d+)(?:_.*)?\.md$", re.IGNORECASE)


def _assicura_cartella():
    os.makedirs(COPIONI_DIR, exist_ok=True)


def _estrai_numero_sessione(nome_file):
    """Ritorna il numero di sessione (int) da un nome file, o None se non combacia."""
    m = PATTERN_NOME_FILE.match(nome_file)
    if not m:
        return None
    return int(m.group(1))


def _estrai_titolo(testo_md):
    """Estrae il titolo del copione (il primo H1) e pulisce in automatico
    la dicitura 'Sessione #: ' lasciando solo il nome della sessione."""
    for riga in testo_md.splitlines():
        riga = riga.strip()
        if riga.startswith("# "):
            raw_titolo = riga.lstrip("#").strip()
            # Pulisce "Sessione 1:", "SESSIONE 12: ", ecc.
            return re.sub(r'(?i)^Sessione\s+\d+:\s*', '', raw_titolo)
    return None


def elenca_sessioni():
    """Scansiona la cartella copioni/ e il database, ritorna una lista di dict:
    [{"numero": 1, "titolo": "...", "file_count": 2}, ...]
    ordinata per numero di sessione decrescente (la più recente prima)."""
    _assicura_cartella()
    sessioni = {}  # numero -> {"titolo": str|None, "files": [nomi_file ordinati]}

    # 1. Carica le sessioni dal database (se in modalità db)
    if db.get_storage_mode() == "db":
        for numero, testo_db in db.get_sessioni_testi_db().items():
            titolo_db = _estrai_titolo(testo_db) if testo_db else None
            sessioni[numero] = {"titolo": titolo_db, "files": [], "in_db": True}

    # 2. Scansiona i file locali
    nomi_file = sorted(os.listdir(COPIONI_DIR))  # ordine alfabetico, garantisce scena_00 prima di scena_01
    for nome_file in nomi_file:
        numero = _estrai_numero_sessione(nome_file)
        if numero is None:
            continue  # file che non segue la convenzione, ignorato silenziosamente
        if numero not in sessioni:
            sessioni[numero] = {"titolo": None, "files": [], "in_db": False}
        sessioni[numero]["files"].append(nome_file)

    risultato = []
    for numero, dati in sessioni.items():
        if dati["titolo"] is None and dati["files"] and not dati.get("in_db", False):
            primo_file = dati["files"][0]
            path = os.path.join(COPIONI_DIR, primo_file)
            try:
                with open(path, "r", encoding="utf-8") as f:
                    testo = f.read()
                dati["titolo"] = _estrai_titolo(testo)
            except OSError:
                pass
        risultato.append({
            "numero": numero,
            "titolo": dati["titolo"] or f"Sessione {numero}",
            "file_count": len(dati["files"]),
            "in_db": dati.get("in_db", False)
        })

    risultato.sort(key=lambda s: s["numero"], reverse=True)
    return risultato


def estrai_titolo(testo_md):
    """Versione pubblica di _estrai_titolo."""
    return _estrai_titolo(testo_md)


def get_file_path_sessione(numero_sessione):
    """Ritorna il percorso del primo file .md per la sessione, o None se non esiste."""
    _assicura_cartella()
    file_sessione = sorted([
        f for f in os.listdir(COPIONI_DIR)
        if f.endswith(".md") and _estrai_numero_sessione(f) == numero_sessione
    ])
    if not file_sessione:
        return None
    return os.path.join(COPIONI_DIR, file_sessione[0])


def salva_testo_sessione(numero_sessione, testo):
    """Salva il testo del copione sul DB o su disco in base allo STORAGE_MODE."""
    if db.get_storage_mode() == "db":
        db.upsert_sessione_testo(numero_sessione, testo)
    else:
        percorso = get_file_path_sessione(numero_sessione)
        if not percorso:
            _assicura_cartella()
            percorso = os.path.join(COPIONI_DIR, f"sessione_{numero_sessione:02d}.md")
        with open(percorso, "w", encoding="utf-8") as f:
            f.write(testo)


def get_testo_sessione(numero_sessione):
    """Ritorna il testo completo della sessione."""
    if db.get_storage_mode() == "db":
        testo_db = db.get_sessione_testo(numero_sessione)
        if testo_db is not None:
            return testo_db
        
    _assicura_cartella()
    nomi_file = sorted([
        f for f in os.listdir(COPIONI_DIR)
        if _estrai_numero_sessione(f) == numero_sessione
    ])
    if not nomi_file:
        return ""
        
    testo_completo = []
    for nome_file in nomi_file:
        path = os.path.join(COPIONI_DIR, nome_file)
        with open(path, "r", encoding="utf-8") as f:
            testo_completo.append(f.read())
    return "\n\n---\n\n".join(testo_completo)


def impronta(testo):
    """Riconosce una versione del copione: l'editor la rimanda quando salva,
    così si vede se nel frattempo il testo è cambiato altrove."""
    return hashlib.sha256(testo.encode("utf-8", "surrogatepass")).hexdigest()


_RE_IMG = re.compile(r'!\[([^\]|]*)((?:\|[^\]|]+)*)\]\(([^)]+)\)')

_ALIGN_MAP = {
    "sx": "left", "left": "left",
    "centro": "center", "center": "center",
    "dx": "right", "right": "right",
}


def _processa_audio_tags(testo_md, per_master=True):
    """Cerca tag testuali tipo @audio: Nome Traccia e li sostituisce
    con pulsanti interattivi. Pesca i dati interrogando il db audio."""
    pattern = re.compile(r"@audio:\s*([^\n]+)")
    # Tutte le tracce del copione con una sola query, non una per tag
    tracce = db.get_tracce_audio_by_nomi([m.group(1).strip() for m in pattern.finditer(testo_md)])
    # Versioni dei brani caricati (una query, solo se il copione ha tracce file)
    versioni = (db.get_versioni_audio_caricati()
                if any(t and t.get('tipo_sorgente') == 'file' for t in tracce.values()) else {})

    def sostituisci(m):
        # escaping come in _processa_immagini: nome e campi della traccia
        # finiscono dentro attributi/testo HTML e non devono poterli rompere
        nome_traccia = escape(m.group(1).strip())
        traccia = tracce.get(m.group(1).strip())
        if traccia:
            traccia_id = traccia['id']
            tipo = escape(traccia['tipo_sorgente'])
            path = escape(traccia.get('file_path', '') or '')
            yt_id = escape(traccia.get('youtube_id', '') or '')
            start_time = traccia.get('timestamp_inizio', 0) or 0
            # I marcatori servono a @cue e al timer, sia per i file sia per YouTube. I nomi
            # possono anticipare la trama: nel copione pubblico non devono uscire.
            marcatori = json.dumps(db.get_marcatori(traccia) if per_master else [], ensure_ascii=False)
            extra = f'data-audio-marcatori="{escape(marcatori)}" '
            if traccia['tipo_sorgente'] == 'file':
                # Il file arriva da /audio/<id>/file (con ?v= per la cache)
                versione = versioni.get(traccia_id) or traccia.get('file_path') or ''
                src = f"/audio/{traccia_id}/file?v={quote(str(versione))}"
                extra += f'data-audio-src="{escape(src)}" '

            return (f'<span class="audio-recommendation-wrapper">'
                    f'<span class="audio-recommendation-label">Musica consigliata:</span> '
                    f'<button class="btn-inline-audio btn-audio-large" '
                    f'data-audio-id="{traccia_id}" '
                    f'data-audio-tipo="{tipo}" '
                    f'data-audio-path="{path}" '
                    f'data-audio-yt="{yt_id}" '
                    f'data-audio-start="{start_time}" '
                    f'data-audio-nome="{nome_traccia}" '
                    f'{extra}'
                    f'title="Riproduci {nome_traccia}">{nome_traccia}</button>'
                    f'</span>')
        else:
            return (f'<span class="audio-recommendation-wrapper">'
                    f'<span class="audio-recommendation-label">Musica consigliata:</span> '
                    f'<button class="btn-inline-audio btn-audio-large btn-audio-not-found" '
                    f'title="Traccia \'{nome_traccia}\' non trovata nel database" disabled>'
                    f'{nome_traccia}</button>'
                    f'</span>')
    return pattern.sub(sostituisci, testo_md)


def _processa_cue_tags(testo_md):
    """@cue: nome → pulsante che rilascia il marcatore 'nome' del brano in
    riproduzione: se il brano è nel loop d'attesa riparte verso quel punto,
    se non ci è ancora arrivato non si fermerà ad aspettare."""
    pattern = re.compile(r"@cue:\s*([^\n]+)")

    def sostituisci(m):
        nome = escape(m.group(1).strip())
        return (f'<span class="audio-recommendation-wrapper">'
                f'<span class="audio-recommendation-label" style="color:var(--gold);">Musica:</span> '
                f'<button class="btn-inline-cue btn-audio-large" data-cue="{nome}" '
                f'title="Fai proseguire la musica verso il marcatore «{nome}»">{nome}</button>'
                f'</span>')

    return pattern.sub(sostituisci, testo_md)


def _processa_indizi_tags(testo_md):
    pattern = re.compile(r"@indizio:\s*(\d+)-(\d+)\s*\|\s*([^\n]+)")
    
    def sostituisci(m):
        indagine_id = escape(m.group(1))
        nodo_id = escape(m.group(2))
        nome = escape(m.group(3).strip())

        return (f'<span class="audio-recommendation-wrapper">'
                f'<span class="audio-recommendation-label" style="color:var(--gold);">Indizio da sbloccare:</span> '
                f'<button class="btn-inline-indizio btn-audio-large" '
                f'data-indagine-id="{indagine_id}" '
                f'data-nodo-id="{nodo_id}" '
                f'title="Sblocca indizio: {nome}">{nome}</button>'
                f'</span>')

    return pattern.sub(sostituisci, testo_md)


def _processa_scene_tags(testo_md):
    pattern = re.compile(r"@scena:\s*(\d+)-(\d+)\s*\|\s*([^\n]+)")
    
    def sostituisci(m):
        indagine_id = escape(m.group(1))
        scena_id = escape(m.group(2))
        nome = escape(m.group(3).strip())

        return (f'<span class="audio-recommendation-wrapper">'
                f'<span class="audio-recommendation-label" style="color:var(--gold);">Cambio scena:</span> '
                f'<button class="btn-inline-scena btn-audio-large" '
                f'data-indagine-id="{indagine_id}" '
                f'data-scena-id="{scena_id}" '
                f'title="Passa alla scena: {nome}">{nome}</button>'
                f'</span>')

    return pattern.sub(sostituisci, testo_md)


def _processa_esamina_tags(testo_md):
    """@esamina: indagine-scena | etichetta → bottone che mostra ai giocatori
    la lista "Da esaminare" di quella scena."""
    pattern = re.compile(r"@esamina:\s*(\d+)-(\d+)\s*\|\s*([^\n]+)")

    def sostituisci(m):
        indagine_id = escape(m.group(1))
        scena_id = escape(m.group(2))
        nome = escape(m.group(3).strip())

        return (f'<span class="audio-recommendation-wrapper">'
                f'<span class="audio-recommendation-label" style="color:var(--gold);">Lista da esaminare:</span> '
                f'<button class="btn-inline-esamina btn-audio-large" '
                f'data-indagine-id="{indagine_id}" '
                f'data-scena-id="{scena_id}" '
                f'title="Mostra ai giocatori cosa si può esaminare nella scena {scena_id}">{nome}</button>'
                f'</span>')

    return pattern.sub(sostituisci, testo_md)


_RE_TEMPO = re.compile(r"^[ \t]*@tempo(-reset)?:\s*(\d+)(?:-(\d+))?\s*\|\s*([^\n]+?)[ \t]*$", re.MULTILINE)


def _processa_tempo_tags(testo_md, per_master=True):
    """@tempo: indagine-scena | etichetta → bottone del master che fa passare
    una tacca dell'alba dell'indagine (e la accende, se è spenta).
    @tempo-reset: con la stessa forma la azzera e la spegne. L'alba è della
    partita, non di una scena: il numero di scena è facoltativo e ignorato.
    Mai nel copione pubblico: fuori dalla vista master la riga sparisce."""
    def sostituisci(m):
        if not per_master:
            return ""
        reset = bool(m.group(1))
        indagine_id = escape(m.group(2))
        nome = escape(m.group(4).strip())
        classe = "btn-inline-tempo btn-inline-tempo--reset" if reset else "btn-inline-tempo"
        azione = "reset" if reset else "piu"
        titolo = "Azzera e spegne l'alba" if reset else "Una tacca in più sull'alba"

        return (f'<span class="audio-recommendation-wrapper copione-tempo">'
                f'<span class="audio-recommendation-label" style="color:var(--gold);">Alba:</span> '
                f'<button class="{classe} btn-audio-large" '
                f'data-indagine-id="{indagine_id}" '
                f'data-azione="{azione}" '
                f'title="{titolo}">{nome}</button>'
                f'<span class="copione-tempo__stato" data-tempo-stato="{indagine_id}"></span>'
                f'</span>')

    return _RE_TEMPO.sub(sostituisci, testo_md)


def _processa_sipario_tags(testo_md):
    pattern = re.compile(r"@sipario:\s*toggle", re.IGNORECASE)
    
    def sostituisci(m):
        return (f'<span class="audio-recommendation-wrapper">'
                f'<span class="audio-recommendation-label" style="color:var(--gold);">Azione master:</span> '
                f'<button class="btn-inline-sipario btn-audio-large" '
                f'title="Apri/Chiudi il sipario">🎭 Attiva Sipario</button>'
                f'</span>')

    return pattern.sub(sostituisci, testo_md)


def _processa_immagini(testo_md):
    """Converte la sintassi immagine Markdown in tag <img> con larghezza e
    allineamento opzionali. Attributi dopo l'alt separati da '|':
      ![alt](url)          → max-width:100%, allineata a sinistra
      ![alt|400](url)      → larghezza max 400px
      ![alt|centro](url)   → centrata
      ![alt|400|dx](url)   → larghezza 400px, allineata a destra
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
        return f'<img src="{escape(src)}" alt="{escape(alt)}" style="{";".join(stile)}">'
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


_RE_VARIANTI_INIZIO = re.compile(r"^\s*@varianti\s*(?::\s*(.*))?$", re.IGNORECASE)
_RE_VERSIONE = re.compile(r"^\s*@versione\s*:\s*(.*)$", re.IGNORECASE)
_RE_VARIANTI_FINE = re.compile(r"^\s*@fine-varianti\s*$", re.IGNORECASE)
_RE_SEGUE_TEMPO = re.compile(r"^\s*@segue-tempo\s*:\s*(\d+)(?:-\d+)?\s*$", re.IGNORECASE)


def _estrai_varianti(testo_md):
    """Toglie dal testo i blocchi di versioni alternative di una scena:

        @varianti: Ha preso la chiave?        (titolo facoltativo)
        @versione: Sì, l'ha presa
        ...testo di questa versione...
        @versione: No
        ...testo dell'altra versione...
        @fine-varianti

    Tra @varianti e la prima @versione può stare `@segue-tempo: 4-11` (o
    solo `4`): nella vista master la scheda suggerita dall'alba
    dell'indagine si evidenzia (la prima se in tempo, la seconda se in
    ritardo), senza selezionarla.

    Ogni blocco è sostituito da un segnaposto su una riga a sé.
    Ritorna (testo_con_segnaposto, blocchi) dove blocchi è una lista di
    {"titolo": str, "versioni": [(etichetta, testo_md), ...], "tempo": indagine | None}.
    Un blocco senza @fine-varianti si chiude a fine testo; il testo tra
    @varianti e la prima @versione è ignorato.
    """
    righe_out = []
    blocchi = []
    blocco = None
    for riga in testo_md.split("\n"):
        if blocco is None:
            m = _RE_VARIANTI_INIZIO.match(riga)
            if m:
                blocco = {"titolo": (m.group(1) or "").strip(), "versioni": [], "tempo": None}
                continue
            righe_out.append(riga)
            continue
        m = _RE_VERSIONE.match(riga)
        mt = _RE_SEGUE_TEMPO.match(riga) if not blocco["versioni"] else None
        if mt:
            blocco["tempo"] = int(mt.group(1))
        elif m:
            blocco["versioni"].append([m.group(1).strip(), []])
        elif _RE_VARIANTI_FINE.match(riga):
            righe_out += ["", _segnaposto_varianti(len(blocchi)), ""]
            blocchi.append(blocco)
            blocco = None
        elif blocco["versioni"]:
            blocco["versioni"][-1][1].append(riga)
    if blocco is not None:
        righe_out += ["", _segnaposto_varianti(len(blocchi)), ""]
        blocchi.append(blocco)

    for b in blocchi:
        b["versioni"] = [(etichetta or f"Versione {i + 1}", "\n".join(righe))
                         for i, (etichetta, righe) in enumerate(b["versioni"])]
    return "\n".join(righe_out), blocchi


def _segnaposto_varianti(indice):
    return f"@@varianti-{indice}@@"


def _html_varianti(blocco, indice, renderizza, per_master=True):
    """HTML a schede di un blocco di varianti. `renderizza` converte il
    markdown di una versione in HTML. Lo scambio di scheda è gestito via JS
    (delegato su document, vedi copioni_dettaglio.html)."""
    tempo = ""
    if per_master and blocco.get("tempo"):
        tempo = f' data-segue-tempo="{blocco["tempo"]}"'
    parti = [f'<div class="copione-varianti" data-varianti="{indice}"{tempo}>']
    if blocco["titolo"]:
        parti.append(f'<div class="copione-varianti__titolo">{escape(blocco["titolo"])}</div>')
    parti.append('<div class="copione-varianti__schede" role="tablist">')
    for i, (etichetta, _) in enumerate(blocco["versioni"]):
        attiva = "true" if i == 0 else "false"
        parti.append(f'<button type="button" class="copione-varianti__scheda" role="tab" '
                     f'aria-selected="{attiva}" data-versione="{i}">{escape(etichetta)}</button>')
    parti.append('</div>')
    for i, (_, testo) in enumerate(blocco["versioni"]):
        nascosto = "" if i == 0 else " hidden"
        parti.append(f'<div class="copione-varianti__pannello" role="tabpanel" '
                     f'data-versione="{i}"{nascosto}>{renderizza(testo)}</div>')
    parti.append('</div>')
    return "".join(parti)


# Limiti di un biglietto, controllati anche dal server quando lo si mostra
SPUNTI_MAX_VOCI = 40
SPUNTI_MAX_TESTO = 400

_RE_SPUNTI_INIZIO = re.compile(r"^\s*@spunti\b\s*:?\s*(.*?)\s*$", re.IGNORECASE)
_RE_SPUNTI_TESTA = re.compile(r"^(\d+)(?:-\d+)?\s*\|\s*(.+)$")
_RE_SPUNTI_FINE = re.compile(r"^\s*@fine[-_ ]?spunti\b.*$", re.IGNORECASE)
_RE_SPUNTI_VOCE = re.compile(r"^\s*[-*]\s+(.+?)\s*$")
_RE_SPUNTI_DIRETTIVA = re.compile(r"^\s*@\w")
# Incontrate prima di @fine-spunti dicono che la chiusura manca davvero
_RE_SPUNTI_CONFINE = re.compile(
    r"^\s*(?:@(?:spunti|scena|varianti|versione|fine-varianti)\b|@@varianti-|#{1,6}\s)", re.IGNORECASE)
# Righe che non possono stare in un blocco: ci si ferma lì se manca @fine-spunti
_RE_SPUNTI_ESTRANEA = re.compile(r"^\s*(?:@|#|\*\*|>|\||---)")


def _fine_blocco_spunti(righe, inizio):
    """(prima riga dopo il blocco, chiuso) per il blocco @spunti aperto alla
    riga prima di `inizio`. Senza @fine-spunti il blocco arriva alla prima
    riga che di sicuro non gli appartiene: così un refuso non si mangia il
    copione, e nel dubbio una riga resta nascosta alla giocatrice."""
    for i in range(inizio, len(righe)):
        if _RE_SPUNTI_FINE.match(righe[i]):
            return i + 1, True
        if _RE_SPUNTI_CONFINE.match(righe[i]):
            break
    voci = False
    vuota = False  # la riga precedente era vuota
    for i in range(inizio, len(righe)):
        riga = righe[i]
        if not riga.strip():
            vuota = True
            continue
        if _RE_SPUNTI_VOCE.match(riga):
            voci = True
        elif (_RE_SPUNTI_ESTRANEA.match(riga) or (voci and vuota)
              or (vuota and riga.lstrip().startswith("_"))):
            return i, False
        vuota = False
    return len(righe), False


def _testo_piano(testo):
    """Il biglietto è testo semplice: via grassetti e corsivi del copione."""
    testo = testo.replace("**", "")
    return re.sub(r"(?<!\w)([_*])(?=\S)(.+?)(?<=\S)\1(?!\w)", r"\2", testo).strip()


def _estrai_spunti(testo_md):
    """Toglie dal testo gli spunti di conversazione di un personaggio:

        @spunti: 4-18 | Il carrettiere       (indagine-scena | nome)
        Il figlio di Berto.                   (promemoria, facoltativo)
        - Il suo lavoro
        - La visita
        @fine-spunti

    Come per @tempo il numero di scena è facoltativo e ignorato: il biglietto
    compare nella scena in corso. Altre direttive scritte dentro il blocco
    (es. @indizio) ne escono e finiscono subito dopo. Ritorna
    (testo_con_segnaposto, blocchi), con blocchi lista di {"indagine", "nome",
    "promemoria", "voci", "errore", "righe"}: con un errore (str) il blocco non
    si può mostrare alla giocatrice, e "righe" è il suo testo originale."""
    righe = testo_md.split("\n")
    righe_out, blocchi = [], []
    i = 0
    while i < len(righe):
        m = _RE_SPUNTI_INIZIO.match(righe[i])
        if not m:
            if not _RE_SPUNTI_FINE.match(righe[i]):
                righe_out.append(righe[i])
            i += 1
            continue
        fine, chiuso = _fine_blocco_spunti(righe, i + 1)
        corpo = righe[i + 1:fine - 1 if chiuso else fine]
        testa = _RE_SPUNTI_TESTA.match(m.group(1))
        promemoria, voci, direttive = [], [], []
        for riga in corpo:
            v = _RE_SPUNTI_VOCE.match(riga)
            if v:
                voci.append(v.group(1))
            elif _RE_SPUNTI_DIRETTIVA.match(riga):
                direttive += [riga, ""]
            elif riga.strip() and voci:
                voci[-1] += " " + riga.strip()  # voce scritta su più righe
            elif riga.strip():
                promemoria.append(riga.strip())
        righe_out += ["", f"@@spunti-{len(blocchi)}@@", "", *direttive]
        blocco = {
            "indagine": testa.group(1) if testa else None,
            "nome": _testo_piano(testa.group(2) if testa else m.group(1)),
            "promemoria": _testo_piano(" ".join(promemoria)),
            "voci": [t for t in map(_testo_piano, voci) if t],
            "righe": [r.strip() for r in righe[i:fine] if r.strip()],
        }
        blocco["errore"] = _errore_spunti(blocco, chiuso)
        blocchi.append(blocco)
        i = fine
    return "\n".join(righe_out), blocchi


def _errore_spunti(blocco, chiuso):
    """Perché un blocco @spunti non si può mostrare, o None se è a posto."""
    testi = [blocco["nome"], blocco["promemoria"], *blocco["voci"]]
    if blocco["indagine"] is None or not blocco["nome"]:
        return "la prima riga deve essere «@spunti: 4-18 | Nome»."
    if not chiuso:
        return "manca «@fine-spunti» dopo l'ultima voce."
    if any(_RE_IMG.search(t) for t in testi):
        return "il biglietto è solo testo, sposta l'immagine fuori dal blocco."
    if not blocco["voci"] and not blocco["promemoria"]:
        return "il blocco è vuoto, aggiungi un promemoria o almeno una voce."
    if len(blocco["voci"]) > SPUNTI_MAX_VOCI:
        return f"ci sono più di {SPUNTI_MAX_VOCI} voci."
    if any(len(t) > SPUNTI_MAX_TESTO for t in testi):
        return f"un testo supera i {SPUNTI_MAX_TESTO} caratteri."
    return None


_RE_SEGNAPOSTO_SPUNTI = re.compile(r"<p>\s*@@spunti-(\d+)@@\s*</p>|@@spunti-(\d+)@@")


def togli_spunti(testo_md):
    """Il copione senza i blocchi @spunti: è ciò che può leggere la giocatrice."""
    return re.sub(r"@@spunti-\d+@@", "", _estrai_spunti(testo_md)[0])


def _html_spunti(blocco):
    """Comandi del master per un blocco @spunti: mostrare e chiudere il
    biglietto, segnare le voci già chieste (il JS è in copioni_dettaglio.html).
    Le voci si accendono solo quando sono sullo schermo della giocatrice."""
    if blocco["errore"]:
        righe = "\n".join(str(escape(r)) for r in blocco["righe"])
        return ('<div class="copione-spunti copione-spunti--errore">'
                f'<p>Spunti da correggere: {escape(blocco["errore"])}</p><pre>{righe}</pre></div>')
    voci = "".join(
        f'<li><button type="button" class="copione-spunti__voce" data-voce="{escape(v)}" '
        f'aria-pressed="false" disabled>{escape(v)}</button></li>' for v in blocco["voci"])
    promemoria = (f'<p class="copione-spunti__promemoria">{escape(blocco["promemoria"])}</p>'
                  if blocco["promemoria"] else "")
    return (f'<div class="copione-spunti" data-indagine-id="{blocco["indagine"]}" '
            f'data-nome="{escape(blocco["nome"])}" data-promemoria="{escape(blocco["promemoria"])}">'
            f'<p class="copione-spunti__titolo">Spunti di conversazione</p>'
            f'<p class="copione-spunti__nome">{escape(blocco["nome"])}</p>{promemoria}'
            f'<ul class="copione-spunti__voci">{voci}</ul>'
            f'<div class="copione-spunti__comandi">'
            f'<button type="button" class="btn btn--compact" data-spunti="mostra">Mostra alla giocatrice</button>'
            f'<button type="button" class="btn btn--ghost btn--compact" data-spunti="chiudi" hidden>Chiudi</button>'
            f'<span class="copione-spunti__stato" role="status"></span></div></div>')


def _markdown_copione(testo_md, per_master, estensioni):
    """Un pezzo di copione in HTML. Gli spunti escono dal testo prima di ogni
    altra conversione e rientrano alla fine; nel copione pubblico spariscono."""
    testo, spunti = _estrai_spunti(testo_md)
    html = md_lib.markdown(_preprocessa(testo, per_master), extensions=estensioni)

    def rimetti(m):
        return _html_spunti(spunti[int(m.group(1) or m.group(2))]) if per_master else ""

    return _RE_SEGNAPOSTO_SPUNTI.sub(rimetti, html) if spunti else html


def _preprocessa(testo_md, per_master=True):
    """Immagini, Master/personaggi e tag @ prima della conversione markdown."""
    testo = _processa_tempo_tags(testo_md, per_master)
    testo = _processa_immagini(testo)
    testo = _proteggi_blocchi_master_e_personaggi(testo)
    testo = _processa_audio_tags(testo, per_master)
    testo = _processa_cue_tags(testo)
    testo = _processa_indizi_tags(testo)
    testo = _processa_scene_tags(testo)
    testo = _processa_esamina_tags(testo)
    testo = _processa_sipario_tags(testo)
    return testo


def renderizza_sessione(numero_sessione, sessioni=None, per_master=True):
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

    `sessioni` (facoltativo) è elenca_sessioni() già calcolato dal chiamante.
    Con per_master=False (copione pubblico) spariscono i comandi riservati
    al master, come i bottoni @tempo.
    """
    if sessioni is None:
        sessioni = elenca_sessioni()
    info = next((s for s in sessioni if s["numero"] == numero_sessione), None)
    if info is None:
        return None, None, None

    testo_unito = get_testo_sessione(numero_sessione)
    if not testo_unito.strip():
        return None, None, None

    testo_unito, blocchi_varianti = _estrai_varianti(testo_unito)

    # toc ci serve solo per assegnare id univoci agli heading (gestisce da
    # sola le collisioni, es. titoli duplicati -> id_1, id_2...), anche se
    # non possiamo fidarci della sua lista toc_tokens per il motivo sopra.
    html = _markdown_copione(testo_unito, per_master, ["nl2br", "toc"])

    # Le versioni alternative si renderizzano a parte e prendono il posto
    # del loro segnaposto (che markdown ha chiuso in un <p>)
    def renderizza_versione(testo):
        return _markdown_copione(testo, per_master, ["nl2br"])

    for i, blocco in enumerate(blocchi_varianti):
        html = html.replace(f"<p>{_segnaposto_varianti(i)}</p>",
                            _html_varianti(blocco, i, renderizza_versione, per_master), 1)

    heading_list = _estrai_h2_da_html(html)

    return info["titolo"], html, heading_list


def _estrai_h2_da_html(html):
    """Estrae {id, testo} di ogni <h2> dall'HTML già renderizzato.
    Salta gli H2 che contengono formattazione (* o **) per distinguerli
    dalle scene (h2 puliti)."""
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(html, "html.parser")
    risultato = []
    for h2 in soup.find_all("h2"):
        # Se contiene tag di formattazione, lo ignoriamo
        if h2.find(['strong', 'em', 'span']):
            continue
        # Gli H2 dentro una versione alternativa non sono scene
        if h2.find_parent(class_="copione-varianti"):
            continue
        risultato.append({
            "id": h2.get("id", ""),
            "testo": h2.get_text(strip=True),
        })
    return risultato