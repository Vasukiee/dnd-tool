"""Analisi di un brano: curve di energia, climax, silenzi/cali, sezioni, loop.
Ritorna candidati {nome, tipo, tempo, loop_da, confidenza} con tempi in secondi
dall'inizio del file (stessa convenzione dei marcatori dell'app)."""
import tomllib
from pathlib import Path

import librosa
import numpy as np
from scipy.ndimage import uniform_filter1d
from scipy.signal import find_peaks

CONFIG = Path(__file__).resolve().parent / "config.toml"


def carica_config(percorso=CONFIG):
    with open(percorso, "rb") as f:
        return tomllib.load(f)


def _smussa_db(potenza, n):
    """Media mobile sulla potenza, poi dB (smussare in dB esagera i silenzi)."""
    p = uniform_filter1d(potenza, size=max(1, int(n)), mode="nearest")
    return 10 * np.log10(np.maximum(p, 1e-10))


def _conf(x, scala):
    return float(np.clip(x / scala, 0.0, 1.0))


def features(y, cfg):
    sr, hop = cfg["audio"]["sr"], cfg["audio"]["hop"]
    fps = sr / hop
    rms = librosa.feature.rms(y=y, frame_length=2048, hop_length=hop)[0]
    pot = rms ** 2
    t = librosa.frames_to_time(np.arange(len(rms)), sr=sr, hop_length=hop)
    lento = _smussa_db(pot, cfg["energia"]["smussatura_s"] * fps)
    fine = _smussa_db(pot, cfg["energia"]["smussatura_fine_s"] * fps)
    flux = librosa.onset.onset_strength(y=y, sr=sr, hop_length=hop)[: len(t)]
    return {"t": t, "fps": fps, "pot": pot, "lento": lento, "fine": fine, "flux": flux}


def _aggancia(f, centro, prima, dopo):
    """Tempo dell'attacco più forte (spectral flux) in [centro-prima, centro+dopo]."""
    t = f["t"]
    m = (t >= centro - prima) & (t <= centro + dopo)
    if not m.any():
        return centro
    idx = np.flatnonzero(m)
    return float(t[idx[np.argmax(f["flux"][idx])]])


def trova_climax(f, cfg):
    c = cfg["climax"]
    t, e, fps = f["t"], f["lento"], f["fps"]
    picchi, prop = find_peaks(e, prominence=c["prominenza_db"],
                              distance=max(1, int(c["distanza_min_s"] * fps)))
    out = []
    w = int(c["finestra_salita_s"] * fps)
    livello_min = np.percentile(e, c["livello_min_pct"])
    for p, prom in zip(picchi, prop["prominences"]):
        if e[p] < livello_min:
            continue
        a = max(0, p - w)
        i_min = a + int(np.argmin(e[a:p + 1]))
        guadagno = e[p] - e[i_min]
        if guadagno < c["salita_min_db"]:
            continue
        # durata della salita: dal 10% al 90% del guadagno
        seg = e[i_min:p + 1]
        i10 = i_min + int(np.argmax(seg >= e[i_min] + 0.1 * guadagno))
        i90 = i_min + int(np.argmax(seg >= e[i_min] + 0.9 * guadagno))
        durata = t[i90] - t[i10]
        colpo = durata < c["colpo_max_s"]
        tempo = _aggancia(f, t[i90], c["snap_s"], 0.5)
        out.append({"tipo": "climax_colpo" if colpo else "climax_onda",
                    "tempo": tempo, "inizio_salita": float(t[i10]),
                    "confidenza": round(0.5 * _conf(prom, 12) + 0.5 * _conf(guadagno, 15), 2)})
    return out


