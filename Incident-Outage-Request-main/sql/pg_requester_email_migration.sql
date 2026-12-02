-- Migration (2026-12-02): requester notification email(s) for the OF.1
-- Protection Guarantee workflow. See protection_guarantee_tables.sql's
-- own trailing migration-block comment for the full rationale -- this is
-- a separate file (not appended there) specifically so it can be applied
-- on its own, without re-running that file's earlier DROP COLUMN
-- statements against a database that already has real data in them.
--
-- Safe to re-run: IF NOT EXISTS.

ALTER TABLE protection_guarantee ADD COLUMN IF NOT EXISTS requester_email TEXT;
ALTER TABLE protection_guarantee ADD COLUMN IF NOT EXISTS requester_email_cc TEXT;
