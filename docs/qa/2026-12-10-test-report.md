# DocuVerify test execution report

| | |
|---|---|
| Release | Reviewer SLA release candidate |
| Build | `6066a31` on `main`, plus the uncommitted AI testing agent and release tests |
| Execution date | 10 December 2026 |
| Environment | Windows 11 PC, Python 3.13, Chromium; temporary databases with synthetic data |

## Management summary

**Recommendation: CONDITIONAL GO, for demos and testing with synthetic data only.**

Reviewer SLA works: deadlines, labels, filters, sorting, settings and access rules behave as
specified, and no existing feature broke. Testing found four defects. None was rated critical.

The most important one is not in the new feature. Pillow, the package that opens customers'
uploaded images, has known security vulnerabilities. Updating it fixes them.

**Do not use this release with real customer data.** The Pillow update is needed first, and the
blocking items in `docs/PRODUCTION_READINESS.md` (such as virus scanning, two-step sign-in and
an independent security assessment) are still open.

## Features tested

- Reviewer SLA: deadlines, statuses, queue tabs, sorting, priority changes and corrections
- Review time limits in Settings
- Database upgrade `0010_review_sla`
- Verification queue table on laptop and phone screens
- Access rules, security and accessibility of the changed pages
- AI testing agent, with scripted AI replies
- All existing features (regression)

## Test execution summary

| Metric | Value |
| --- | --- |
| Total test cases | 58 |
| Executed | 56 |
| Passed | 51 |
| Failed | 5 |
| Blocked | 2 |
| Skipped | 0 |
| Not executed | 0 |
| Execution rate | 96.6% |
| Pass rate (of executed) | 91.1% |
| Fail rate (of executed) | 8.9% |
| Individual automated checks behind these cases | 372: 367 passed, 5 failed, 0 skipped |

A test case can be backed by many automated checks, so both counts are shown.

## Failed tests

| Test case | Scenario | What happened | Defect |
| --- | --- | --- | --- |
| TC-API-009 | New time limits do not relabel reviews that already have a deadline | The deadline stayed the same, but the label changed from On time to Due soon. | DEF-002 |
| TC-SEC-009 | Backend packages have no known vulnerabilities | Pillow 12.3.0 and cryptography 46.0.7 have known vulnerabilities. | DEF-001, DEF-004 |
| TC-A11Y-001 | The queue page has no serious accessibility problems | Low text contrast, menu list structure and button names. | DEF-003 |
| TC-A11Y-002 | The settings page has no serious accessibility problems | Low text contrast, menu list structure and button names. | DEF-003 |
| TC-A11Y-003 | The request page has no serious accessibility problems | Low text contrast, menu list structure and button names. | DEF-003 |

## Defects

| Severity | Open |
|---|---|
| Critical | 0 |
| High | 1 |
| Medium | 2 |
| Low | 1 |

### DEF-001: Image package with known vulnerabilities (High, fix first)

- **Cause type:** configuration. Not new in this release.
- **What is wrong:** Pillow 12.3.0 is installed. `pip-audit` lists 42 advisories for it, all fixed in
  13.0.0, including memory errors and ways to exhaust memory. Some entries may describe the same problem.
- **Why it matters:** Pillow opens images uploaded by customers. The app accepts only JPEG and PNG
  images, so many of the advisories should not apply. Each one was not checked separately.
- **Root cause:** `backend/pyproject.toml` line 16 allows `pillow>=11,<13`, which blocks the fixed version.
- **Suggested fix:** change it to `pillow>=13,<14` and reinstall. The 171 document, quality and
  document-reading tests passed with Pillow 13.0.0 in a separate trial.

### DEF-002: "Due soon" label changes when a bank changes its time limits (Medium)

- **Cause type:** application defect, new in this release.
- **Steps:** a Normal request has about 23 of its 24 hours left and shows On time. An admin changes the
  Normal limit to 120 hours.
- **Expected:** nothing changes. Settings says changes apply to new submissions only.
- **Actual:** the deadline stays the same, but the request shows Due soon with about 23 hours left.
  Reducing the limit has the opposite effect: the warning comes too late.
- **Root cause:** `status_of` and `queue_conditions` in `backend/app/services/sla.py` work out the
  due-soon window from the bank's current limit instead of the request's own limit.
- **Impact:** wrong labels, Due soon tab and number until the older requests are decided. Deadlines and
  Overdue stay correct.
- **Suggested fix:** use the request's own time, from `review_started_at` to `review_due_at`, in both places.

### DEF-003: Accessibility problems on shared page parts (Medium)

- **Cause type:** application defect. Mostly older; the new Overdue label has the same contrast problem.
- **What is wrong:** small grey and red text has a contrast of 3.75 to 4.43 (the minimum is 4.5); the
  side menu's list structure is wrong for screen readers; some buttons have a spoken name that does
  not match their visible text.
