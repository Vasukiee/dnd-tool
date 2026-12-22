"""Revisione dei candidati in marcatori_auto e copia in marcatori.

  .venv/bin/python revisione.py          # elenco delle tracce con candidati
  .venv/bin/python revisione.py 14       # revisione interattiva della traccia 14

Le modifiche restano in memoria finché non usi `w` (salva lo stato della revisione
in marcatori_auto) o `copia` (scrive gli accettati in marcatori, solo se è vuoto).
"""
import json
import shlex
import subprocess
import sys
from pathlib import Path

from sorgenti import connessione, marcatori_esistenti, percorso_audio

OUT = Path(__file__).resolve().parent / "out"

AIUTO = """Comandi (n = numero del candidato, anche più di uno: a 1 3 5, oppure a tutti):
  a n...           accetta              s n...       scarta          r n...   torna da decidere
  t n secondi      ritocca il tempo     l n secondi  imposta loop_da (l n - per toglierlo)
  n n nuovo nome   rinomina             + nome secondi [loop_da]     aggiungi un marcatore a mano
  ascolta n [s]    ascolta da qualche secondo prima (default 4)
  png              apre il grafico      v            rivedi la tabella
  w                salva la revisione in marcatori_auto
  copia            scrive gli accettati in marcatori (solo se vuoto, chiede conferma)
  q                esci                 ?            questo aiuto"""


# ── logica pura (testata in test_revisione.py) ────────────────────────────────

def valida(marcatori):
    """Stesse regole di _valida_marcatori in Auresis/app.py. Ritorna la lista pulita
    ordinata per tempo o solleva ValueError."""
    if not isinstance(marcatori, list) or len(marcatori) > 100:
        raise ValueError("Lista marcatori non valida (massimo 100).")
    puliti, nomi = [], set()
    for m in marcatori:
        nome = str(m.get("nome") or "").strip()[:60]
        if not nome:
            raise ValueError("Ogni marcatore ha bisogno di un nome.")
        if nome.lower() in nomi:
            raise ValueError(f"Il nome '{nome}' è usato due volte: @cue non saprebbe quale scegliere.")
        nomi.add(nome.lower())
        try:
            tempo = round(float(m.get("tempo")), 3)
            loop_da = m.get("loop_da")
            loop_da = None if loop_da in (None, "") else round(float(loop_da), 3)
        except (TypeError, ValueError):
            raise ValueError(f"Tempi non validi per '{nome}'.")
        if not (0 <= tempo <= 6 * 3600):
            raise ValueError(f"Tempo fuori dal brano per '{nome}'.")
        if loop_da is not None and not (0 <= loop_da <= tempo - 0.1):
            raise ValueError(f"Per '{nome}' l'inizio del loop deve stare prima del marcatore.")
        puliti.append({"nome": nome, "tempo": tempo, "loop_da": loop_da})
    return sorted(puliti, key=lambda m: m["tempo"])


def accettati(candidati):
    return [{"nome": c["nome"], "tempo": c["tempo"], "loop_da": c.get("loop_da")}
            for c in candidati if c.get("stato") == "accettato"]


def _indici(arg, candidati):
    if arg == ["tutti"]:
        return list(range(len(candidati)))
    out = []
    for a in arg:
        i = int(a) - 1
        if not 0 <= i < len(candidati):
            raise ValueError(f"Non c'è il candidato {a}.")
        out.append(i)
    if not out:
        raise ValueError("Quale candidato?")
    return out


def _secondi(testo):
    """Accetta 88.5, 88,5 o 1:28.5."""
    testo = testo.replace(",", ".")
    tot = 0.0
    for parte in testo.split(":"):
        tot = tot * 60 + float(parte)
    return round(tot, 3)


