"""Aggiunge un'indagine dimostrativa, con due scene e una partita pronta.

    python crea_demo.py

Non tocca le altre indagini. Per toglierla basta eliminarla dalla pagina Indagini.
Con --rifai elimina la demo che c'è già, partite comprese, e la ricrea da capo.
"""
import os
import sys

import db
import indagini_db as idb
import indagini_scene_db as sdb

TITOLO = "DEMO — Il brindisi di mezzanotte"
CARTELLA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "demo")
LARGHEZZA, ALTEZZA = 1920, 1080

# nome: (tipo, titolo, testo, x, y)
NODI = {
    "calice": ("prova", "Il calice", "Un fondo di vino e un odore amaro, come di foglie pestate.", 0, 0),
    "orologio": ("prova", "La pendola ferma", "Le lancette segnano le undici e venti. Qualcuno l'ha urtata, "
                 "o l'ha fermata apposta.", 0, 200),
    "lettera": ("prova", "La lettera bruciacchiata",
                "«…stanotte, nella serra. Dopo sarà tutto nostro. E.»", 0, 400),
    "oleandro": ("prova", "L'oleandro", "Bellissimo e velenoso. Mancano alcuni rami, tagliati di fresco.", 0, 600),
    "guanti": ("prova", "I guanti da giardino", "Troppo piccoli per le mani di Tobia, il giardiniere. "
               "Sulle dita c'è linfa rosata.", 0, 800),
    "fiala": ("prova", "La fiala", "Vuota. L'etichetta è della farmacia del dottor Morandi, "
              "il medico di famiglia.", 330, 1000),
    "spilla": ("prova", "La spilla d'argento", "Un'ametista viola. La baronessa la portava al brindisi.", 1050, 1000),
    "cassetto": ("azione", "Forzano il cassetto", "Il cassetto cede e dentro c'è la fiala. "
                 "Se fanno troppo rumore, qualcuno potrebbe arrivare.", 0, 1000),
    "cenere": ("azione", "La lettera è cenere", "Avviene da sola se nello studio passano troppe azioni "
               "senza che nessuno la raccolga.", 0, 1200),
    "tobia_via": ("azione", "Tobia va a dormire", "Avviene da sola se nella serra passano troppe azioni. "
                  "Non si può più interrogare.", 690, 1200),
    "accusa": ("azione", "Accusano il giardiniere", "Tobia si chiude nel silenzio e se ne va. "
               "La spilla, che solo lui aveva visto cadere, non si troverà più.", 330, 1200),
    "alba": ("azione", "Arriva l'alba", "Avviene da sola quando finiscono i tentativi: gli ospiti ripartono "
             "e le prove spariscono con loro.", 1050, 1200),

    "morto": ("quesito", "Il barone è morto", "Un brindisi, un calice rovesciato, nessuna ferita. "
              "Cosa lo ha ucciso?", 330, 420),
    # Se il veleno viene dalla serra…
    "tobia": ("quesito", "Tobia, il giardiniere", "«Ho chiuso la serra alle undici. Dentro non c'era nessuno.»", 690, 0),
    "elena_serra": ("quesito", "Elena, la baronessa", "«Non ho mai lasciato il salone. Chiedete a chiunque.»", 690, 220),
    "chi_serra": ("quesito", "Chi ha colto l'oleandro?", "Qualcuno mente sull'ora, o su dove si trovava.", 1050, 220),
    # …oppure dalla fiala
    "morandi": ("quesito", "Il dottor Morandi", "«Quella fiala mi è stata rubata settimane fa.»", 690, 560),
    "elena_fiala": ("quesito", "Elena, la baronessa", "«Ero felice. Il mio matrimonio era perfetto.»", 690, 780),
    "chi_fiala": ("quesito", "Chi ha usato la fiala?", "Un movente c'è. Manca il nome di chi ha versato.", 1050, 780),

    "fine_tobia": ("esito", "Il giardiniere Tobia", "Lo portano via all'alba, e lui continua a scuotere la testa. "
                   "Dalla carrozza la baronessa saluta. Porta i guanti nuovi.", 1410, 100),
    "fine_elena": ("esito", "La baronessa Elena", "Confessa senza abbassare lo sguardo. Ma chi le ha insegnato "
                   "la dose giusta? Quella domanda resta senza risposta.", 1410, 320),
    "fine_medico": ("esito", "Il dottor Morandi", "Il medico crolla e confessa di avere preparato il veleno. "
                    "Non dice per chi. Elena, in lutto, eredita tutto.", 1410, 660),
    "fine_vera": ("esito", "Elena e il dottore", "Lui ha preparato la dose, lei l'ha versata. Quando la spilla "
                  "cade sul tavolo, si guardano un istante di troppo. È finita.", 1410, 880),
    "fine_vuota": ("esito", "Nessun colpevole", "Le carrozze ripartono una dopo l'altra. Sul registro resta "
                   "scritto: morte naturale.", 1410, 1200),
}
SOLUZIONI = ("fine_tobia", "fine_elena", "fine_medico", "fine_vera", "fine_vuota")
SPAZI = {"tobia": 1, "elena_serra": 1, "morandi": 1, "elena_fiala": 1}    # gli altri quesiti ne hanno due
# quesito: (tentativi, cosa succede quando finiscono)
TENTATIVI = {
    "morto": (3, "alba"), "chi_serra": (3, "alba"), "chi_fiala": (3, "alba"),
    "elena_serra": (2, "alba"), "elena_fiala": (2, "alba"), "tobia": (2, None), "morandi": (2, None),
}