- **Impact:** harder to use for people with low vision, a screen reader or voice control.
- **Suggested fix:** slightly darker or lighter text colours in `theme`, menu links inside list items,
  and button names that include the visible text.

### DEF-004: Encryption package with known vulnerabilities (Low)

- **Cause type:** configuration. Not new in this release.
- **What is wrong:** `cryptography` 46.0.7 has known vulnerabilities, fixed by 50.0.0. The project allows
  only versions below 47.
- **Impact:** low. The main advisories are about certificate checking and PKCS#7, which the app does not
  use. It uses this package to encrypt stored documents.
- **Suggested fix:** allow version 50, and check that existing encrypted documents still open.
  This was not tried.

## Failures that were not defects

- **KYC journey browser test (environment).** It failed once, because the document check took more than
  20 seconds while the 20-minute backend test run was using the same PC. It then passed on its own.
  It does show that uploads are slow to check on a busy machine.
- **Release test scripts (test script).** Some tests had mistakes in their first run, such as saving
  settings that had not changed. They were corrected and run again.

## Performance

Verification queue with 511 requests, 30 seconds each, on this PC:

| Users at once | Queue, 95% under | Request, 95% under | Errors |
|---|---|---|---|
| 1 | 49 ms | 8 ms | 0 |
| 10 | 504 ms | 100 ms | 0 |

Both meet the proposed limits of 1 second and 0.5 seconds. No targets have been agreed. The total
number of answers per second did not rise from 1 user to 10 (about 45 and 41), so one server process
is already at its limit, and more users would wait longer.

## Automation coverage

| Area | Test cases | Automated | Share |
| --- | --- | --- | --- |
| All | 58 | 54 | 93.1% |
| UI and accessibility | 16 | 16 | 100.0% |
| API, security and data | 27 | 25 | 92.6% |
| Regression | 11 | 11 | 100.0% |

This is the share of test cases that are automated. Code coverage was not measured.

## Requirement traceability

| Requirement | Description | Test cases | Automated | Result | Risk |
| --- | --- | --- | --- | --- | --- |
| REQ-01 | Each submitted request gets a review deadline from its priority (4, 8, 24 or 72 hours by default) | TC-API-001, TC-INT-001, TC-INT-003, TC-DB-001 | 4 of 4 | 4 passed | High |
| REQ-02 | Requests show On time, Due soon (last quarter of the time) or Overdue | TC-API-001, TC-API-009, TC-UI-001, TC-UI-004, TC-E2E-001, TC-INT-004 | 6 of 6 | 5 passed, 1 failed | High |
| REQ-03 | The queue can be filtered by Overdue and Due soon, and sorted by deadline | TC-SMK-002, TC-API-003, TC-API-004, TC-API-008, TC-SEC-003, TC-SEC-007, TC-UI-002, TC-UI-003, TC-A11Y-004 | 9 of 9 | 9 passed | Medium |
| REQ-04 | Changing the priority recalculates the deadline from the original submission | TC-API-005, TC-SEC-005, TC-E2E-001 | 3 of 3 | 3 passed | Medium |
| REQ-05 | Bank admins set the time limits: whole hours from 1 to 720, in priority order, recorded in the audit log | TC-API-006, TC-API-007, TC-SEC-004, TC-UI-007, TC-E2E-002, TC-DB-001 | 6 of 6 | 6 passed | High |
| REQ-06 | New time limits apply to new submissions only | TC-API-009, TC-INT-003 | 2 of 2 | 1 failed, 1 passed | Medium |
| REQ-07 | The clock stops at a decision or correction and restarts on resubmission | TC-API-002, TC-UI-004, TC-E2E-003, TC-INT-001, TC-INT-002 | 5 of 5 | 5 passed | High |
| REQ-08 | Existing databases upgrade without losing data | TC-DB-002 | 1 of 1 | 1 passed | High |
| REQ-09 | The queue table fits a laptop screen | TC-UI-005, TC-UI-006 | 2 of 2 | 2 passed | Low |
| REQ-10 | Only the right people see and change reviews, settings and other banks' data | TC-SMK-003, TC-SEC-001, TC-SEC-002, TC-SEC-003, TC-SEC-004, TC-SEC-005, TC-SEC-006, TC-SEC-007, TC-SEC-008, TC-DB-001 | 10 of 10 | 10 passed | High |
| REQ-11 | The changed pages meet WCAG 2.1 A and AA for serious problems | TC-A11Y-001, TC-A11Y-002, TC-A11Y-003, TC-A11Y-004 | 4 of 4 | 3 failed, 1 passed | Medium |
| REQ-12 | The queue stays fast with many requests (proposed limits, none agreed yet) | TC-PERF-001, TC-PERF-002 | 2 of 2 | 2 passed | Medium |
| REQ-13 | Existing features still work | TC-SMK-001, TC-SMK-002, TC-SMK-003, TC-E2E-003, TC-REG-001, TC-REG-002, TC-REG-003, TC-REG-004, TC-REG-005, TC-REG-006, TC-REG-007, TC-REG-008, TC-REG-009, TC-REG-010, TC-REG-011 | 15 of 15 | 15 passed | High |
| REQ-14 | GitHub runs the tests on every push | TC-CI-001 | 0 of 1 | 1 blocked | Medium |
| REQ-15 | The AI testing agent tests backend changes safely within its cost limit | TC-AI-001, TC-AI-002 | 1 of 2 | 1 passed, 1 blocked | Medium |
| REQ-16 | Third-party packages have no known vulnerabilities | TC-SEC-009, TC-SEC-010 | 0 of 2 | 1 failed, 1 passed | High |