def trova_silenzi(f, cfg):
    s = cfg["silenzio"]
    t, fine, lento, fps = f["t"], f["fine"], f["lento"], f["fps"]
    durata = t[-1]
    utile = (t > s["ignora_bordi_s"]) & (t < durata - s["ignora_bordi_s"])
    hi = np.percentile(lento[utile], 95)
    # sotto il p95 di profondita_min_db, e anche sotto i passaggi quieti del brano (p10)
    soglia = min(hi - s["profondita_min_db"], np.percentile(lento[utile], 10) - s["sotto_quieti_db"])
    sotto = (fine < soglia) & utile
    out = []
    bordi = np.diff(np.concatenate([[0], sotto.astype(int), [0]]))
    for a, b in zip(np.flatnonzero(bordi == 1), np.flatnonzero(bordi == -1)):
        if (t[b - 1] - t[a]) < s["durata_min_s"]:
            continue
        fondo = float(np.min(fine[a:b]))
        bordo = (hi + fondo) / 2  # dove il brano "diventa muto" e dove rientra
        nel_fondo = a + np.flatnonzero(fine[a:b] < bordo)
        ia, ib = int(nel_fondo[0]), int(nel_fondo[-1]) + 1
        while ia > 0 and fine[ia - 1] < bordo:
            ia -= 1
        while ib < len(t) - 1 and fine[ib] < bordo:
            ib += 1
        if ib >= len(t) - 1 or t[ib] > durata - s["ignora_bordi_s"]:
            continue  # sfuma fino alla fine: è la chiusura del brano, non un silenzio
        # inizio della discesa: ultimo punto prima del silenzio ancora al livello di prima
        w0, w1 = np.searchsorted(t, t[ia] - 8), np.searchsorted(t, t[ia] - 3)
        prima = float(np.median(lento[w0:w1])) if w1 > w0 else float(lento[ia])
        idx = np.flatnonzero(lento[:ia] >= prima - s["tolleranza_discesa_db"])
        i_disc = int(idx[-1]) if idx.size else ia
        discesa = t[ia] - t[i_disc]
        prof = hi - fondo
        conf = round(_conf(prof - s["profondita_min_db"] + 10, 25), 2)
        rientro = _aggancia(f, float(t[ib]), 0.3, 0.5)
        if discesa <= s["dissolvenza_max_s"]:
            out.append({"tipo": "silenzio", "tempo": float(t[i_disc]), "fine": rientro, "confidenza": conf})
        else:
            out.append({"tipo": "silenzio", "tempo": float(t[ia]), "fine": rientro, "confidenza": conf,
                        "dissolvenza": float(t[i_disc])})
    # cali bruschi e tenuti (fuori dai silenzi)
    n = int(s["calo_finestra_s"] * fps)
    tenuta = int(s["calo_tenuta_s"] * fps)
    delta = np.zeros_like(lento)
    delta[:-n] = lento[n:] - lento[:-n]
    cand, _ = find_peaks(-delta, height=s["calo_db"], distance=int(5 * fps))
    for i in cand:
        if not utile[i] or any(x.get("dissolvenza", x["tempo"]) - 3 <= t[i] <= (x["fine"] or x["tempo"]) for x in out):
            continue
        prima = lento[max(0, i - int(fps)) : i + 1].max()
        dopo_calo = lento[i + n : i + n + tenuta]
        if dopo_calo.size < tenuta or np.median(dopo_calo) > prima - s["calo_db"]:
            continue
        j = i + int(np.argmax(-np.diff(lento[i : i + n + 1])))
        r = None
        dopo = np.flatnonzero(lento[i + n : i + n + int(s["rientro_max_s"] * fps)] >= prima - s["rientro_db"])
        if dopo.size:
            r = _aggancia(f, float(t[i + n + dopo[0]]), 1.0, 0.3)
        out.append({"tipo": "calo", "tempo": float(t[j]), "fine": r,
                    "confidenza": round(_conf(-delta[i], 24), 2)})
    return sorted(out, key=lambda x: x["tempo"]), float(soglia)


