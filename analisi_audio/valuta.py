"""Valutatore: confronta i candidati con la verità a mano sulle tracce di prova.
Non scrive nulla nel DB. Uso: .venv/bin/python valuta.py [--config altro.toml]"""
import argparse
import json
from pathlib import Path

from analisi import analizza, carica_config
from grafico import salva_png
from sorgenti import marcatori_esistenti, percorso_audio, tracce

OUT = Path(__file__).resolve().parent / "out"

# 27: dal DB. 26: indicazioni a voce (secondi dall'inizio del video).
VERITA_26 = [
    {"nome": "Piano tranquillo", "tempo": 82.0, "loop_da": None},
    {"nome": "Silenzio", "tempo": 119.0, "loop_da": None},
    {"nome": "Rientro forte", "tempo": 124.0, "loop_da": None},
]


def confronta(candidati, verita, tol):
    usati, righe = set(), []
    for v in verita:
        vicini = [(abs(c["tempo"] - v["tempo"]), i) for i, c in enumerate(candidati)
                  if i not in usati and abs(c["tempo"] - v["tempo"]) <= tol]
        if vicini:
            d, i = min(vicini)
            usati.add(i)
            c = candidati[i]
            dl = None
            if v.get("loop_da") is not None:
                dl = None if c["loop_da"] is None else round(c["loop_da"] - v["loop_da"], 1)
            righe.append((v, c, round(c["tempo"] - v["tempo"], 2), dl))
        else:
            righe.append((v, None, None, None))
    trovati = sum(1 for r in righe if r[1])
    fp = [c for i, c in enumerate(candidati) if i not in usati]
    return righe, trovati, fp


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config")
    ap.add_argument("--dettagli", action="store_true")
    a = ap.parse_args()
    cfg = carica_config(a.config) if a.config else carica_config()
    tol = cfg["valutazione"]["tolleranza_s"]
    OUT.mkdir(exist_ok=True)
    tot_v = tot_t = tot_fp = 0
    for tr in tracce([26, 27]):
        verita = marcatori_esistenti(tr) if tr["id"] == 27 else VERITA_26
        r = analizza(percorso_audio(tr, cfg["audio"]["sr"]), cfg)
        righe, trovati, fp = confronta(r["candidati"], verita, tol)
        tot_v, tot_t, tot_fp = tot_v + len(verita), tot_t + trovati, tot_fp + len(fp)
        salva_png(r, f'{tr["id"]} {tr["nome"]} — {r["durata"]} s, ~{r["bpm"]} bpm',
                  OUT / f'{tr["id"]}.png', verita)
        (OUT / f'{tr["id"]}.json').write_text(json.dumps(r["candidati"], ensure_ascii=False, indent=1))
        print(f'[{tr["id"]}] richiamo {trovati}/{len(verita)}, falsi positivi {len(fp)}/{len(r["candidati"])}')
        for v, c, d, dl in righe:
            if c:
                extra = f", loop_da {dl:+}" if dl is not None else (", loop_da mancante" if v.get("loop_da") is not None else "")
                print(f'   ok  {v["nome"]} {v["tempo"]} <- {c["nome"]} {c["tempo"]} ({d:+}{extra})')
            else:
                print(f'   --  {v["nome"]} {v["tempo"]} non trovato')
        if a.dettagli:
            print("   fp: " + ", ".join(f'{c["nome"]} {c["tempo"]}' for c in fp))
    print(f"TOTALE richiamo {tot_t}/{tot_v}, falsi positivi {tot_fp}")


if __name__ == "__main__":
    main()