## Risks

| Risk | Level | What to do |
|---|---|---|
| Uploaded images are opened by a package with known vulnerabilities | High | Fix DEF-001 |
| The app is not approved for real customer data | High | Close the items in `docs/PRODUCTION_READINESS.md` |
| The GitHub pipeline has never run | Medium | Push, then check the first run |
| The real AI has not been tested | Low | Add an API key when wanted |
| Speed with many users is unknown | Medium | Agree targets, then test on the real server |

## Not covered, and suggested tests

- Automatic reviewer assignment, which was added after this test run.
- Firefox, Safari and Edge; only Chromium was used.
- The release suite on Linux, until GitHub runs it.
- More than 10 users, longer load tests, and many documents being checked at once.
- Manual testing with a screen reader, and an outside penetration test.
- An upgrade of a copy of a large, real-sized database.
- Automatic package vulnerability checks in the pipeline.
- No user stories, Figma screens or release notes were supplied. Requirements were taken from the code,
  the README and the Settings page text.

## Release recommendation

**CONDITIONAL GO**

| Check | Result |
|---|---|
| Open critical defects | 0 |
| Open high defects | 1 (DEF-001) |
| Security | Access rules passed; package updates needed |
| Performance | Within the proposed limits up to 10 users |

Conditions:

1. Use synthetic data only.
2. Fix DEF-001 and DEF-002, and run the tests again, before wider use.
3. Confirm that the first GitHub run passes.

## Test cases

### TC-SMK-001: The API is running

- **Module:** Platform
- **Type:** Smoke
- **Priority:** High
- **Precondition:** Seeded test database.
- **Test data:** Synthetic requests from support/seeded_server.py

**Steps**

1. Open /api/health

- **Expected:** The API answers with status 200.
- **Actual:** As expected.
- **Status:** Passed

### TC-SMK-002: A user can sign in and open the verification queue

- **Module:** Sign-in
- **Type:** Smoke
- **Priority:** High
- **Precondition:** Seeded test database.
- **Test data:** Synthetic requests from support/seeded_server.py

**Steps**

1. Open the sign-in page
2. Enter a valid username and password
3. Select Sign in
4. Open the verification queue

- **Expected:** The queue opens and lists requests.
- **Actual:** As expected.
- **Status:** Passed

### TC-SMK-003: A wrong password is refused

- **Module:** Sign-in
- **Type:** Negative
- **Priority:** High
- **Precondition:** Seeded test database.
- **Test data:** qa-admin with a wrong password

**Steps**

1. Open the sign-in page
2. Enter a valid username and a wrong password
3. Select Sign in

- **Expected:** The message 'Invalid username or password.' appears.
- **Actual:** As expected.
- **Status:** Passed

### TC-API-001: Status is right just before and after each limit

- **Module:** Review SLA
- **Type:** Boundary
- **Priority:** High
- **Precondition:** Signed in as a bank admin; seeded test database.
- **Test data:** Synthetic requests from support/seeded_server.py

**Steps**

1. Read requests that are 1 minute late, 15 minutes inside the due-soon window and 15 minutes outside it

- **Expected:** They are OVERDUE, DUE_SOON and ON_TIME.
- **Actual:** As expected.
- **Status:** Passed

### TC-API-002: A decided request has no review deadline

- **Module:** Review SLA
- **Type:** Functional
- **Priority:** High
- **Precondition:** Signed in as a bank admin; seeded test database.
- **Test data:** Synthetic requests from support/seeded_server.py

**Steps**

1. Read an approved request

- **Expected:** Its SLA status and deadline are empty.
- **Actual:** As expected.
- **Status:** Passed

### TC-API-003: Each tab's number matches its rows

- **Module:** Verification queue
- **Type:** API
- **Priority:** High
- **Precondition:** Signed in as a bank admin; seeded test database.
- **Test data:** Synthetic requests from support/seeded_server.py

**Steps**

