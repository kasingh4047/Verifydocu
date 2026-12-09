# Test cases: Sneha Rajesh Patil (synthetic, made-up identity)

Request: KYC-261120-TXM4JX · reviewer: demo-reviewer
Declared details: Sneha Rajesh Patil · DOB 22/08/1995 · Flat 12 Sai Krupa Residency, Kothrud, Pune, Maharashtra - 411038

## 1. Upload check (each should be BLOCKED at upload, with a message)

| File | Upload into | Expected message |
|---|---|---|
| UPLOAD-FAIL_1_licence_uploaded_as_PAN.jpg | PAN card | Wrong document type ("This appears to be a driving licence, not a PAN card…") |
| UPLOAD-FAIL_2_blurred_pan.jpg | PAN card | Too blurry |
| UPLOAD-FAIL_3_dark_aadhaar.jpg | Aadhaar card | Too dark |
| UPLOAD-FAIL_4_blank_page_passport.jpg | Passport | Blank page |
| UPLOAD-FAIL_5_tiny_pan.jpg | PAN card | Too small |

Submit stays blocked while any slot holds a failed upload. Replace it with the PASS file.

## 2. Verification checks (accepted at upload; results appear for the reviewer after submit)

Only one file per slot can be submitted, so pick one run:

**Run A, all pass:** PASS_1 … PASS_4. Expect name, DOB and address PASSED on every document
(the passport may show a mild "low resolution" warning; it does not block).

**Run B, check failures:** use these in place of the PASS files for the same slot:

| File | Slot | Expected result after submit |
|---|---|---|
| CHECK-FAIL_1_name_mismatch_driving_licence.jpg | Driving licence | Name FAILED (Vikas Mohan Rane, ~41% similar) |
| CHECK-FAIL_2_dob_mismatch_pan.jpg | PAN card | Date of birth FAILED (05/12/1989) |
| CHECK-FAIL_3_expired_passport.jpg | Passport | Document expiry FAILED (expired 04/05/2023) |
| CHECK-FAIL_4_address_pin_mismatch_aadhaar.jpg | Aadhaar card | Address FAILED (PIN 411028 vs 411038) |

The system never approves or rejects on its own: the request goes to Pending Review and
the reviewer decides. A run-B request should need an override reason to approve.
