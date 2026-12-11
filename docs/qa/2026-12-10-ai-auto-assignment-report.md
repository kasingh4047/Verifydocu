# DocuVerify AI test report: automatic reviewer assignment

| | |
|---|---|
| Feature | Automatic reviewer assignment, with Available / Away |
| Build | `02d6504` on `main` |
| Date | 10 December 2026 |
| Tested by | AI (Claude Code), on a Windows 11 PC with synthetic data |

## Summary

**Automatic assignment works. 3 of 24 extra test cases failed, caused by two low-severity bugs.**

The AI read the feature's code and wrote tests for situations the existing tests did not cover. Choosing the
reviewer, sharing work evenly, keeping banks apart, Available / Away and access rules all behaved as expected.
Both bugs are in the background step that assigns requests left waiting because every reviewer was away. Neither
loses data or gives a request to the wrong person.

The tests were written by an AI. Check each finding before changing the code.

## Test execution summary

| Metric | Value |
|---|---|
| Total test cases | 24 |
| Passed | 21 |
| Failed | 3 |
| Blocked | 0 |
| Pass rate (of executed) | 87.5% |
| Individual checks behind these cases | 40: 37 passed, 3 failed |
| Existing auto-assignment tests, run again | 10 of 10 passed |

## Failed tests

| Test case | Scenario | What happened | Finding |
|---|---|---|---|
| AI-TC-11 | Two workers at once assign each request once | One worker stopped its round with an error (StaleDataError). See AI-001. | AI-001 |
| AI-TC-12 | One request changing at the same moment does not stop the others | The whole round stopped with an error (StaleDataError), so no request was assigned until the next round. See AI-001. | AI-001 |
| AI-TC-13 | The one shot worker also assigns waiting requests | The request stayed unassigned. See AI-002. | AI-002 |

## Findings

### AI-001: One changed request stops the whole round of waiting requests (Low)

- **Where:** `assign_waiting_requests` in `backend/app/services/assignment.py`
- **When it happens:** the background worker is assigning waiting requests, and staff or a second worker saves one
  of them at the same moment.
- **Expected:** skip that request and carry on with the others.
- **Actual:** the round stops with an error. Requests after it, and finished checks due to move to review, wait for the
  next round, about 30 seconds later. The next round then assigned them correctly in a test, and the staff change was kept.
- **Cause:** the error is handled only at the final save, but it is raised earlier, while the reviewer's notification is prepared.
- **Suggested fix:** handle the error around the whole assignment of each request.

### AI-002: The one-time worker does not assign waiting requests (Low)

- **Where:** `--once` in `backend/app/worker.py`, which calls `run_pending` in `backend/app/verification/jobs.py`
- **When it happens:** only if a server runs `python -m app.worker --once` on a schedule instead of keeping the worker on.
  The app on this PC keeps it on, so it is not affected.
- **Expected:** requests waiting for a reviewer are assigned.
- **Actual:** they stay unassigned until staff assign them. The same mode also skips the older step that moves waiting
  requests to review; that was seen in the code, not tested.
- **Suggested fix:** run both waiting-request steps at the end of `--once`.

## Design questions for the bank

These are not bugs. They follow the agreed rules, but are worth a decision.

- **What counts as workload?** "Open requests" includes requests whose customer has not submitted yet. A reviewer with
  many of those looks busy and gets fewer new requests.
- **Reviewer chosen earlier, now away.** If staff chose a reviewer when creating the request, it stays with that reviewer
  even if they are away when the customer submits.

## Not tested

- The screens. They have their own browser tests, which passed earlier on 10 December 2026.
- A database other than SQLite, and hundreds of customers submitting at once. Six at once were tested.

## Test cases

### AI-TC-01: Eight requests are shared evenly

- **Area:** choosing a reviewer
- **Test:** `test_eight_requests_are_shared_evenly`
- **Expected:** The behaviour in the title.
- **Actual:** As expected.
- **Status:** Passed

### AI-TC-02: Customers submitting at the same moment all succeed and are shared

- **Area:** choosing a reviewer
- **Test:** `test_customers_submitting_at_the_same_moment_all_succeed_and_are_shared`
- **Expected:** The behaviour in the title.
- **Actual:** As expected.
- **Status:** Passed

### AI-TC-03: Only open requests count as workload

- **Area:** choosing a reviewer
- **Test:** `test_only_open_requests_count_as_workload`
- **Expected:** The behaviour in the title.
- **Actual:** As expected. 4 variations checked.
- **Status:** Passed

### AI-TC-04: A reviewer who cannot work is never chosen

- **Area:** choosing a reviewer
- **Test:** `test_a_reviewer_who_cannot_work_is_never_chosen`
- **Expected:** The behaviour in the title.
- **Actual:** As expected. 4 variations checked.
- **Status:** Passed

### AI-TC-05: New reviewer gets work only after changing the temporary password

- **Area:** choosing a reviewer
- **Test:** `test_new_reviewer_gets_work_only_after_changing_the_temporary_password`
- **Expected:** The behaviour in the title.
- **Actual:** As expected.
- **Status:** Passed

### AI-TC-06: Waiting requests never cross banks

