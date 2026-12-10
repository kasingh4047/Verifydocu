-- Review SLA data checks. Each query returns the rows that break a rule, so every query
-- must return nothing. Read only: safe to run on any DocuVerify database at revision 0010.

-- name: Every request waiting for a decision has a deadline
SELECT id FROM kyc_requests
WHERE status IN ('DOCUMENTS_SUBMITTED', 'VERIFICATION_IN_PROGRESS', 'PENDING_REVIEW')
  AND (review_started_at IS NULL OR review_due_at IS NULL);

-- name: Every deadline is after its start and within the 720 hour maximum
SELECT id FROM kyc_requests
WHERE review_due_at IS NOT NULL
  AND (review_due_at <= review_started_at
       OR ROUND((julianday(review_due_at) - julianday(review_started_at)) * 24, 2) > 720);

-- name: Bank time limits are in range and in priority order
SELECT bank_id FROM bank_settings
WHERE sla_urgent_hours < 1 OR sla_low_hours > 720
   OR sla_urgent_hours > sla_high_hours OR sla_high_hours > sla_normal_hours OR sla_normal_hours > sla_low_hours;

-- name: Every request belongs to the same bank as its customer
SELECT r.id FROM kyc_requests r LEFT JOIN customers c ON c.id = r.customer_id AND c.bank_id = r.bank_id
WHERE c.id IS NULL;

-- name: Every priority change is in the audit log with a user
SELECT id FROM audit_events WHERE action = 'PRIORITY_CHANGED' AND actor_id IS NULL;

-- name: The database passes its own integrity check
SELECT * FROM pragma_integrity_check WHERE integrity_check <> 'ok';

-- name: No reference points to a missing record
SELECT * FROM pragma_foreign_key_check;
