-- ulduar-kind: additive
-- ulduar-min-library: 0.1.0
-- Step 4, retention bounds: an artifact cannot age out while its registration is being recorded, and no retention
-- rule keeps longer than 100 years.
-- Runs as the ledger role (the owner of schema ulduar), inside the ledger's transaction.

-- As step 2, but first a shared hold on the lock that retention of the project's artifact history takes exclusively
-- (freya.history.retention_lock_name). Registrations do not wait for each other unless a retention is waiting for the
-- lock. The lock comes before the check: the function is VOLATILE, so the check sees what a retention that finished
-- meanwhile deleted.
CREATE OR REPLACE FUNCTION ulduar.check_archive_registration() RETURNS trigger LANGUAGE plpgsql
  SET search_path = pg_catalog, ulduar AS
$$
BEGIN
  PERFORM pg_advisory_xact_lock_shared(hashtextextended('ulduar.retention:' || NEW.project_id || ':artifact', 0));
  IF NOT EXISTS (
    SELECT FROM ulduar.artifact
    WHERE project_id = NEW.project_id AND artifact_id = NEW.artifact_id AND scope = NEW.scope AND event_at = NEW.event_at
  ) THEN
    RAISE EXCEPTION 'ulduar: archive registration names artifact % that is not in its project, scope and time',
      NEW.artifact_id USING ERRCODE = 'UL002';
  END IF;
  RETURN NEW;
END
$$;

-- NOT VALID: a rule already recorded with a larger value stays readable; every new rule is checked.
ALTER TABLE ulduar.history_retention_rule
  ADD CONSTRAINT history_retention_rule_keep_days_limit CHECK (keep_days <= 36500) NOT VALID;
ALTER TABLE ulduar.archive_retention_rule
  ADD CONSTRAINT archive_retention_rule_keep_days_limit CHECK (keep_days <= 36500) NOT VALID;
