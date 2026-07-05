-- WO-D1: durable provenance on notes and sources.
-- Values: 'user-authored' | 'agent-distilled' | 'ingested-external'.
-- note_type remains the load-bearing human/ai marker; provenance is the
-- security classification consumers (the Seraphiel Brain) scan/delimit by.
-- Insights inherit their source's provenance at query time (no column).

ALTER TABLE note ADD COLUMN IF NOT EXISTS provenance text;
ALTER TABLE source ADD COLUMN IF NOT EXISTS provenance text;

UPDATE note
SET provenance = CASE
    WHEN note_type = 'human' THEN 'user-authored'
    WHEN note_type = 'ai' THEN 'agent-distilled'
    ELSE 'ingested-external'
END
WHERE provenance IS NULL;

UPDATE source
SET provenance = 'ingested-external'
WHERE provenance IS NULL;

ALTER TABLE note ALTER COLUMN provenance SET DEFAULT 'ingested-external';
ALTER TABLE source ALTER COLUMN provenance SET DEFAULT 'ingested-external';

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint WHERE conname = 'note_provenance_check'
    ) THEN
        ALTER TABLE note ADD CONSTRAINT note_provenance_check
            CHECK (provenance IN ('user-authored', 'agent-distilled', 'ingested-external'));
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint WHERE conname = 'source_provenance_check'
    ) THEN
        ALTER TABLE source ADD CONSTRAINT source_provenance_check
            CHECK (provenance IN ('user-authored', 'agent-distilled', 'ingested-external'));
    END IF;
END $$;
