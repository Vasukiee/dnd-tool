"""Tracce YouTube: scarica l'audio in locale, lo analizza e scrive un file di
marcatori per traccia, da caricare nell'app in Audio → Marcatori → Importa.

Il DB viene solo letto (elenco delle tracce). L'audio scaricato serve soltanto
all'analisi e viene cancellato subito dopo; nel file finiscono solo nomi e tempi.

Uso:
  .venv/bin/python esporta.py                    # tutte le YouTube senza marcatori
  .venv/bin/python esporta.py --id 26 9          # solo alcune (anche se già compilate)
  .venv/bin/python esporta.py --senza-loop       # marcatori senza loop d'attesa
  .venv/bin/python esporta.py --rifai            # riscrive anche i file già prodotti
  .venv/bin/python esporta.py --tieni-audio      # non cancella l'audio scaricato
"""
import argparse
import json
import re
import subprocess
import tempfile
import unicodedata
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

from analisi import analizza, carica_config
from grafico import salva_png
from revisione import valida
from sorgenti import CACHE, _sorgente, file_youtube, marcatori_esistenti, tracce

OUT = Path(__file__).resolve().parent / "out" / "youtube"
FORMATO = "auresis-marcatori"
MAX_MARCATORI = 100  # limite dell'app


# ── logica pura (testata in test_esporta.py) ──────────────────────────────────

def finestra(durata, inizio, max_s):
    """Tratto da analizzare (da, a). Il video intero se non è troppo lungo; se no
    max_s secondi a partire da timestamp_inizio, dove l'app fa partire il brano."""
    if durata <= max_s:
        return 0.0, float(durata)
    da = float(inizio) if inizio < durata else 0.0
    return da, min(float(durata), da + max_s)


def in_tempo_video(candidati, scarto, inizio):
    """Riporta i candidati ai secondi del video (quelli che usa il player), toglie
    quelli prima del punto di partenza e rinumera i nomi di conseguenza."""
    out = []
    for c in candidati:
        tempo = round(c["tempo"] + scarto, 2)
        if tempo < inizio:
            continue
        loop_da = None if c["loop_da"] is None else round(c["loop_da"] + scarto, 2)
        if loop_da is not None and loop_da < inizio:
            loop_da = None
        out.append({**c, "tempo": tempo, "loop_da": loop_da})
    if len(out) > MAX_MARCATORI:
        out = sorted(out, key=lambda c: -c["confidenza"])[:MAX_MARCATORI]
    out.sort(key=lambda c: c["tempo"])
    conta = {}
    for c in out:
        m = re.fullmatch(r"(.+?) \d+( \(.+\))?", c["nome"])
        if m:
            conta[m[1]] = conta.get(m[1], 0) + 1
            c["nome"] = f"{m[1]} {conta[m[1]]}{m[2] or ''}"
    return out


def nome_file(traccia):
    base = unicodedata.normalize("NFKD", traccia["nome"]).encode("ascii", "ignore").decode().lower()
    return f'{traccia["id"]:02d}_{re.sub(r"[^a-z0-9]+", "-", base).strip("-") or "traccia"}.json'


# ── lavoro su una traccia ─────────────────────────────────────────────────────

def _durata(percorso):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                        "-of", "csv=p=0", str(percorso)], check=True, capture_output=True, text=True)
    return float(r.stdout.strip())


def esporta(t, cfg, senza_loop, tieni_audio):
    gia_in_cache = file_youtube(t).exists()
    audio = _sorgente(t)
    try:
        inizio = t["timestamp_inizio"] or 0
        durata = _durata(audio)
        da, a = finestra(durata, inizio, cfg["youtube"]["max_minuti"] * 60)
        with tempfile.TemporaryDirectory(dir=CACHE) as tmp:
            wav = Path(tmp) / "tratto.wav"
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", str(da), "-t", str(a - da),
                            "-i", str(audio), "-ac", "1", "-ar", str(cfg["audio"]["sr"]), str(wav)],
                           check=True)
            r = analizza(wav, cfg, loop_youtube_da=max(0.0, inizio - da))
    finally:
        if not (gia_in_cache or tieni_audio):
            audio.unlink(missing_ok=True)

    r["candidati"] = in_tempo_video(r["candidati"], da, inizio)
    if senza_loop:
        for c in r["candidati"]:
            c["loop_da"] = None
    marcatori = valida(r["candidati"])
    r["_curve"]["t"] = r["_curve"]["t"] + da
    r["_curve"]["t_nov"] = r["_curve"]["t_nov"] + da
    percorso = OUT / nome_file(t)
    salva_png(r, f'{t["id"]} {t["nome"]} — ~{r["bpm"]} bpm', percorso.with_suffix(".png"))
    percorso.write_text(json.dumps({
        "formato": FORMATO, "versione": 1, "traccia": t["nome"], "youtube_id": t["youtube_id"],
        "durata": round(durata, 1), "analizzato": [round(da, 1), round(a, 1)],
        "marcatori": marcatori,
    }, ensure_ascii=False, indent=1))
    loop = sum(m["loop_da"] is not None for m in marcatori)
    parziale = "" if a - da >= durata - 1 else f", analizzati solo {da / 60:.0f}–{a / 60:.0f} min di {durata / 60:.0f}"
    return f'{len(marcatori)} marcatori, {loop} con loop{parziale} → {percorso.name}'


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--id", type=int, nargs="*")
    ap.add_argument("--senza-loop", action="store_true")
    ap.add_argument("--rifai", action="store_true")
    ap.add_argument("--tieni-audio", action="store_true")
    ap.add_argument("--processi", type=int, default=3)
    a = ap.parse_args()
    cfg = carica_config()
    OUT.mkdir(parents=True, exist_ok=True)
    CACHE.mkdir(exist_ok=True)

    lavori = []
    for t in tracce(a.id):
        if t["tipo_sorgente"] != "youtube":
            if a.id:
                print(f'[{t["id"]}] {t["nome"]}: non è una traccia YouTube, usa batch.py')
        elif marcatori_esistenti(t) and not a.id:
            print(f'[{t["id"]}] {t["nome"]}: ha già i marcatori, salto')
        elif (OUT / nome_file(t)).exists() and not a.rifai:
            print(f'[{t["id"]}] {t["nome"]}: file già pronto (usa --rifai per rifarlo)')
        else:
            lavori.append(t)

    with ProcessPoolExecutor(max_workers=max(1, a.processi)) as pool:
        futuri = {pool.submit(esporta, t, cfg, a.senza_loop, a.tieni_audio): t for t in lavori}
        for f in as_completed(futuri):
            t = futuri[f]
            try:
                print(f'[{t["id"]}] {t["nome"]}: {f.result()}', flush=True)
            except Exception as e:  # una traccia rotta non ferma le altre
                print(f'[{t["id"]}] {t["nome"]}: errore ({type(e).__name__}: {e})', flush=True)


if __name__ == "__main__":
    main()