1. Read the queue's tab counts
2. Open every tab and count its rows

- **Expected:** The numbers match, and the deadline tabs hold only matching requests.
- **Actual:** As expected.
- **Status:** Passed

### TC-API-004: Sorting by deadline works across pages

- **Module:** Verification queue
- **Type:** API
- **Priority:** High
- **Precondition:** Signed in as a bank admin; seeded test database.
- **Test data:** Synthetic requests from support/seeded_server.py

**Steps**

1. Sort by deadline with 4 rows a page
2. Read three pages

- **Expected:** The earliest deadline is first and no request repeats.
- **Actual:** As expected.
- **Status:** Passed

### TC-API-005: Changing the priority recalculates the deadline

- **Module:** Review SLA
- **Type:** API
- **Priority:** High
- **Precondition:** Signed in as a bank admin; seeded test database.
- **Test data:** Synthetic requests from support/seeded_server.py

**Steps**

1. Change a 5-hour-old Normal request to Urgent
2. Repeat with an old version number
3. Send an invalid priority
4. Change it back to Normal

- **Expected:** It becomes OVERDUE; the old version is refused (409), the invalid priority is refused (422), and the original deadline returns.
- **Actual:** As expected.
- **Status:** Passed

### TC-API-006: Smallest, largest and typical limits are accepted

- **Module:** Review time limits
- **Type:** Boundary
- **Priority:** High
- **Precondition:** Signed in as a bank admin; seeded test database.
- **Test data:** test-data.json: acceptedLimits (1, 720 and typical hours)

**Steps**

1. Save each set of limits

- **Expected:** Each set is saved (200).
- **Actual:** As expected. 3 of 3 automated checks passed.
- **Status:** Passed

### TC-API-007: Invalid limits are refused

- **Module:** Review time limits
- **Type:** Negative
- **Priority:** High
- **Precondition:** Signed in as a bank admin; seeded test database.
- **Test data:** test-data.json: rejectedLimits (0, -1, 721, decimal, text, empty, wrong order, unknown field)

**Steps**

1. Save each invalid set of limits
2. Read the settings again

- **Expected:** Each set is refused (422) and nothing changes.
- **Actual:** As expected. 9 of 9 automated checks passed.
- **Status:** Passed

### TC-API-008: Invalid queue filters are refused

- **Module:** Verification queue
- **Type:** Negative
- **Priority:** Medium
- **Precondition:** Signed in as a bank admin; seeded test database.
- **Test data:** test-data.json: rejectedQueueQueries

**Steps**

1. Request the queue with each invalid filter

- **Expected:** Each request is refused (422).
- **Actual:** As expected.
- **Status:** Passed

### TC-API-009: New time limits do not relabel reviews that already have a deadline

- **Module:** Review time limits
- **Type:** Functional
- **Priority:** Medium
- **Precondition:** Signed in as a bank admin; seeded test database.
- **Test data:** Synthetic requests from support/seeded_server.py

**Steps**

1. Find a Normal request with about 23 of its 24 hours left (On time)
2. Change the Normal limit from 24 to 120 hours
3. Read the request again

- **Expected:** The deadline and the On time label stay the same.
- **Actual:** The deadline stayed the same, but the label changed from On time to Due soon.
- **Status:** **Failed**

### TC-SEC-001: Signed-out users get nothing

- **Module:** Security
- **Type:** Security
- **Priority:** High
- **Precondition:** Signed out.
- **Test data:** Synthetic requests from support/seeded_server.py

**Steps**

1. Request the queue, a request, the settings and the audit log without signing in

- **Expected:** Every call is refused (401).
- **Actual:** As expected.
- **Status:** Passed

### TC-SEC-002: One bank cannot see or change another bank's reviews

- **Module:** Security
- **Type:** Security
- **Priority:** Critical
- **Precondition:** Signed in as an admin of another bank.
- **Test data:** Synthetic requests from support/seeded_server.py

**Steps**

1. Sign in to another bank
2. Open the queue
3. Read and change a request of the first bank by its ID

- **Expected:** Only the bank's own request is listed; the others are not found (404).
- **Actual:** As expected.
- **Status:** Passed

### TC-SEC-003: A reviewer sees only their own reviews

- **Module:** Security
- **Type:** Role access
- **Priority:** High
- **Precondition:** Signed in as a reviewer.
- **Test data:** Synthetic requests from support/seeded_server.py

**Steps**

1. Open the queue as a reviewer
2. Open a request assigned to nobody

- **Expected:** Only assigned requests are listed and counted; the other is not found (404).
- **Actual:** As expected.
- **Status:** Passed

### TC-SEC-004: Only a bank admin can change the time limits

- **Module:** Security
- **Type:** Role access
- **Priority:** High
- **Precondition:** Signed in as each role in turn.
- **Test data:** Synthetic requests from support/seeded_server.py

