# DocuVerify field map: what is read from each document

For compliance and operations review. It lists, per document type, which fields DocuVerify
reads, how it finds them on a real card, and how each field is used. The rules are in
`backend/app/verification/fields.py` (extraction), `classify.py` (document type) and
`checks.py` (validation and matching).

**Limits.** Fields are read by OCR (English only) or from a PDF's text layer. Every value is
a suggestion for the reviewer, with a confidence and a method (`label`, `layout`, `mrz`,
`pattern`, `age`, `heuristic`); nothing here confirms that a document is genuine. The rules
follow the published layouts of each card. They have been tested on synthetic specimens and
on a handful of real-card images and uploads (in memory, with masked output; no values were
kept). That is a spot check, not a measured accuracy figure.

Layouts were checked against published sample images of a PAN (old personal and business
designs), a passport data page and an e-Aadhaar letter (layout only; no values were copied).
No driving-licence sample was available, so the licence rules follow the Sarathi smart-card format.

## How fields are found

| Method | Meaning | Confidence |
| --- | --- | --- |
| `label` | Value printed next to or under its label ("Name", "Date of Birth", "Father's Name") | high |
| `layout` | Position on a known layout (Aadhaar front: name just above the DOB; old PAN: name, father's name, DOB in order) | medium-high |
| `mrz` | Passport machine-readable zone, with check digits | high when check digits pass |
| `pattern` | Number format (PAN, Aadhaar, EPIC, licence number) or a date without a label | medium |
| `age` | Voter ID "Age as on 1.1.YYYY": year of birth estimated, compared within one year | low |
| `heuristic` | Unlabelled guess; always flagged for the reviewer, never used on Aadhaar or passport | low |

Forms are read row by row: label and value are paired by their position on the page, so
two-column cards ("NAME" in one column, "Ananya Rao" in the other) are handled. When rows
merge side-by-side columns (an e-Aadhaar letter's card front | card back), OCR's own reading
order is tried as well; for Aadhaar it is tried first.

OCR robustness, for real photos and scans:

- A weak read (few words or low confidence) is retried cropped with local thresholds, and on
  the brightest colour channel, which turns a coloured card background (blue, pink, green)
  near-white. The reading with the most confidently-read text wins; the same measure picks the
  page orientation.
- A scanner page holding a photographed card is OCR'd on the photo region at high resolution.
- Common OCR slips in labels are tolerated: "DOB" read as DOS / D0B / DO8 (only when a date
  follows), "Date of Issue" read as "Dateofissue".
- Regional-script lines that English OCR turns into strokes ("ILILI LI LIL") are never taken
  as a name.

## PAN card

| Field | Real-card source | Used for |
| --- | --- | --- |
| PAN | 10 characters, 4th letter the holder type (P = person, C = company, ...) | format check, duplicate detection (keyed fingerprint) |
| Name | "Name" label (new cards); first line under "GOVT. OF INDIA" (old cards, no labels) | match vs customer-declared and bank record |
| Father's name | "Father's Name" label; second line under the header on old cards | shown to reviewer |
| Date of birth | "Date of Birth" label; the date on old cards | match vs declared and bank record |

One side only; no address (PAN is not proof of address). On older cards the header is split
across one row ("INCOME TAX DEPARTMENT" | "GOVT. OF INDIA") and the "Permanent Account Number"
label sits above the number.

**Business PANs** (4th character not "P": C company, F firm, T trust, ...) show the entity name
and its **date of incorporation**, with no father's name. The date is recorded as
`date_of_incorporation` and is never compared as a date of birth.

## Aadhaar card (front and back)

| Field | Real-card source | Used for |
| --- | --- | --- |
| Aadhaar number | 12 digits in groups of 4, Verhoeff check digit; masked forms (XXXX XXXX 1234) accepted | format check; stored only masked, compared only as a keyed fingerprint |
| VID | 16 digits after "VID" | shown masked (last 4 digits) |
| Name | Front has **no "Name" label**: the English line just above the DOB / Year of Birth line. e-Aadhaar letter: the first name-like line after "To" (the letter's INFORMATION column and template wording are skipped) | match |
| Date / year of birth | "DOB" (bilingual label) or "Year of Birth" on older cards | match (year only for older cards) |
| Gender | "MALE" / "FEMALE" / "TRANSGENDER" (bilingual) | shown to reviewer |
| Relation | "S/O", "D/O", "W/O", "C/O" at the start of the address (back) | shown; removed from the address before matching |
| Address, PIN | Back: "Address:" followed by several lines up to the PIN code | match vs declared and bank address |

The address is on the **back**. A front-only upload gets a tip ("Add back side"); the
customer or staff can add the back, and both sides are stored together as one two-page
version. Full Aadhaar numbers are never stored or displayed.

## Passport (data page and last page)

| Field | Real-card source | Used for |
| --- | --- | --- |
| Passport number, nationality, DOB, expiry, sex | Machine-readable zone (2 x 44 characters) with check digits | format and expiry checks, match |
| Name | "Surname" + "Given Name(s)" (combined), or the MRZ | match |
| Place of birth, place and date of issue | Labelled fields on the data page | shown to reviewer |
| Father / legal guardian, mother, spouse | Last page labels | shown to reviewer |
| Address, file number | Last page | address match; shown |

The address is on the **last page** ("Add last page"). When the bank also asked for a
separate address proof, no tip is shown.

The data page is a grid: small bilingual labels sit above their values, several per row
("Nationality | Sex | Date of Birth" over "INDIAN | F | DD/MM/YYYY"). Each label is paired with
the value in the same column, so issue and expiry dates on one row are not confused. A
check-digit-valid MRZ outranks the printed labels; an MRZ that fails its check digits (often a
stray OCR character) is kept only as a low-confidence value, and its nationality is dropped
unless it is three letters. OCR often
reads Z as 2 (or O as 0, S as 5) in the passport number; the first character is corrected only
when the MRZ check digit then agrees.

## Driving licence (smart card)

| Field | Real-card source | Used for |
| --- | --- | --- |
| Licence number | State code + RTO + year + 7 digits (`TS09 20190012345`; spaces, hyphens or slashes) | format check, duplicates |
| Name, date of birth | "Name", "Date of Birth" | match |
| S/D/W of | "Son/Daughter/Wife of" | shown |
| Validity | "Validity (NT)" (non-transport, used as expiry) and "Validity (TR)" (transport) kept apart | expiry check |
| Issue date, vehicle classes | "Issue Date" / "DOI"; COV codes (MCWG, LMV, HMV, TRANS, ...) | shown |
| Address | "Address" label, several lines up to the PIN | address match |

Layouts vary by state; the back side can be added.

## Voter ID (EPIC)

| Field | Real-card source | Used for |
| --- | --- | --- |
| EPIC number | 3 letters + 7 digits | format check, duplicates |
| Name | "Elector's Name" | match |
| Relation | "Father's / Husband's / Mother's Name" | shown |
| Sex | "Sex" / "Gender" | shown |
| Date of birth | "Date of Birth", or "Age as on 1.1.YYYY" on older cards (year estimated, matched within one year) | match |
| Address | Back side, several lines up to the PIN | address match |

## Address proof (utility bill, bank statement)

| Field | Source | Used for |
| --- | --- | --- |
| Name | "Account Holder", "Customer Name", "Consumer Name", "Name" | match |
| Address, PIN | "Service / Billing / Residential Address", "Postal Code" / "PIN" | address match |
| Issue date | "Issue Date", "Bill Date", "Statement Date"; else the latest date | recency check (default 90 days, per bank) |

Which documents are accepted as address proof is bank policy and is not enforced here.

## Matching rules

| Check | Rule |
| --- | --- |
| Name | Similarity of normalised names; a missing middle name is tolerated (passes), a missing part plus a small OCR slip in the rest gives a warning. Initials versus a written-out name ("A T K" vs "A Tharun Kumar") are not expanded: the reviewer decides. Pass >= 90%, warning >= 75% (per bank). |
| Date of birth | Exact; year only for Aadhaar year-of-birth; within one year for Voter ID ages. |
| Address | PIN codes compared first: different PINs (both present) = failed. Otherwise pass when at least 60% of the given address's words appear on the document; else a warning to compare manually (address formats vary too much to fail on wording). |

## Not yet covered

- Regional-language text (OCR is English only): regional-only cards and names are not read.
- The Aadhaar secure QR code and DigiLocker / offline e-KYC data, which would give exact,
  signed values without OCR.
- Father's name, gender and place of birth are shown but not compared (no reference value is collected).
- Accuracy on real documents has not been measured; this needs consented test documents
  handled under production controls.

<!-- reviewed 2026-11-19 -->
