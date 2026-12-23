-- ulduar-kind: additive
-- ulduar-min-library: 0.1.0
-- Step 3, deletion order: a deletion restored by a rebuild keeps its place in time, and the one function that runs
-- as the ledger role no longer looks in the caller's temporary schema first.
-- Runs as the ledger role (the owner of schema ulduar), inside the ledger's transaction.

-- ensure_partitions is SECURITY DEFINER. A search_path that does not name pg_temp has PostgreSQL search it first for
-- relations and types, so a recording role could create a domain pg_temp.text whose CHECK runs its own function as
-- the ledger role. Named last, pg_temp is searched only after the two trusted schemas.
ALTER FUNCTION ulduar.ensure_partitions(timestamptz, integer) SET search_path = pg_catalog, ulduar, pg_temp;

-- The database stamps recorded_at with its own now, so a deletion restored by a rebuild would outrank a registration
-- made after the original deletion. NULL for a deletion recorded normally; for a restored one, the recorded_at it had
-- in the lost Archivum, taken from the store's record. The check refuses a time that cannot be read back (-infinity,
-- a year Python cannot hold); a too-late value is harmless, the earlier of the two counting.
ALTER TABLE ulduar.archive_deletion
  ADD COLUMN first_recorded_at timestamptz CHECK (first_recorded_at >= '2000-01-01 00:00:00+00');

-- As step 2, but a deletion counts from the earlier of the two times. LEAST ignores NULL, and a skewed future value
-- cannot outrank the database's own stamp.
CREATE OR REPLACE FUNCTION ulduar.artifact_is_archived(p uuid, a uuid) RETURNS boolean LANGUAGE sql STABLE
  SET search_path = pg_catalog, ulduar AS
$$ SELECT EXISTS (
     SELECT FROM ulduar.archive_registration r
     JOIN ulduar.artifact x ON x.project_id = r.project_id AND x.artifact_id = r.artifact_id
                           AND x.event_at = r.event_at   -- the registration carries it: partition pruning
     WHERE r.project_id = p AND r.artifact_id = a
       AND NOT EXISTS (
         SELECT FROM ulduar.archive_deletion d
         WHERE d.project_id = r.project_id AND d.scope = r.scope AND d.checksum = x.checksum
           AND d.stage = 'confirmed' AND least(d.recorded_at, d.first_recorded_at) > r.recorded_at)) $$;