**Steps**

1. Save the settings as reviewer, executive, auditor and platform admin

- **Expected:** Every role is refused (403).
- **Actual:** As expected.
- **Status:** Passed

### TC-SEC-005: Only permitted roles change priority or open the queue

- **Module:** Security
- **Type:** Role access
- **Priority:** High
- **Precondition:** Signed in as each role in turn.
- **Test data:** Synthetic requests from support/seeded_server.py

**Steps**

1. Change a priority as reviewer and auditor
2. Open the queue as platform admin

- **Expected:** All are refused (403).
- **Actual:** As expected.
- **Status:** Passed

### TC-SEC-006: Changes sent from another website are refused

- **Module:** Security
- **Type:** Security
- **Priority:** High
- **Precondition:** Signed in as a bank admin; seeded test database.
- **Test data:** Synthetic requests from support/seeded_server.py

**Steps**

1. Send a settings and a priority change without an origin and from another website

- **Expected:** Both are refused (403) and nothing changes.
- **Actual:** As expected.
- **Status:** Passed

### TC-SEC-007: Hostile search text does no harm

- **Module:** Security
- **Type:** Security
- **Priority:** High
- **Precondition:** Signed in as a bank admin; seeded test database.
- **Test data:** test-data.json: hostileSearches

**Steps**

1. Search the queue for SQL fragments, wildcards and script tags

- **Expected:** No error, and no rows that do not match.
- **Actual:** As expected.
- **Status:** Passed

### TC-SEC-008: Code in a customer name never runs

- **Module:** Security
- **Type:** Security
- **Priority:** High
- **Precondition:** Signed in as a bank admin; seeded test database.
- **Test data:** <img src=x onerror=window.hacked=1>

**Steps**

1. Open the queue with a customer whose name is an HTML tag with a script

- **Expected:** The name is shown as text.
- **Actual:** As expected.
- **Status:** Passed

### TC-SEC-009: Backend packages have no known vulnerabilities

- **Module:** Security
- **Type:** Security
- **Priority:** High
- **Precondition:** Backend packages installed.
- **Test data:** Installed package versions

**Steps**

1. Run pip-audit on the installed packages

- **Expected:** No known vulnerabilities.
- **Actual:** Pillow 12.3.0 and cryptography 46.0.7 have known vulnerabilities.
- **Status:** **Failed**

### TC-SEC-010: Website packages have no known vulnerabilities

- **Module:** Security
- **Type:** Security
- **Priority:** High
- **Precondition:** Website packages installed.
- **Test data:** package-lock.json

**Steps**

1. Run npm audit on the packages used by the website

- **Expected:** No known vulnerabilities.
- **Actual:** As expected.
- **Status:** Passed

### TC-UI-001: The queue shows each status with the time left

- **Module:** Verification queue
- **Type:** UI
- **Priority:** High
- **Precondition:** Signed in as a bank admin; seeded test database.
- **Test data:** Synthetic requests from support/seeded_server.py

**Steps**

1. Open the queue

- **Expected:** The rows show 'Overdue · 3 h late', 'Due soon · 5 h left' and 'On time · 22 h left'.
- **Actual:** As expected.
- **Status:** Passed

### TC-UI-002: The Overdue and Due soon tabs list the right requests

- **Module:** Verification queue
- **Type:** UI
- **Priority:** High
- **Precondition:** Signed in as a bank admin; seeded test database.
- **Test data:** Synthetic requests from support/seeded_server.py

**Steps**

1. Open the Overdue tab
2. Open the Due soon tab

- **Expected:** Each tab lists as many rows as its number, all with that label.
- **Actual:** As expected.
- **Status:** Passed

### TC-UI-003: Sorting by review deadline

- **Module:** Verification queue
- **Type:** UI
- **Priority:** Medium
- **Precondition:** Signed in as a bank admin; seeded test database.
- **Test data:** Synthetic requests from support/seeded_server.py

**Steps**

1. Choose Review deadline under Sort by

- **Expected:** The most overdue request is first.
- **Actual:** As expected.
- **Status:** Passed

### TC-UI-004: The request page shows the review deadline

- **Module:** Request details
- **Type:** UI
- **Priority:** Medium
- **Precondition:** Signed in as a bank admin; seeded test database.
- **Test data:** Synthetic requests from support/seeded_server.py

**Steps**

1. Open an overdue request
2. Open an approved request

- **Expected:** The first shows its deadline; the second shows none.
- **Actual:** As expected.
- **Status:** Passed

### TC-UI-005: The page does not scroll sideways on a phone

- **Module:** Verification queue
- **Type:** UI
- **Priority:** Low
- **Precondition:** Signed in as a bank admin; seeded test database.
- **Test data:** Synthetic requests from support/seeded_server.py