# (quesito, prove, deduzione, cosa apre). Due testimonianze per strada: una non
# porta da nessuna parte, l'altra apre il quesito finale e fa trovare la spilla.
COMBINAZIONI = [
    ("morto", ["calice", "oleandro"], "Veleno d'oleandro, sciolto nel vino. Viene dalla serra di casa, "
     "e in due hanno qualcosa da dire.", ["tobia", "elena_serra"]),
    ("morto", ["calice", "fiala"], "Il veleno era nella fiala: qualcuno lo ha preparato con cura. "
     "In due hanno qualcosa da dire.", ["morandi", "elena_fiala"]),

    ("tobia", ["orologio"], "La pendola si è fermata alle undici e venti. L'ora di Tobia torna, "
     "ma non dice chi è entrato dopo di lui.", []),
    ("elena_serra", ["guanti"], "Mani piccole, linfa fresca sulle dita. Una donna è stata nella serra, "
     "e ha perso qualcosa tra i vasi.", ["chi_serra", "spilla"]),
    ("chi_serra", ["orologio", "oleandro"], "Alle undici e venti solo Tobia aveva le chiavi della serra. "
     "Sembra tutto chiaro.", ["fine_tobia"]),
    ("chi_serra", ["guanti", "spilla"], "I guanti e la spilla sono della stessa persona.", ["fine_elena"]),

    ("morandi", ["calice"], "Nel calice c'è una dose esatta, da medico. Ma se la fiala è stata rubata, "
     "chiunque poteva seguire l'etichetta.", []),
    ("elena_fiala", ["lettera"], "«Dopo sarà tutto nostro.» Elena aspettava qualcuno, quella notte, "
     "e ha perso qualcosa tra i vasi.", ["chi_fiala", "spilla"]),
    ("elena_fiala", ["guanti"], "Mani piccole, linfa fresca sulle dita. Elena non era nel salone, "
     "e ha perso qualcosa tra i vasi.", ["chi_fiala", "spilla"]),
    ("chi_fiala", ["fiala", "lettera"], "La fiala viene dal medico, e la lettera parla di un complice.",
     ["fine_medico"]),
    ("chi_fiala", ["fiala", "spilla"], "La fiala è del dottore. La spilla è di Elena. Erano in due.", ["fine_vera"]),
]
# quesito: dopo quante azioni si chiude da quando è aperto (il dottore ha una carrozza che lo aspetta)
SCADENZE = {"morandi": 4}
COLLEGAMENTI = [
    ("cassetto", "apre", "fiala"), ("tobia_via", "blocca", "tobia"),
    ("accusa", "blocca", "tobia"), ("accusa", "blocca", "spilla"), ("alba", "apre", "fine_vuota"),
]

