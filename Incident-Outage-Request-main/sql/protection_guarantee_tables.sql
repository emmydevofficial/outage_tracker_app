-- OF.1 "Application for Protection Guarantee" request/approval workflow.
-- Additive to this app's existing database -- does not touch
-- outage_requests, incident_reports, daily_max_min, sync_runs, or any
-- synced-from-sheet table. Extends users (new role values + email) since
-- the technical staff, TCN operator and NISO operator are all real,
-- region-scoped accounts in this same app.
--
-- Workflow: TCN operator creates a request for a named technical-staff
-- account -> a time-limited magic link lets that account fill Stage 1 ->
-- TCN operator reviews/edits/approves or sends back (Stage 2) -> NISO
-- operator gives final approval or sends back (Stage 3). A reject always
-- reopens the link with a fresh 1-hour window rather than requiring a
-- brand new one.

-- ---------------------------------------------------------------------
-- Extend the existing users table: new roles, and an email column
-- (needed so Resend has somewhere to send to, and so the TCN operator
-- can pick a technical-staff account by name instead of retyping email).
-- ---------------------------------------------------------------------
ALTER TABLE users ADD COLUMN IF NOT EXISTS email TEXT;

ALTER TABLE users DROP CONSTRAINT IF EXISTS users_role_check;
ALTER TABLE users ADD CONSTRAINT users_role_check
    CHECK (role = ANY (ARRAY['admin', 'operator', 'tcn_technical', 'tcn_operator', 'tcn_operator_super', 'niso_operator']));
-- tcn_operator_super: same rights as tcn_operator, but not scoped to one
-- region -- sees every region's Protection Guarantee queue/history, same
-- region-blind access admins already have for this workflow.

-- ---------------------------------------------------------------------
-- Per-permit-type file number sequences (OF1/APG/<TYPE>/000001).
-- Separate sequence per type, per your call: a Work Permit and a Station
-- Guarantee each have their own independent count.
-- ---------------------------------------------------------------------
CREATE SEQUENCE IF NOT EXISTS pg_file_seq_wp START 1;
CREATE SEQUENCE IF NOT EXISTS pg_file_seq_wtp START 1;
CREATE SEQUENCE IF NOT EXISTS pg_file_seq_sg START 1;