def applica(candidati, comando):
    """Applica un comando di modifica. Ritorna un messaggio; solleva ValueError."""
    parti = shlex.split(comando)
    if not parti:
        return ""
    cmd, arg = parti[0], parti[1:]
    if cmd in ("a", "s", "r"):
        stato = {"a": "accettato", "s": "scartato", "r": None}[cmd]
        idx = _indici(arg, candidati)
        for i in idx:
            candidati[i]["stato"] = stato
        return f"{len(idx)} {'da decidere' if stato is None else stato[:-1] + 'i'}"
    if cmd == "t":
        i = _indici(arg[:1], candidati)[0]
        candidati[i]["tempo"] = _secondi(arg[1])
        candidati[i]["ritoccato"] = True
        return f'{candidati[i]["nome"]} → {candidati[i]["tempo"]}'
    if cmd == "l":
        i = _indici(arg[:1], candidati)[0]
        candidati[i]["loop_da"] = None if arg[1] == "-" else _secondi(arg[1])
        candidati[i]["ritoccato"] = True
        return f'{candidati[i]["nome"]}: loop_da {candidati[i]["loop_da"]}'
    if cmd == "n":
        i = _indici(arg[:1], candidati)[0]
        nome = " ".join(arg[1:]).strip()[:60]
        if not nome:
            raise ValueError("Manca il nuovo nome.")
        candidati[i]["nome"] = nome
        return f"rinominato in {nome}"
    if cmd == "+":
        if len(arg) < 2:
            raise ValueError('Uso: + "nome" secondi [loop_da]')
        nuovo = {"nome": arg[0][:60], "tipo": "manuale", "tempo": _secondi(arg[1]),
                 "loop_da": _secondi(arg[2]) if len(arg) > 2 else None,
                 "confidenza": 1.0, "stato": "accettato"}
        candidati.append(nuovo)
        candidati.sort(key=lambda c: c["tempo"])
        return f'aggiunto {nuovo["nome"]} a {nuovo["tempo"]}'
    raise ValueError(f"Comando sconosciuto: {cmd} (? per l'aiuto)")


# ── DB ────────────────────────────────────────────────────────────────────────

def _carica(tid):
    conn = connessione()
    cur = conn.cursor()
    cur.execute("SELECT id, nome, tipo_sorgente, youtube_id, timestamp_inizio, file_path, "
                "marcatori, marcatori_auto FROM tracce_audio WHERE id = %s", (tid,))
    r = cur.fetchone()
    conn.close()
    if not r:
        raise SystemExit(f"Nessuna traccia {tid}.")
    t = dict(zip(["id", "nome", "tipo_sorgente", "youtube_id", "timestamp_inizio",
                  "file_path", "marcatori", "marcatori_auto"], r))
    if not t["marcatori_auto"]:
        raise SystemExit(f"La traccia {tid} non ha candidati: lancia prima batch.py --id {tid} --apply.")
    return t


def _scrivi_auto(tid, dati):
    conn = connessione()
    cur = conn.cursor()
    cur.execute("UPDATE tracce_audio SET marcatori_auto = %s::jsonb WHERE id = %s",
                (json.dumps(dati, ensure_ascii=False), tid))
    conn.commit()
    conn.close()


def _scrivi_marcatori(tid, marcatori):
    """Scrive solo se marcatori è ancora vuoto: mai sovrascrivere quelli esistenti."""
    conn = connessione()
    cur = conn.cursor()
    cur.execute("UPDATE tracce_audio SET marcatori = %s WHERE id = %s "
                "AND (marcatori IS NULL OR marcatori IN ('', '[]'))",
                (json.dumps(marcatori, ensure_ascii=False), tid))
    n = cur.rowcount
    conn.commit()
    conn.close()
    return n


def elenco():
    conn = connessione()
    cur = conn.cursor()
    cur.execute("SELECT id, nome, marcatori, marcatori_auto FROM tracce_audio "
                "WHERE marcatori_auto IS NOT NULL ORDER BY id")
    righe = cur.fetchall()
    conn.close()
    if not righe:
        print("Nessuna traccia con candidati.")
    for tid, nome, marc, auto in righe:
        c = auto.get("candidati", [])
        acc = sum(1 for x in c if x.get("stato") == "accettato")
        dec = sum(1 for x in c if x.get("stato") is None)
        pieni = "marcatori già compilati" if marcatori_esistenti({"marcatori": marc}) else "marcatori vuoti"
        print(f"[{tid}] {nome}: {len(c)} candidati, {acc} accettati, {dec} da decidere — {pieni}")


