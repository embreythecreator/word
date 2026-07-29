-- Absorb upstream v1.10.0 → v1.14.0: pg equivalents of upstream SurrealDB
-- migrations 16-21 (19 already satisfied by 001's created/updated defaults;
-- 22's legacy-column drop skipped — models ignore extras and the columns are
-- nullable).

-- Migration 16: optional max_tokens override on episode profiles.
ALTER TABLE episode_profile ADD COLUMN IF NOT EXISTS max_tokens integer;

-- Migration 17: per-transformation model selection.
ALTER TABLE transformation ADD COLUMN IF NOT EXISTS model_id text;

-- Migration 18: recently-viewed timestamps.
ALTER TABLE notebook ADD COLUMN IF NOT EXISTS last_viewed_at timestamptz;
ALTER TABLE source ADD COLUMN IF NOT EXISTS last_viewed_at timestamptz;
CREATE INDEX IF NOT EXISTS idx_notebook_last_viewed ON notebook (last_viewed_at);
CREATE INDEX IF NOT EXISTS idx_source_last_viewed ON source (last_viewed_at);

-- Migration 20: episode_profile.speaker_config stores the speaker_profile
-- record ID instead of its name. Unmatched names become NULL ("needs setup").
UPDATE episode_profile ep
SET speaker_config = sp.id
FROM speaker_profile sp
WHERE ep.speaker_config = sp.name
  AND ep.speaker_config NOT LIKE 'speaker_profile:%';
ALTER TABLE episode_profile ALTER COLUMN speaker_config DROP NOT NULL;
UPDATE episode_profile
SET speaker_config = NULL
WHERE speaker_config IS NOT NULL
  AND speaker_config NOT LIKE 'speaker_profile:%';

-- Migration 21: episode.audio_file relative to PODCASTS_FOLDER.
-- ponytail: strip through the last '/podcasts/' for absolute/file:// rows;
-- exotic legacy forms stay legacy-invalid (regenerate the episode).
UPDATE episode
SET audio_file = regexp_replace(audio_file, '^(file://)?.*/podcasts/', '')
WHERE audio_file ~ '^(file:///|/|\./)' AND audio_file LIKE '%/podcasts/%';

-- Migration 23 (+ ContentSettings columns the fork's fixed-column
-- open_notebook table never had): Settings → Content Processing.
ALTER TABLE open_notebook ADD COLUMN IF NOT EXISTS default_content_processing_engine_doc text;
ALTER TABLE open_notebook ADD COLUMN IF NOT EXISTS default_content_processing_engine_url text;
ALTER TABLE open_notebook ADD COLUMN IF NOT EXISTS default_embedding_option text;
ALTER TABLE open_notebook ADD COLUMN IF NOT EXISTS auto_delete_files text;
ALTER TABLE open_notebook ADD COLUMN IF NOT EXISTS docling_ocr boolean;
ALTER TABLE open_notebook ADD COLUMN IF NOT EXISTS docling_formulas boolean;
ALTER TABLE open_notebook ADD COLUMN IF NOT EXISTS docling_vision boolean;
ALTER TABLE open_notebook ADD COLUMN IF NOT EXISTS youtube_preferred_languages jsonb;