def trova_percussioni(y, f, cfg):
    """Ingressi percussivi: salto tenuto dell'energia della componente percussiva (HPSS)."""
    c = cfg["percussioni"]
    S = np.abs(librosa.stft(y, n_fft=2048, hop_length=cfg["audio"]["hop"]))
    _, P = librosa.decompose.hpss(S)
    fps = f["fps"]
    perc = _smussa_db((P ** 2).sum(0)[: len(f["t"])], c["smussatura_s"] * fps)
    w = int(c["finestra_s"] * fps)
    cs = np.concatenate([[0], np.cumsum(perc)])
    n = len(perc)
    salto = np.zeros(n)
    for i in range(w, n - w):
        salto[i] = (cs[i + w] - cs[i]) / w - (cs[i] - cs[i - w]) / w
    picchi, prop = find_peaks(salto, height=c["salto_db"], distance=int(c["distanza_min_s"] * fps))
    # rifinitura: dove avviene il salto su scala corta (perc. smussata 0,25 s, finestre di 1 s)
    corta = _smussa_db((P ** 2).sum(0)[: len(f["t"])], 0.25 * fps)
    wc = int(fps)
    cc = np.concatenate([[0], np.cumsum(corta)])
    out = []
    for p, h in zip(picchi, prop["peak_heights"]):
        lo, hi_ = max(wc, p - int(c["rifinitura_s"] * fps)), min(n - wc, p + int(c["rifinitura_s"] * fps))
        if hi_ > lo:
            k = np.arange(lo, hi_)
            sc = (cc[k + wc] - cc[k]) / wc - (cc[k] - cc[k - wc]) / wc
            p = int(k[np.argmax(sc)])
        if f["t"][p] < 2 * cfg["silenzio"]["ignora_bordi_s"]:
            continue  # l'attacco del brano non è un ingresso
        out.append({"tipo": "ingresso_percussioni", "tempo": _aggancia(f, float(f["t"][p]), 0.3, 0.3),
                    "confidenza": round(_conf(h, 3 * c["salto_db"]), 2)})
    return out, perc


def trova_sezioni(y, f, cfg):
    c = cfg["sezioni"]
    sr = cfg["audio"]["sr"]
    hop = int(round(sr * c["blocco_s"]))
    mfcc = librosa.feature.mfcc(y=y, sr=sr, n_mfcc=14, hop_length=hop)[1:]
    chroma = librosa.feature.chroma_cqt(y=y, sr=sr, hop_length=hop)
    n = min(mfcc.shape[1], chroma.shape[1])
    X = np.vstack([librosa.util.normalize(mfcc[:, :n], axis=1, norm=np.inf),
                   chroma[:, :n]])
    X = uniform_filter1d(X, size=max(1, int(c["smussatura_s"] / c["blocco_s"])), axis=1)
    X = X / (np.linalg.norm(X, axis=0, keepdims=True) + 1e-9)
    L = int(c["kernel_s"] / c["blocco_s"])
    g = np.exp(-0.5 * (np.linspace(-2, 2, 2 * L)) ** 2)
    v = g * np.concatenate([-np.ones(L), np.ones(L)])
    # Il kernel a scacchiera è v·vᵀ, quindi la novità sulla self-similarity XᵀX vale
    # |X_finestra · v|²: stesso risultato senza costruire la matrice n×n, che per un
    # video di un'ora occuperebbe una decina di GB.
    Xp = np.pad(X, ((0, 0), (L, L)), mode="edge")
    nov = sum(np.correlate(riga, v, mode="valid")[:n] ** 2 for riga in Xp)
    nov = np.maximum(nov, 0)
    tb = np.arange(n) * c["blocco_s"]
    soglia = nov.mean() + c["soglia_z"] * nov.std()
    picchi, prop = find_peaks(nov, height=soglia, distance=int(c["distanza_min_s"] / c["blocco_s"]))
    out = []
    for p in picchi:
        if tb[p] < L * c["blocco_s"] * 0.5 or tb[p] > tb[-1] - L * c["blocco_s"] * 0.5:
            continue
        out.append({"tipo": "sezione", "tempo": _aggancia(f, float(tb[p]), c["snap_s"], c["snap_s"]),
                    "confidenza": round(_conf(nov[p] - soglia, nov.max() - soglia + 1e-9) * 0.5 + 0.5, 2)})
    return out, tb, nov


