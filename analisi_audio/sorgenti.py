"""Accesso al DB e recupero dell'audio, con la stessa logica dell'app
(Auresis/app.py, audio_file): prima i byte in audio_caricati, poi
static/audio/<file_path>. Le YouTube passano da yt-dlp (solo per la validazione).
DATABASE_URL viene da Auresis/.env e non viene mai stampata."""
import json
import os
import subprocess
from pathlib import Path

import psycopg2
import psycopg2.extras
from dotenv import load_dotenv

QUI = Path(__file__).resolve().parent
AURESIS = QUI.parent / "Auresis"
CACHE = QUI / "cache"

_EST_MIME = {"audio/mpeg": ".mp3", "audio/mp3": ".mp3", "audio/ogg": ".ogg",
             "audio/wav": ".wav", "audio/x-wav": ".wav", "audio/mp4": ".m4a",
             "audio/x-m4a": ".m4a", "audio/aac": ".m4a"}


def connessione():
    load_dotenv(AURESIS / ".env")
    url = os.environ.get("DATABASE_URL")
    if not url:
        raise SystemExit("DATABASE_URL mancante: aggiungila a Auresis/.env (fuori da git).")
    return psycopg2.connect(url)


def tracce(ids=None):
    conn = connessione()
    cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    sql = ("SELECT id, nome, categoria, tipo_sorgente, youtube_id, timestamp_inizio, "
           "file_path, marcatori FROM tracce_audio")
    if ids:
        cur.execute(sql + " WHERE id = ANY(%s) ORDER BY id", (list(ids),))
    else:
        cur.execute(sql + " ORDER BY id")
    righe = [dict(r) for r in cur.fetchall()]
    conn.close()
    return righe


def marcatori_esistenti(traccia):
    try:
        m = json.loads(traccia.get("marcatori") or "[]")
    except (TypeError, ValueError):
        return []
    return [x for x in m if isinstance(x, dict)]


def file_youtube(traccia):
    """Audio in cache di una traccia YouTube. Nel nome c'è anche il video: se la traccia
    cambia link, l'audio vecchio non viene scambiato per quello nuovo."""
    return CACHE / f"yt_{traccia['id']}_{traccia['youtube_id']}.m4a"


def percorso_audio(traccia, sr=22050):
    """WAV mono in cache, decodificato con ffmpeg (librosa non legge tutti i formati)."""
    if traccia["tipo_sorgente"] == "youtube":
        wav = file_youtube(traccia).with_suffix(f".{sr}.wav")
    else:
        wav = CACHE / f"file_{traccia['id']}_{sr}.wav"
    if not wav.exists():
        src = _sorgente(traccia)
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(src), "-ac", "1",
                        "-ar", str(sr), str(wav)], check=True)
    return wav


def _sorgente(traccia):
    """Percorso locale (in cache) dell'audio originale di una traccia; lo scarica se serve."""
    CACHE.mkdir(exist_ok=True)
    tid = traccia["id"]
    if traccia["tipo_sorgente"] == "youtube":
        dest = file_youtube(traccia)
        if not dest.exists():
            subprocess.run(
                ["yt-dlp", "-q", "--no-warnings", "-f", "bestaudio[ext=m4a]/bestaudio",
                 "-o", str(dest), "--", traccia["youtube_id"]],
                check=True,
            )
        return dest

    for p in CACHE.glob(f"file_{tid}.*"):
        return p
    conn = connessione()
    cur = conn.cursor()
    cur.execute("SELECT data, mime FROM audio_caricati WHERE traccia_id = %s", (tid,))
    row = cur.fetchone()
    conn.close()
    if row:
        dest = CACHE / f"file_{tid}{_EST_MIME.get(row[1], '.bin')}"
        dest.write_bytes(bytes(row[0]))
        return dest
    fp = traccia.get("file_path")
    locale = AURESIS / "static" / "audio" / (fp or "")
    if fp and locale.is_file() and locale.resolve().parent == (AURESIS / "static" / "audio").resolve():
        return locale
    raise FileNotFoundError(f"Audio non trovato per la traccia {tid}")