**Steps**

1. Open the queue on a screen 390 pixels wide

- **Expected:** The page fits the screen.
- **Actual:** As expected.
- **Status:** Passed

### TC-UI-006: The table fits a laptop screen

- **Module:** Verification queue
- **Type:** UI
- **Priority:** Medium
- **Precondition:** Signed in as a bank admin; seeded test database.
- **Test data:** Synthetic requests from support/seeded_server.py

**Steps**

1. Open the queue on a screen 1340 pixels wide as reviewer and as admin

- **Expected:** The Review button is visible without scrolling sideways.
- **Actual:** As expected. 2 of 2 automated checks passed.
- **Status:** Passed

### TC-UI-007: The settings page refuses limits in the wrong order

- **Module:** Review time limits
- **Type:** UI
- **Priority:** Medium
- **Precondition:** Signed in as a bank admin; seeded test database.
- **Test data:** Synthetic requests from support/seeded_server.py

**Steps**

1. Enter 12 hours for Urgent
2. Enter 2 hours for Urgent
3. Select Save settings

- **Expected:** First a message appears and saving is off; then the settings are saved.
- **Actual:** As expected.
- **Status:** Passed

### TC-E2E-001: Raising the priority makes an old review overdue everywhere

- **Module:** Verification queue
- **Type:** End-to-end
- **Priority:** High
- **Precondition:** Signed in as a bank admin; seeded test database.
- **Test data:** Synthetic requests from support/seeded_server.py

**Steps**

1. Find a 5-hour-old Normal request
2. Change its priority to Urgent in the queue
3. Check the Overdue number
4. Open the request

- **Expected:** The queue, the number and the request page all show Overdue.
- **Actual:** As expected.
- **Status:** Passed

### TC-E2E-002: New limits are saved and recorded

- **Module:** Review time limits
- **Type:** End-to-end
- **Priority:** High
- **Precondition:** Signed in as a bank admin; seeded test database.
- **Test data:** Synthetic requests from support/seeded_server.py

**Steps**

1. Change Normal to 48 hours
2. Save
3. Reload the page
4. Read the audit log

- **Expected:** 48 is still shown, and the audit log has the old and new values.
- **Actual:** As expected.
- **Status:** Passed

### TC-E2E-003: Full KYC journey from request to approval

- **Module:** KYC workflow
- **Type:** End-to-end
- **Priority:** Critical
- **Precondition:** Live test server with real document reading.
- **Test data:** Synthetic PDF and PNG files

**Steps**

1. Create a request and send the customer link
2. Upload a wrong, a blurry and a good document as the customer
3. Submit
4. Ask for a correction
5. Submit again
6. Approve

- **Expected:** Each step works and the request ends as Approved.
- **Actual:** As expected. Passed only when run again; see the notes.
- **Status:** Passed

### TC-A11Y-001: The queue page has no serious accessibility problems

- **Module:** Verification queue
- **Type:** Accessibility
- **Priority:** Medium
- **Precondition:** Signed in as a bank admin; seeded test database.
- **Test data:** Synthetic requests from support/seeded_server.py

**Steps**

1. Open the queue
2. Scan it with axe

- **Expected:** No serious or critical WCAG 2.1 A or AA problems.
- **Actual:** Low text contrast, menu list structure and button names.
- **Status:** **Failed**

### TC-A11Y-002: The settings page has no serious accessibility problems

- **Module:** Review time limits
- **Type:** Accessibility
- **Priority:** Medium
- **Precondition:** Signed in as a bank admin; seeded test database.
- **Test data:** Synthetic requests from support/seeded_server.py

**Steps**

1. Open Settings
2. Scan it with axe

- **Expected:** No serious or critical WCAG 2.1 A or AA problems.
- **Actual:** Low text contrast, menu list structure and button names.
- **Status:** **Failed**

### TC-A11Y-003: The request page has no serious accessibility problems

- **Module:** Request details
- **Type:** Accessibility
- **Priority:** Medium
- **Precondition:** Signed in as a bank admin; seeded test database.
- **Test data:** Synthetic requests from support/seeded_server.py

**Steps**

1. Open a request
2. Scan it with axe

- **Expected:** No serious or critical WCAG 2.1 A or AA problems.
- **Actual:** Low text contrast, menu list structure and button names.
- **Status:** **Failed**

### TC-A11Y-004: The queue tabs work with the keyboard alone

- **Module:** Verification queue
- **Type:** Accessibility
- **Priority:** Medium
- **Precondition:** Signed in as a bank admin; seeded test database.
- **Test data:** Synthetic requests from support/seeded_server.py

**Steps**

1. Move to the tabs
2. Press the right arrow, then Enter

- **Expected:** The Overdue tab opens.
- **Actual:** As expected.
- **Status:** Passed