def punto_loop(beats, inizio_sezione, fine, cfg):
    c = cfg["loop"]
    b = beats[(beats >= inizio_sezione - 0.05) & (beats <= fine + 0.05)]
    if len(b) < c["battute"] * 2:
        return None
    ibi = np.diff(b)
    if np.std(ibi) / np.mean(ibi) > c["cv_max"]:
        return None
    battuta = c["battute"] * float(np.median(ibi))
    k = int(min(c["durata_max_s"], fine - inizio_sezione) // battuta)
    if k * battuta < c["durata_min_s"]:
        return None
    bersaglio = fine - k * battuta
    return round(float(b[np.argmin(np.abs(b - bersaglio))]), 1)


def loop_silenzioso(f, limite, tempo, cfg):
    """Loop d'attesa per YouTube: (loop_da, fine) con il salto dove la musica è bassa.
    `limite` è il primo istante ammesso per l'inizio. None se non c'è spazio."""
    c = cfg["loop_youtube"]
    t, sfuma = f["t"], c["dissolvenza_s"]
    cum = np.concatenate([[0.0], np.cumsum(f["pot"])])

    def livello(da, a):  # dB medi in [da, a), anche su vettori
        i, j = np.searchsorted(t, da), np.searchsorted(t, a)
        return 10 * np.log10(np.maximum((cum[j] - cum[i]) / np.maximum(1, j - i), 1e-10))

    fini = tempo - np.arange(0, c["fine_prima_s"] + 1e-6, 0.05)
    fine = float(fini[np.argmin(livello(fini - c["anticipo_s"] - sfuma, fini - c["anticipo_s"]))])
    inizi = np.arange(max(limite, fine - c["durata_max_s"]), fine - c["durata_min_s"] + 1e-6, 0.05)
    if not len(inizi):
        return None
    mediana = float(np.median(f["lento"][(t >= inizi[0]) & (t <= fine)]))
    inizi = inizi[livello(inizi + sfuma, inizi + sfuma + 1.0) >= mediana - c["dopo_max_db"]]
    if not len(inizi):
        return None
    entrata = np.maximum(livello(inizi, inizi + sfuma) - mediana, -c["livello_utile_db"])
    costo = entrata - c["peso_durata_db"] * (fine - inizi)
    return round(float(inizi[np.argmin(costo)]), 2), round(fine, 2)


def analizza(percorso, cfg=None, loop_youtube_da=None):
    """Con loop_youtube_da (secondi) i loop d'attesa sono quelli per YouTube e non
    iniziano prima di quel punto; se no sono a tempo di battuta, per i brani file."""
    cfg = cfg or carica_config()
    y, sr = librosa.load(str(percorso), sr=cfg["audio"]["sr"], mono=True)
    f = features(y, cfg)
    climax = trova_climax(f, cfg)
    silenzi, soglia_sil = trova_silenzi(f, cfg)
    sezioni, tb, nov = trova_sezioni(y, f, cfg)
    percussioni, perc = trova_percussioni(y, f, cfg)
    _, beat_fr = librosa.beat.beat_track(y=y, sr=sr, hop_length=cfg["audio"]["hop"])
    beats = librosa.frames_to_time(beat_fr, sr=sr, hop_length=cfg["audio"]["hop"])

    grezzi = []  # (priorità, candidato)
    for x in silenzi:
        base = "Silenzio" if x["tipo"] == "silenzio" else "Calo"
        prec = [s["tempo"] for s in sezioni if s["tempo"] < x["tempo"] - 1.0]
        inizio_sez = max(prec) if prec else 0.0
        tempo, loop_da = x["tempo"], punto_loop(beats, inizio_sez, x["tempo"], cfg)
        if loop_da is not None and loop_youtube_da is not None:
            # Il loop parte dopo il rientro dal silenzio o calo di prima; se non c'è spazio,
            # almeno dopo il suo marcatore, o il player resterebbe preso nel loop precedente
            cali = [s for s in silenzi if s["tempo"] < x["tempo"] - 1.0]
            limite = max([inizio_sez, loop_youtube_da, *(s["tempo"] for s in cali)])
            trovato = (loop_silenzioso(f, max([limite, *(s["fine"] or 0 for s in cali)]), tempo, cfg)
                       or loop_silenzioso(f, limite, tempo, cfg))
            loop_da, tempo = trovato or (None, tempo)
        grezzi.append((0, {"base": base, "tipo": x["tipo"], "tempo": tempo, "loop_da": loop_da,
                           "confidenza": x["confidenza"]}))
        if x.get("dissolvenza") is not None:
            grezzi.append((3, {"base": "Dissolvenza", "tipo": "dissolvenza", "tempo": x["dissolvenza"],
                               "loop_da": None, "confidenza": round(x["confidenza"] * 0.8, 2)}))
        if x["fine"] is not None:
            grezzi.append((1, {"base": "Rientro", "tipo": "rientro", "tempo": x["fine"],
                               "loop_da": None, "confidenza": x["confidenza"]}))
    for x in climax:
        grezzi.append((2, {"base": "Climax", "tipo": x["tipo"], "tempo": x["tempo"],
                           "loop_da": None, "confidenza": x["confidenza"]}))
        if x["tipo"] == "climax_onda":
            grezzi.append((4, {"base": "Salita", "tipo": "salita", "tempo": _aggancia(f, x["inizio_salita"], 1.0, 1.0),
                               "loop_da": None, "confidenza": round(x["confidenza"] * 0.8, 2)}))
    for x in percussioni:
        grezzi.append((3, {"base": "Ingresso percussioni", "tipo": x["tipo"], "tempo": x["tempo"],
                           "loop_da": None, "confidenza": x["confidenza"]}))
    for x in sezioni:
        grezzi.append((5, {"base": "Cambio sezione", "tipo": "sezione", "tempo": x["tempo"],
                           "loop_da": None, "confidenza": x["confidenza"]}))

    # unione: vicino a uno più importante, il meno importante sparisce
    tenuti = []
    for pr, c in sorted(grezzi, key=lambda z: (z[0], -z[1]["confidenza"])):
        if all(abs(c["tempo"] - k["tempo"]) > cfg["unione"]["distanza_s"] for _, k in tenuti):
            tenuti.append((pr, c))
    candidati = sorted((c for _, c in tenuti), key=lambda c: c["tempo"])

    # nomi unici (l'app li vuole distinti): Climax 1, Climax 2, ...
    contatori = {}
    for c in candidati:
        b = c.pop("base")
        contatori[b] = contatori.get(b, 0) + 1
        nome = f"{b} {contatori[b]}"
        if c["tipo"] == "climax_colpo":
            nome += " (colpo)"
        elif c["tipo"] == "climax_onda":
            nome += " (onda)"
        c["nome"] = nome
        # Al centesimo dove il loop è stato scelto apposta su un punto silenzioso
        fino = loop_youtube_da is not None and c["loop_da"] is not None
        c["tempo"] = round(c["tempo"], 2 if fino else 1)
        if c["loop_da"] is not None and c["loop_da"] > c["tempo"] - 0.1:
            c["loop_da"] = None
    candidati = [{"nome": c["nome"], "tipo": c["tipo"], "tempo": c["tempo"],
                  "loop_da": c["loop_da"], "confidenza": c["confidenza"]} for c in candidati]

    tempo_bpm = float(np.median(60 / np.diff(beats))) if len(beats) > 2 else None
    return {
        "durata": round(len(y) / sr, 1),
        "bpm": round(tempo_bpm, 1) if tempo_bpm else None,
        "candidati": candidati,
        "_curve": {"t": f["t"], "lento": f["lento"], "fine": f["fine"], "flux": f["flux"],
                   "soglia_silenzio": soglia_sil, "t_nov": tb, "novita": nov, "beats": beats, "perc": perc},
    }