- **Area:** banks stay separate
- **Test:** `test_waiting_requests_never_cross_banks`
- **Expected:** The behaviour in the title.
- **Actual:** As expected.
- **Status:** Passed

### AI-TC-07: One bank turning it off does not affect another

- **Area:** banks stay separate
- **Test:** `test_one_bank_turning_it_off_does_not_affect_another`
- **Expected:** The behaviour in the title.
- **Actual:** As expected.
- **Status:** Passed

### AI-TC-08: The longest waiting request is assigned first

- **Area:** waiting requests
- **Test:** `test_the_longest_waiting_request_is_assigned_first`
- **Expected:** The behaviour in the title.
- **Actual:** As expected.
- **Status:** Passed

### AI-TC-09: Requests that are not waiting for review are not touched

- **Area:** waiting requests
- **Test:** `test_requests_that_are_not_waiting_for_review_are_not_touched`
- **Expected:** The behaviour in the title.
- **Actual:** As expected. 5 variations checked.
- **Status:** Passed

### AI-TC-10: Waiting does not move the review deadline

- **Area:** waiting requests
- **Test:** `test_waiting_does_not_move_the_review_deadline`
- **Expected:** The behaviour in the title.
- **Actual:** As expected.
- **Status:** Passed

### AI-TC-11: Two workers at once assign each request once

- **Area:** waiting requests
- **Test:** `test_two_workers_at_once_assign_each_request_once`
- **Expected:** Two copies of the background worker run at the same time. Both should finish, and each request gets one reviewer.
- **Actual:** One worker stopped its round with an error (StaleDataError). See AI-001.
- **Status:** **Failed**

### AI-TC-12: One request changing at the same moment does not stop the others

- **Area:** waiting requests
- **Test:** `test_one_request_changing_at_the_same_moment_does_not_stop_the_others`
- **Expected:** Only the request that changed is skipped. The other waiting requests are assigned.
- **Actual:** The whole round stopped with an error (StaleDataError), so no request was assigned until the next round. See AI-001.
- **Status:** **Failed**

### AI-TC-13: The one shot worker also assigns waiting requests

- **Area:** waiting requests
- **Test:** `test_the_one_shot_worker_also_assigns_waiting_requests`
- **Expected:** The waiting request gets the available reviewer.
- **Actual:** The request stayed unassigned. See AI-002.
- **Status:** **Failed**

### AI-TC-14: Staff can replace the automatic choice and it stays

- **Area:** staff decisions win
- **Test:** `test_staff_can_replace_the_automatic_choice_and_it_stays`
- **Expected:** The behaviour in the title.
- **Actual:** As expected.
- **Status:** Passed

### AI-TC-15: Staff can still give a request to someone who is away

- **Area:** staff decisions win
- **Test:** `test_staff_can_still_give_a_request_to_someone_who_is_away`
- **Expected:** The behaviour in the title.
- **Actual:** As expected.
- **Status:** Passed

### AI-TC-16: Unassigning before submission does not block automatic assignment

- **Area:** staff decisions win
- **Test:** `test_unassigning_before_submission_does_not_block_automatic_assignment`
- **Expected:** The behaviour in the title.
- **Actual:** As expected.
- **Status:** Passed

### AI-TC-17: Invalid availability is refused

- **Area:** availability
- **Test:** `test_invalid_availability_is_refused`
- **Expected:** The behaviour in the title.
- **Actual:** As expected. 5 variations checked.
- **Status:** Passed

### AI-TC-18: Availability needs a signed in user

- **Area:** availability
- **Test:** `test_availability_needs_a_signed_in_user`
- **Expected:** The behaviour in the title.
- **Actual:** As expected.
- **Status:** Passed

### AI-TC-19: Other roles cannot set availability

- **Area:** availability
- **Test:** `test_other_roles_cannot_set_availability`
- **Expected:** The behaviour in the title.
- **Actual:** As expected. 3 variations checked.
- **Status:** Passed

### AI-TC-20: A refused combined change changes nothing

- **Area:** availability
- **Test:** `test_a_refused_combined_change_changes_nothing`
- **Expected:** The behaviour in the title.
- **Actual:** As expected.
- **Status:** Passed

### AI-TC-21: Going away keeps the reviewers access to current work

- **Area:** availability
- **Test:** `test_going_away_keeps_the_reviewers_access_to_current_work`
- **Expected:** The behaviour in the title.
- **Actual:** As expected.
- **Status:** Passed

### AI-TC-22: The customer never sees who reviews the request

- **Area:** privacy
- **Test:** `test_the_customer_never_sees_who_reviews_the_request`
- **Expected:** The behaviour in the title.
- **Actual:** As expected.
- **Status:** Passed

### AI-TC-23: Only the chosen reviewer can open the request

- **Area:** privacy
- **Test:** `test_only_the_chosen_reviewer_can_open_the_request`
- **Expected:** The behaviour in the title.
- **Actual:** As expected.
- **Status:** Passed

### AI-TC-24: The audit log stays verifiable

- **Area:** privacy
- **Test:** `test_the_audit_log_stays_verifiable`
- **Expected:** The behaviour in the title.
- **Actual:** As expected.
- **Status:** Passed