# (immagine, centro x, centro y, larghezza, altezza in pixel su 1920x1080, nome, descrizione,
#  altri campi, esami). Un esame è (cosa devono chiedere, nota, risultato, cosa ottengono).
# Quasi ogni oggetto ha anche un posto sbagliato in cui guardare.
SCENE = [
    ("Lo studio del barone", "studio.jpg", [
        ("orologio.png", 240, 545, 215, 678, "La pendola", "Alta quanto un uomo, di noce scuro. Non fa rumore.", {}, [
            ("Guardano l'ora, o si chiedono perché è ferma", "", "Il quadrante segna le undici e venti. "
             "Il pendolo è storto: l'ha fermato un urto.", "orologio"),
            ("Aprono la cassa o cercano nel meccanismo", "", "Polvere, e la chiave per la carica. Nient'altro.", None),
        ]),
        ("cassetto.png", 1140, 866, 200, 176, "Il cassetto", "È l'unico della scrivania con la serratura.", {}, [
            ("Lo forzano o lo scassinano", "Destrezza (arnesi da scasso) CD 14, o Forza CD 16",
             "La serratura cede. Qualcosa rotola sul fondo.", "cassetto"),
            ("Provano ad aprirlo e basta", "", "Chiuso a chiave.", None),
        ]),
        ("fiala.png", 1165, 590, 62, 108, "Una fiala", "Piccola, di vetro verde.",
         {"compare": "disponibile", "dopo": "sparisce"}, [
             ("Leggono l'etichetta", "", "«Farmacia Morandi». È vuota, ma il tappo odora di amaro.", "fiala"),
         ]),
        ("candelabro.png", 590, 545, 160, 222, "Il candelabro", "Tre candele, accese da poco.", {}, [
            ("Confrontano quanto sono consumate le candele", "Indagare CD 12",
             "Sono state cambiate dopo la mezzanotte. Qualcuno è tornato qui.", None),
        ]),
        ("calice.png", 850, 575, 96, 144, "Un calice", "Vino rosso, bevuto a metà.", {}, [
            ("Annusano o assaggiano il vino", "Medicina o Natura CD 13. Chi assaggia: tiro salvezza su Costituzione",
             "Sotto l'odore del vino ce n'è un altro, amaro.", "calice"),
            ("Cercano impronte sul vetro", "", "Solo quelle del barone.", None),
        ]),
        ("lettera.png", 1440, 905, 150, 110, "Carta bruciata", "Un foglio caduto fuori dal camino.",
         {"rotazione": -12, "dopo": "sparisce", "scadenza": 4, "scadenza_id": "cenere"}, [
             ("La raccolgono e la leggono", "", "Metà è cenere. L'altra metà si legge ancora.", "lettera"),
         ]),
    ]),
    ("La serra", "serra.jpg", [
        ("oleandro.png", 640, 640, 390, 520, "Una pianta fiorita", "Fiori rosa, foglie lunghe e lucide.", {}, [
            ("Chiedono che pianta è, o se è velenosa", "Natura CD 12", "Oleandro. Ogni sua parte è veleno.", "oleandro"),
            ("Guardano i rami da vicino", "", "Alcuni sono stati tagliati di netto, e la linfa è fresca. "
             "Che pianta sarà?", None),
            ("Scavano nel vaso", "", "Terra umida e radici.", None),
        ]),
        ("guanti.png", 1200, 652, 170, 125, "Un paio di guanti", "Di tela, appoggiati sul banco.", {"dopo": "sparisce"}, [
            ("Li provano, li misurano o guardano le dita", "", "Sono piccoli. Sulle dita c'è una macchia rosata.",
             "guanti"),
            ("Ci guardano dentro", "", "Vuoti.", None),
        ]),
        ("spilla.png", 850, 960, 90, 66, "Qualcosa che luccica", "Tra le piastrelle, vicino a un vaso.",
         {"compare": "disponibile", "dopo": "sparisce"}, [
             ("La raccolgono", "", "", "spilla"),
         ]),
        ("giardiniere.png", 1770, 740, 268, 600, "Il giardiniere", "Tobia. Si tormenta il cappello e non dice nulla.",
         {"scadenza": 7, "scadenza_id": "tobia_via"}, [
            ("Lo accusano", "", "«Io? Dopo trent'anni?» Posa il rastrello e se ne va.", "accusa"),
            ("Gli chiedono cosa ha visto", "Persuasione CD 13",
             "«Qualcuno è entrato, dopo di me. Ha perso qualcosa, tra i vasi. Non ho visto chi.»", None),
        ]),
    ]),
]
IMMAGINI_NODI = {
    **{n: n + ".png" for n in ("calice", "orologio", "lettera", "oleandro", "guanti", "fiala", "spilla")},
    "morto": "caso.jpg", "fine_tobia": "finale_tobia.jpg", "fine_elena": "finale_elena.jpg",
    "fine_medico": "finale_medico.jpg", "fine_vera": "finale_vera.jpg",
}


def _leggi(nome):
    with open(os.path.join(CARTELLA, nome), "rb") as f:
        return f.read()


def _immagini_mancanti():
    servono = set(IMMAGINI_NODI.values())
    for _, sfondo, oggetti in SCENE:
        servono |= {sfondo, *(o[0] for o in oggetti)}
    return sorted(n for n in servono if not os.path.isfile(os.path.join(CARTELLA, n)))


