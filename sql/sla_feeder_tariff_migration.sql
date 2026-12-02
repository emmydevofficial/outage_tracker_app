-- Migration: per-feeder tariff on tcn_sla_compliance, for the MYTO import
-- and manual band/tariff upload features (views/myto_upload.py,
-- views/feeder_band_tariff_upload.py).
--
-- Every feeder gets its own tariff rate rather than relying solely on the
-- disco+band tariff_rates table -- confirmed with TCN that two feeders in
-- the same (disco, band) can legitimately carry slightly different Non-MD
-- rates. tariff_rates/tariff_settings are untouched and remain the
-- fallback for any feeder that has never been through either upload flow.
--
-- Safe to re-run: every statement is IF NOT EXISTS.

ALTER TABLE tcn_sla_compliance ADD COLUMN IF NOT EXISTS feeder_tariff_ngn_per_kwh NUMERIC(10, 2);
ALTER TABLE tcn_sla_compliance ADD COLUMN IF NOT EXISTS tariff_source TEXT;
ALTER TABLE tcn_sla_compliance ADD COLUMN IF NOT EXISTS tariff_updated_at TIMESTAMPTZ;
ALTER TABLE tcn_sla_compliance ADD COLUMN IF NOT EXISTS tariff_updated_by TEXT;

-- tariff_source values: 'myto_import' | 'manual_upload' | NULL (never set,
-- still falling back to tariff_rates by disco+band).