# ── interfaccia ───────────────────────────────────────────────────────────────

def _fmt(s):
    return "" if s is None else f"{int(s // 60)}:{s % 60:04.1f}"


def tabella(candidati):
    segno = {"accettato": "✔", "scartato": "✘", None: "·"}
    print(f"{'':>3}  {'':1} {'tempo':>7}  {'loop_da':>7}  {'conf':>4}  {'tipo':<20} nome")
    for i, c in enumerate(candidati, 1):
        rit = "*" if c.get("ritoccato") else " "
        print(f"{i:>3}  {segno[c.get('stato')]} {_fmt(c['tempo']):>7}{rit} {_fmt(c.get('loop_da')):>7}  "
              f"{c.get('confidenza', 0):>4.2f}  {c.get('tipo', ''):<20} {c['nome']}")


def _ascolta(traccia, tempo, prima):
    wav = percorso_audio(traccia)
    subprocess.run(["ffplay", "-hide_banner", "-loglevel", "error", "-nodisp", "-autoexit",
                    "-ss", str(max(0.0, tempo - prima)), "-t", str(prima + 4), str(wav)])


def interattiva(tid):
    t = _carica(tid)
    dati = t["marcatori_auto"]
    candidati = dati["candidati"]
    esistenti = marcatori_esistenti(t)
    print(f'[{tid}] {t["nome"]} — {dati.get("durata")} s, ~{dati.get("bpm")} bpm, '
          f'generati {dati.get("generato_il", "?")[:16]}')
    if esistenti:
        print(f"Attenzione: la traccia ha già {len(esistenti)} marcatori; `copia` non li toccherà.")
    tabella(candidati)
    modificato = False
    while True:
        try:
            riga = input("revisione> ").strip()
        except EOFError:
            if modificato:
                print("\nfine input: modifiche non salvate")
            return
        try:
            if not riga:
                continue
            cmd = riga.split()[0]
            if cmd == "?":
                print(AIUTO)
            elif cmd == "v":
                tabella(candidati)
            elif cmd == "png":
                png = OUT / f"{tid}.png"
                if png.exists():
                    subprocess.Popen(["xdg-open", str(png)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                else:
                    print(f"Nessun grafico: lancia batch.py --id {tid}")
            elif cmd == "ascolta":
                p = riga.split()
                i = _indici(p[1:2], candidati)[0]
                _ascolta(t, candidati[i]["tempo"], float(p[2]) if len(p) > 2 else 4.0)
            elif cmd == "w":
                _scrivi_auto(tid, dati)
                modificato = False
                print("revisione salvata in marcatori_auto")
            elif cmd == "copia":
                if esistenti:
                    print("La traccia ha già dei marcatori: non li sovrascrivo.")
                    continue
                lista = valida(accettati(candidati))
                if not lista:
                    print("Nessun candidato accettato.")
                    continue
                for m in lista:
                    print(f'  {_fmt(m["tempo"]):>7}  {_fmt(m["loop_da"]):>7}  {m["nome"]}')
                if input(f"Scrivo questi {len(lista)} marcatori in marcatori? [s/N] ").strip().lower() != "s":
                    print("annullato")
                    continue
                if _scrivi_marcatori(tid, lista):
                    _scrivi_auto(tid, dati)
                    modificato = False
                    esistenti = lista
                    print("fatto: ora li vedi in Audio → Marcatori")
                else:
                    print("Non scritto: nel frattempo la traccia ha ricevuto dei marcatori.")
            elif cmd == "q":
                if modificato and input("Modifiche non salvate: esco lo stesso? [s/N] ").strip().lower() != "s":
                    continue
                return
            else:
                print(applica(candidati, riga))
                modificato = True
                if cmd in ("t", "+", "n"):
                    tabella(candidati)
        except (ValueError, IndexError) as e:
            print(f"  ! {e}" if str(e) else "  ! argomenti mancanti (? per l'aiuto)")


def main():
    if len(sys.argv) < 2:
        elenco()
    else:
        interattiva(int(sys.argv[1]))


if __name__ == "__main__":
    main()
