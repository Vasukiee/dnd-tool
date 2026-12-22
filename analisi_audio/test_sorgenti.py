import sorgenti


def test_audio_in_cache_legato_al_video(tmp_path, monkeypatch):
    """Se la traccia cambia link non si deve analizzare l'audio del video vecchio."""
    monkeypatch.setattr(sorgenti, "CACHE", tmp_path)
    scaricati = []
    monkeypatch.setattr(sorgenti.subprocess, "run", lambda cmd, **k: scaricati.append(cmd[-1]))
    traccia = {"id": 26, "tipo_sorgente": "youtube", "youtube_id": "vecchio"}
    sorgenti.file_youtube(traccia).write_bytes(b"x")
    sorgenti._sorgente(traccia)
    assert scaricati == []
    sorgenti._sorgente({**traccia, "youtube_id": "nuovo"})
    assert scaricati == ["nuovo"]