def crea_demo():
    """Crea la demo e ne ritorna l'id. Se qualcosa va storto non lascia nulla."""
    indagine = idb.crea_indagine(TITOLO, "Il barone è morto durante il brindisi. Due scene, cinque finali: "
                                         "solo uno racconta tutta la verità.")
    try:
        _riempi(indagine)
    except BaseException:
        idb.elimina_indagine(indagine)
        raise
    return indagine


def _riempi(indagine):
    id_ = {}
    for nome, (tipo, titolo, testo, x, y) in NODI.items():
        id_[nome] = idb.crea_nodo(indagine, tipo, titolo, x, y)
        idb.aggiorna_nodo(id_[nome], testo=testo)
    for nome, file in IMMAGINI_NODI.items():
        idb.imposta_immagine_nodo(id_[nome], _leggi(file))
    for nome in SOLUZIONI:
        idb.aggiorna_nodo(id_[nome], esito_tipo="soluzione")
    for nome, spazi in SPAZI.items():
        idb.aggiorna_nodo(id_[nome], spazi=spazi)
    for nome, (tentativi, conseguenza) in TENTATIVI.items():
        idb.aggiorna_nodo(id_[nome], tentativi=tentativi, fallimento_id=id_[conseguenza] if conseguenza else None)
    for nome, scadenza in SCADENZE.items():
        idb.aggiorna_nodo(id_[nome], scadenza=scadenza)
    idb.aggiorna_nodo(id_["cenere"], segreta=True)

    for quesito, prove, testo, apre in COMBINAZIONI:
        combinazione = idb.crea_combinazione(id_[quesito])
        idb.aggiorna_combinazione(combinazione, testo=testo, prove=[id_[p] for p in prove])
        for nodo in apre:
            idb.collega(indagine, id_[nodo], "apre", da_combinazione=combinazione)
    for da, tipo, a in COLLEGAMENTI:
        idb.collega(indagine, id_[a], tipo, da_nodo=id_[da])

    for nome, sfondo, oggetti in SCENE:
        scena = sdb.crea_scena(indagine, nome)
        sdb.imposta_sfondo(scena, _leggi(sfondo))
        for immagine, x, y, w, h, titolo, vista, campi, esami in oggetti:
            oggetto = sdb.crea_oggetto(scena, _leggi(immagine), x / LARGHEZZA, y / ALTEZZA, w / LARGHEZZA, h / ALTEZZA)
            if "scadenza_id" in campi:
                campi = {**campi, "scadenza_id": id_[campi["scadenza_id"]]}
            sdb.aggiorna_oggetto(oggetto, nome=titolo, descrizione=vista, **campi)
            for richiesta, nota, risultato, nodo in esami:
                sdb.aggiorna_esame(sdb.crea_esame(oggetto), richiesta=richiesta, nota=nota, risultato=risultato,
                                   nodo_id=id_[nodo] if nodo else None)

    # Se c'è già una partita in live, resta quella
    in_live = idb.get_partita_attiva()
    idb.crea_partita(indagine, "Gruppo di prova")
    if in_live is not None:
        idb.attiva_partita(in_live)


def _rimasta_a_meta(indagine):
    grafo = idb.get_grafo(indagine["id"])
    return not (grafo["combinazioni"] or grafo["collegamenti"] or indagine["partite"]
                or sdb.get_scene(indagine["id"]))


def installa(rifai=False):
    """Aggiunge la demo se non c'è, o la ricrea. Ritorna True se l'ha creata."""
    mancanti = _immagini_mancanti()
    if mancanti:
        print(f"Mancano dei file nella cartella {CARTELLA}:")
        print("  " + ", ".join(mancanti))
        print("Non ho creato nulla. Estrai di nuovo lo zip, cartelle comprese, e riprova.")
        return False
    for indagine in idb.elenca_indagini():
        if indagine["titolo"] != TITOLO:
            continue
        if not rifai and not _rimasta_a_meta(indagine):
            print("La demo c'è già. Per rifarla da capo: python crea_demo.py --rifai")
            return False
        idb.elimina_indagine(indagine["id"])
        print("Ho tolto la demo precedente.")
    crea_demo()
    print(f"Fatto: apri la pagina Indagini e cerca «{TITOLO}».")
    return True


if __name__ == "__main__":
    db.applica_schema()
    installa(rifai="--rifai" in sys.argv[1:])
