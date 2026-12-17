-- Adds tariff_history: one row per feeder per effective-dated band/tariff
-- change, so a future report can ask "what rate applied on date X" instead
-- of always reading tcn_sla_compliance's current value. A row's
-- effective_to is NULL while it is the currently-applicable value, and
-- gets closed out (set to the next batch's effective_from) when a later
-- MYTO or manual update supersedes it for the same feeder.
--
-- batch_id groups every row written by one Apply click, doubling as the
-- stored record of that batch (what changed, for which feeders, as of
-- which date) without a separate report-storage table.
--
-- Deliberately a new, separate, surgical migration rather than an
-- addition to any cumulative historical migration file -- see
-- pg_niso_notify_email_migration.sql and sla_feeder_tariff_migration.sql
-- in the sibling apps for the same pattern.

CREATE TABLE IF NOT EXISTS tariff_history (
    id BIGSERIAL PRIMARY KEY,
    batch_id TEXT NOT NULL,
    sla_id INTEGER NOT NULL REFERENCES tcn_sla_compliance(id),
    region TEXT,
    disco TEXT,
    station TEXT,
    feeder_name TEXT,
    band TEXT NOT NULL,
    tariff_ngn_per_kwh NUMERIC(10, 2) NOT NULL,
    effective_from DATE NOT NULL,
    effective_to DATE,
    source TEXT NOT NULL,
    created_by TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_tariff_history_sla_date ON tariff_history (sla_id, effective_from);
CREATE INDEX IF NOT EXISTS idx_tariff_history_batch ON tariff_history (batch_id);
