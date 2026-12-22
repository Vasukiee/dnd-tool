-- Applicata il 2026-12-22 (migrazione Supabase "tracce_audio_marcatori_auto").
alter table public.tracce_audio
  add column if not exists marcatori_auto jsonb;

comment on column public.tracce_audio.marcatori_auto is
  'Candidati dallo script di analisi audio, da approvare. Formato: {generato_il, versione_config, sorgente, timestamp_inizio, durata, candidati:[{nome, tipo, tempo, loop_da, confidenza}]}. L''app non la legge; non tocca marcatori.';
