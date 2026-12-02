-- Migration (2026-12-02): the specific NISO staff email the TCN operator
-- notifies when forwarding a request for final approval -- separate from
-- requester_email (which is the filer's own notification address). Any
-- NISO operator covering the region can still act on it from their own
-- queue regardless of who was emailed. This is purely a "someone specific
-- now knows to look" notification, not an access-control assignment.

ALTER TABLE protection_guarantee ADD COLUMN IF NOT EXISTS niso_notify_email TEXT;
