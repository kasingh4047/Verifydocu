DocuVerify Synthetic Document Test Dataset
===========================================

Contains 25 fictional PNG test images (5 each):
- Aadhaar
- PAN
- Passport
- Driving Licence
- Address Proof

All images are synthetic document mockups and are prominently marked:
"SYNTHETIC SAMPLE - NOT VALID" / "NOT AN OFFICIAL DOCUMENT".

Use only for development and test validation. These are NOT genuine identity
documents and must never be used for real identity verification or onboarding.

The CSV manifest lists:
- selected document type
- actual document type
- condition
- expected type-classification result
- expected quality result
- customer-facing message

Important:
- PASS/FAIL/WARNING values are expected test outcomes, not measured outputs.
- Address-proof acceptance is policy-dependent; bank statements may be valid
  if the bank's configured policy accepts them.
- Rotation may be auto-corrected by an implementation; if so, re-run quality
  checks on the corrected image and record the actual result.