CREATE TABLE IF NOT EXISTS protection_guarantee (
    request_id          BIGSERIAL PRIMARY KEY,
    file_number          TEXT UNIQUE,      -- assigned once Stage 1 is submitted, e.g. OF1/APG/WP/000001
    permit_type          TEXT CHECK (permit_type IS NULL OR permit_type IN ('WP', 'WTP', 'SG')),
                                           -- NULL until Stage 1: it's the technical staff's own "For a" choice, not the TCN operator's
    region               TEXT NOT NULL,

    link_token           TEXT UNIQUE NOT NULL,
    link_expires_at      TIMESTAMPTZ NOT NULL,
    technical_username   TEXT NOT NULL REFERENCES users(username),
    created_by           TEXT NOT NULL REFERENCES users(username),
    created_at           TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at           TIMESTAMPTZ NOT NULL DEFAULT now(),

    status               TEXT NOT NULL DEFAULT 'awaiting_technical' CHECK (status IN (
        'awaiting_technical',    -- link created/reopened, waiting on the technical-staff account
        'pending_tcn_review',    -- technical staff submitted (or NISO sent it back to TCN)
        'pending_niso_review',   -- TCN approved, waiting on NISO
        'approved',              -- NISO gave final approval
        'expired'                -- link's window closed before Stage 1 was ever submitted
    )),

    -- Stage 1 -- filled by the technical-staff account via the magic link.
    station_name              TEXT,
    issued_day                TEXT,   -- auto-derived from issued_date (e.g. "Wednesday"), not typed
    issued_date                DATE,
    surrendered_date           DATE,   -- can differ from issued_date -- outages sometimes run several days
    issued_to_name             TEXT,
    issued_to_title            TEXT,
    issued_to_department       TEXT,
    issued_at_time             TIME,   -- "To be Issued at"
    surrendered_at_time        TIME,   -- "To be Surrendered at"
    description_of_work        TEXT,
    additional_apparatus       TEXT,
    advanced_request_by        TEXT,
    advanced_request_date      DATE,
    applicant_signature_name   TEXT,   -- typed name standing in for a signature
    applicant_signature_date   DATE,
    technical_submitted_at     TIMESTAMPTZ,

    -- Stage 2 -- TCN operator: review/edit, auto-calculated times, own approval line.
    received_by                TEXT,
    received_date              DATE,
    notes_re_outage            TEXT,
    switching_time_minutes     INT,    -- operator-entered, typically 10
    working_time_minutes       INT,    -- auto: surrendered_at - issued_at (can span more than one day)
    apparatus_outage_from      TIMESTAMP,   -- auto: issued_at - switching_time/2 -- full date+time, can cross midnight
    apparatus_outage_to        TIMESTAMP,   -- auto: surrendered_at + switching_time/2
    tcn_approved_by            TEXT,   -- "Approved by: System/Regional Manager"
    tcn_approved_time          TIME,
    tcn_approved_date          DATE,
    tcn_reviewed_by_username   TEXT REFERENCES users(username),
    tcn_reviewed_at            TIMESTAMPTZ,
    tcn_rejection_note         TEXT,   -- set when TCN sends it back to technical staff

    -- Stage 3 -- NISO operator: final approval.
    niso_approved_by           TEXT,   -- "Final Approval: System/Regional Manager"
    niso_approved_date         DATE,
    niso_reviewed_by_username  TEXT REFERENCES users(username),
    niso_reviewed_at           TIMESTAMPTZ,
    niso_rejection_note        TEXT    -- set when NISO sends it back to TCN
);
CREATE INDEX IF NOT EXISTS protection_guarantee_status ON protection_guarantee (status);
CREATE INDEX IF NOT EXISTS protection_guarantee_region ON protection_guarantee (region);
CREATE INDEX IF NOT EXISTS protection_guarantee_technical ON protection_guarantee (technical_username);

-- Migration (2026-11-25): "Day" is now auto-derived from issued_date, not
-- typed by hand -- the column stays, just no longer a free-text form field.
-- Surrender can land on a different day than issue (outages sometimes run
-- several days), so surrendered_date joins issued_date, and the apparatus
-- outage window is now full date+time (it can cross midnight) instead of
-- time-of-day only. No real approvals exist yet on any deployed copy of
-- this table, so this drops and retypes those two columns outright rather
-- than attempting a TIME->TIMESTAMP data migration.
ALTER TABLE protection_guarantee ADD COLUMN IF NOT EXISTS surrendered_date DATE;
ALTER TABLE protection_guarantee DROP COLUMN IF EXISTS apparatus_outage_from;
ALTER TABLE protection_guarantee ADD COLUMN apparatus_outage_from TIMESTAMP;
ALTER TABLE protection_guarantee DROP COLUMN IF EXISTS apparatus_outage_to;
ALTER TABLE protection_guarantee ADD COLUMN apparatus_outage_to TIMESTAMP;

-- Migration (2026-12-02): the requester's own notification email(s) --
-- entered by the TCN operator when creating the link (sent the link by
-- email immediately), pre-filled (and editable) on the Stage 1 form
-- either way, and used for every stage's email notification. Up to 3
-- total: requester_email is the primary recipient, requester_email_cc
-- holds up to 2 more as a comma-separated list, CC'd. Requests created
-- before this migration have both columns NULL -- notification code
-- falls back to the technical_username account's own email in that case.
ALTER TABLE protection_guarantee ADD COLUMN IF NOT EXISTS requester_email TEXT;
ALTER TABLE protection_guarantee ADD COLUMN IF NOT EXISTS requester_email_cc TEXT;
