"""Batch: analizza le tracce di tipo file con `marcatori` vuoto e propone candidati.
Di default è un dry-run (PNG e JSON in out/, nessuna scrittura). Con --apply
salva i candidati in tracce_audio.marcatori_auto; `marcatori` non viene mai toccato.

Uso:
  .venv/bin/python batch.py                 # dry-run su tutte le tracce da fare
  .venv/bin/python batch.py --id 14         # solo alcune
  .venv/bin/python batch.py --apply         # scrive marcatori_auto
  .venv/bin/python batch.py --rifai         # rianalizza anche chi ha già marcatori_auto
"""
import argparse
import datetime
import json
from pathlib import Path

from analisi import analizza, carica_config
from grafico import salva_png
from sorgenti import connessione, marcatori_esistenti, percorso_audio

OUT = Path(__file__).resolve().parent / "out"


def da_fare(ids, rifai):
    conn = connessione()
    cur = conn.cursor()
    sql = ("SELECT id, nome, tipo_sorgente, youtube_id, timestamp_inizio, file_path, marcatori, "
           "marcatori_auto IS NOT NULL FROM tracce_audio WHERE tipo_sorgente = 'file'")
    args = []
    if ids:
        sql += " AND id = ANY(%s)"
        args.append(list(ids))
    cur.execute(sql + " ORDER BY id", args)
    colonne = ["id", "nome", "tipo_sorgente", "youtube_id", "timestamp_inizio", "file_path",
               "marcatori", "ha_auto"]
    righe = [dict(zip(colonne, r)) for r in cur.fetchall()]
    conn.close()
    scelte = []
    for t in righe:
        if marcatori_esistenti(t):
            print(f'[{t["id"]}] {t["nome"]}: ha già i marcatori, salto')
        elif t["ha_auto"] and not rifai:
            print(f'[{t["id"]}] {t["nome"]}: ha già candidati (usa --rifai), salto')
        else:
            scelte.append(t)
    return scelte


def salva(traccia_id, dati):
    conn = connessione()
    cur = conn.cursor()
    # la condizione su marcatori evita di scrivere se nel frattempo sono stati compilati
    cur.execute(
        "UPDATE tracce_audio SET marcatori_auto = %s::jsonb WHERE id = %s "
        "AND (marcatori IS NULL OR marcatori IN ('', '[]'))",
        (json.dumps(dati, ensure_ascii=False), traccia_id),
    )
    scritte = cur.rowcount
    conn.commit()
    conn.close()
    return scritte


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--id", type=int, nargs="*")
    ap.add_argument("--apply", action="store_true", help="scrive marcatori_auto nel DB")
    ap.add_argument("--rifai", action="store_true")
    ap.add_argument("--config")
    a = ap.parse_args()
    cfg = carica_config(a.config) if a.config else carica_config()
    OUT.mkdir(exist_ok=True)
    tracce = da_fare(a.id, a.rifai)
    if not tracce:
        print("Niente da fare.")
    for t in tracce:
        try:
            r = analizza(percorso_audio(t, cfg["audio"]["sr"]), cfg)
        except Exception as e:  # una traccia rotta non ferma le altre
            print(f'[{t["id"]}] {t["nome"]}: errore ({type(e).__name__}: {e})')
            continue
        dati = {
            "generato_il": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
            "versione_config": cfg.get("versione"),
            "sorgente": t["tipo_sorgente"],
            "timestamp_inizio": t["timestamp_inizio"] or 0,
            "durata": r["durata"],
            "bpm": r["bpm"],
            "candidati": r["candidati"],
        }
        salva_png(r, f'{t["id"]} {t["nome"]} — {r["durata"]} s, ~{r["bpm"]} bpm', OUT / f'{t["id"]}.png')
        (OUT / f'{t["id"]}.json').write_text(json.dumps(dati, ensure_ascii=False, indent=1))
        tipi = {}
        for c in r["candidati"]:
            tipi[c["tipo"]] = tipi.get(c["tipo"], 0) + 1
        riassunto = ", ".join(f"{k} {v}" for k, v in sorted(tipi.items()))
        stato = "scritto" if a.apply and salva(t["id"], dati) else ("NON scritto" if a.apply else "dry-run")
        print(f'[{t["id"]}] {t["nome"]}: {len(r["candidati"])} candidati ({riassunto}) — {stato}')


if __name__ == "__main__":
    main()