### TC-INT-001: The clock keeps running through checks and assignment, and stops at the decision

- **Module:** Review SLA
- **Type:** Functional
- **Priority:** High
- **Precondition:** Signed in as a bank admin; seeded test database.
- **Test data:** Synthetic requests from support/seeded_server.py

**Steps**

1. Submit a request with no reviewer
2. Assign a reviewer
3. Reject it

- **Expected:** Assignment does not move the deadline; the decision removes it.
- **Actual:** As expected.
- **Status:** Passed

### TC-INT-002: A correction stops the clock and resubmission restarts it

- **Module:** Review SLA
- **Type:** Functional
- **Priority:** High
- **Precondition:** Signed in as a bank admin; seeded test database.
- **Test data:** Synthetic requests from support/seeded_server.py

**Steps**

1. Return an overdue request for correction
2. Submit it again

- **Expected:** The status is empty, then On time.
- **Actual:** As expected.
- **Status:** Passed

### TC-INT-003: New limits set the deadline of new submissions only

- **Module:** Review time limits
- **Type:** Functional
- **Priority:** High
- **Precondition:** Signed in as a bank admin; seeded test database.
- **Test data:** Synthetic requests from support/seeded_server.py

**Steps**

1. Submit a request
2. Change Normal from 24 to 48 hours
3. Submit another request

- **Expected:** The first has 24 hours and the second 48.
- **Actual:** As expected.
- **Status:** Passed

### TC-INT-004: Status moves from On time to Due soon to Overdue

- **Module:** Review SLA
- **Type:** Functional
- **Priority:** High
- **Precondition:** Signed in as a bank admin; seeded test database.
- **Test data:** Synthetic requests from support/seeded_server.py

**Steps**

1. Move a submission back by 17, 19 and 25 hours

- **Expected:** The status is On time, Due soon, then Overdue.
- **Actual:** As expected.
- **Status:** Passed

### TC-DB-001: The stored data follows every deadline rule

- **Module:** Database
- **Type:** Database
- **Priority:** High
- **Precondition:** Signed in as a bank admin; seeded test database.
- **Test data:** Synthetic requests from support/seeded_server.py

**Steps**

1. Run sql/sla-checks.sql after all the other release tests

- **Expected:** All 7 checks return no rows.
- **Actual:** As expected.
- **Status:** Passed

### TC-DB-002: Upgrading adds deadlines and keeps the data

- **Module:** Database
- **Type:** Database
- **Priority:** High
- **Precondition:** Signed in as a bank admin; seeded test database.
- **Test data:** Synthetic requests from support/seeded_server.py

**Steps**

1. Create a database at the previous version
2. Upgrade it
3. Downgrade it

- **Expected:** Open reviews get a deadline, decided ones do not, and no comment is lost.
- **Actual:** As expected. 2 of 2 automated checks passed.
- **Status:** Passed

### TC-PERF-001: The queue with 500 requests and 1 user

- **Module:** Verification queue
- **Type:** Performance
- **Priority:** Medium
- **Precondition:** Signed in as a bank admin; seeded test database.
- **Test data:** 511 requests; 1 user

**Steps**

1. Load the Overdue tab and a request again and again for 30 seconds

- **Expected:** 95% of queue loads take under 1 second and request loads under 0.5 seconds, with no errors.
- **Actual:** As expected. 2 of 2 automated checks passed.
- **Status:** Passed

### TC-PERF-002: The queue with 500 requests and 10 users at once

- **Module:** Verification queue
- **Type:** Performance
- **Priority:** Medium
- **Precondition:** Signed in as a bank admin; seeded test database.
- **Test data:** 511 requests; 10 users

**Steps**

1. Load the Overdue tab and a request again and again for 30 seconds with 10 users

- **Expected:** 95% of queue loads take under 1 second and request loads under 0.5 seconds, with no errors.
- **Actual:** As expected.
- **Status:** Passed

### TC-REG-001: Existing sign-in and security features

- **Module:** Sign-in and security
- **Type:** Regression
- **Priority:** High
- **Precondition:** Isolated test database.
- **Test data:** Synthetic data from the existing tests

**Steps**

1. Run the existing automated tests for this area

- **Expected:** All tests pass.
- **Actual:** As expected. 25 of 25 automated checks passed.
- **Status:** Passed

### TC-REG-002: Existing customers and requests features

- **Module:** Customers and requests
- **Type:** Regression
- **Priority:** High
- **Precondition:** Isolated test database.
- **Test data:** Synthetic data from the existing tests

**Steps**

1. Run the existing automated tests for this area

- **Expected:** All tests pass.
- **Actual:** As expected. 6 of 6 automated checks passed.
- **Status:** Passed

### TC-REG-003: Existing kyc management features

- **Module:** KYC management
- **Type:** Regression
- **Priority:** High
- **Precondition:** Isolated test database.
- **Test data:** Synthetic data from the existing tests

**Steps**

1. Run the existing automated tests for this area

- **Expected:** All tests pass.
- **Actual:** As expected. 8 of 8 automated checks passed.
- **Status:** Passed

### TC-REG-004: Existing document upload features

- **Module:** Document upload
- **Type:** Regression
- **Priority:** High
- **Precondition:** Isolated test database.
- **Test data:** Synthetic data from the existing tests

**Steps**

1. Run the existing automated tests for this area

- **Expected:** All tests pass.
- **Actual:** As expected. 26 of 26 automated checks passed.
- **Status:** Passed

### TC-REG-005: Existing upload quality and document type features

- **Module:** Upload quality and document type
- **Type:** Regression
- **Priority:** High
- **Precondition:** Isolated test database.
- **Test data:** Synthetic data from the existing tests

**Steps**

1. Run the existing automated tests for this area

- **Expected:** All tests pass.
- **Actual:** As expected. 88 of 88 automated checks passed.
- **Status:** Passed

### TC-REG-006: Existing document reading and checks features

- **Module:** Document reading and checks
- **Type:** Regression
- **Priority:** High
- **Precondition:** Isolated test database.
- **Test data:** Synthetic data from the existing tests

**Steps**

1. Run the existing automated tests for this area

- **Expected:** All tests pass.
- **Actual:** As expected. 62 of 62 automated checks passed.
- **Status:** Passed

### TC-REG-007: Existing review and compliance features

- **Module:** Review and compliance
- **Type:** Regression
- **Priority:** High
- **Precondition:** Isolated test database.
- **Test data:** Synthetic data from the existing tests

**Steps**

1. Run the existing automated tests for this area

- **Expected:** All tests pass.
- **Actual:** As expected. 17 of 17 automated checks passed.
- **Status:** Passed

### TC-REG-008: Existing reports and operations features

- **Module:** Reports and operations
- **Type:** Regression
- **Priority:** Medium
- **Precondition:** Isolated test database.
- **Test data:** Synthetic data from the existing tests

**Steps**

1. Run the existing automated tests for this area

- **Expected:** All tests pass.
- **Actual:** As expected. 12 of 12 automated checks passed.
- **Status:** Passed

### TC-REG-009: Existing dashboard features

- **Module:** Dashboard
- **Type:** Regression
- **Priority:** Medium
- **Precondition:** Isolated test database.
- **Test data:** Synthetic data from the existing tests

**Steps**

1. Run the existing automated tests for this area

- **Expected:** All tests pass.
- **Actual:** As expected. 10 of 10 automated checks passed.
- **Status:** Passed

### TC-REG-010: Existing platform, settings and upgrades features

- **Module:** Platform, settings and upgrades
- **Type:** Regression
- **Priority:** High
- **Precondition:** Isolated test database.
- **Test data:** Synthetic data from the existing tests

**Steps**

1. Run the existing automated tests for this area

- **Expected:** All tests pass.
- **Actual:** As expected. 27 of 27 automated checks passed.
- **Status:** Passed

### TC-REG-011: Existing bank workflow and administration features

- **Module:** Bank workflow and administration
- **Type:** Regression
- **Priority:** High
- **Precondition:** Isolated test database.
- **Test data:** Synthetic data from the existing tests

**Steps**

1. Run the existing automated tests for this area

- **Expected:** All tests pass.
- **Actual:** As expected. 2 of 2 automated checks passed.
- **Status:** Passed

### TC-AI-001: The agent's safety, cost limit and reporting rules

- **Module:** AI testing agent
- **Type:** Functional
- **Priority:** High
- **Precondition:** No API key needed.
- **Test data:** Scripted AI replies

**Steps**

1. Run the agent's own tests with scripted AI replies

- **Expected:** All tests pass.
- **Actual:** As expected. 30 of 30 automated checks passed.
- **Status:** Passed

### TC-AI-002: The agent tests a change with the real AI

- **Module:** AI testing agent
- **Type:** Integration
- **Priority:** Medium
- **Precondition:** API key and credit.
- **Test data:** A backend change

**Steps**

1. Add the API key to GitHub
2. Push a backend change
3. Read the run summary

- **Expected:** The summary lists the tests written and any findings.
- **Actual:** No Anthropic API key is set up.
- **Status:** Blocked

### TC-CI-001: GitHub runs every job on a push

- **Module:** CI pipeline
- **Type:** Integration
- **Priority:** High
- **Precondition:** Code pushed to GitHub.
- **Test data:** The release commits

**Steps**

1. Push to main
2. Open the Actions tab

- **Expected:** All jobs finish, and the agent's job is skipped if there is no key.
- **Actual:** The commits have not been pushed to GitHub.
- **Status:** Blocked

