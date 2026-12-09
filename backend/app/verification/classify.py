"""Document type classification from OCR or PDF text, with confidence-based outcomes.

Each supported type is scored from several independent signals:

* ``heading``: printed titles and labels typical of the document ("INCOME TAX DEPARTMENT",
  "PAN", "AADHAAR", "DRIVING LICENCE", "VOTER ID", "UTILITY BILL"...);
* ``identifier``: the document's number format, using the existing ``fields`` extractors
  for strict checks (PAN holder-type letter, Aadhaar Verhoeff digit, passport MRZ, licence
  and EPIC formats) plus looser formats (any AAAAA9999A token, masked Aadhaar numbers);
* ``field``: fields the document normally shows (name, date or year of birth, gender,
  expiry). Fields are shared by many documents, so they only add to a type that already
  has a heading or identifier signal, and contribute at most two points.

A type is *detected* when its score reaches ``Rules.type_match_score`` and leads the
runner-up by ``Rules.type_margin``. ``decide`` turns the scores into one of four outcomes
for the type the customer selected: MATCH, WRONG_TYPE, UNCERTAIN, or NOT_CHECKED (address
proof, which is policy-dependent). Low confidence is never reported as a wrong document.

This is a heuristic over OCR text. It indicates what a document *looks like*; it does not
establish that a document is genuine or officially issued, and no government database is
consulted. Results on the synthetic fixtures do not measure accuracy on real documents.
"""

import logging
import re
from dataclasses import dataclass, field

from app.verification.fields import extract, normalize
from app.verification.rules import DEFAULT_RULES, Rules

log = logging.getLogger("docuverify.classification")

# Identity documents whose type is enforced at upload.
ID_TYPES = ("PAN_CARD", "AADHAAR_CARD", "PASSPORT", "DRIVING_LICENCE", "VOTER_ID")
# Also recognised (so a bill uploaded as a PAN card can be named), but not enforced:
# which documents count as address proof is bank policy.
SCORED_TYPES = ID_TYPES + ("ADDRESS_PROOF",)

LABELS = {"PAN_CARD": "PAN card", "AADHAAR_CARD": "Aadhaar card", "PASSPORT": "passport",
          "DRIVING_LICENCE": "driving licence", "VOTER_ID": "Voter ID card", "ADDRESS_PROOF": "address proof document"}

# (signal name, regex over normalised upper-case text, weight)
HEADINGS = {
    "PAN_CARD": (("income tax", r"INCOME\s*TAX", 3), ("permanent account number", r"PERMANENT\s+ACCOUNT\s+NUMBER", 3),
                 ("pan title", r"\bPAN\s+(?:CARD|NO|NUMBER|TEST|STYLE|DOCUMENT|ID)\b|\b(?:E-?)?PAN\s*:", 2),
                 ("pan mention", r"\bPAN\b", 1), ("tax identity", r"\bTAX\s+(?:IDENTITY|ID)\b", 1)),
    "AADHAAR_CARD": (("aadhaar", r"AADH?AA?R", 3), ("uidai", r"\bUIDAI\b|UNIQUE\s+IDENTIFICATION\s+AUTHORITY", 3),
                     ("enrolment", r"ENROL?MENT\s+(?:NO|NUMBER|ID)", 2), ("vid", r"\bVID\b", 1),
                     ("government of india", r"GOVERNMENT\s+OF\s+INDIA", 1)),
    "PASSPORT": (("passport", r"PASSPORT", 3), ("mrz", r"P<IND", 3), ("republic of india", r"REPUBLIC\s+OF\s+INDIA", 2),
                 ("place of issue", r"PLACE\s+OF\s+(?:ISSUE|BIRTH)", 1), ("nationality", r"NATIONALITY", 1)),
    "DRIVING_LICENCE": (("driving licence", r"DRIVING\s+LICEN[CS]E", 3), ("dl number label", r"\bDL\s*(?:NO|NUMBER)\b", 3),
                        ("licence label", r"\bLICEN[CS]E\b", 1), ("transport", r"TRANSPORT", 1),
                        ("vehicle class", r"\b(?:COV|CLASS\s+OF\s+VEHICLE|LMV|MCWG)\b", 2)),
    "VOTER_ID": (("election commission", r"ELECTION\s+COMMISSION", 3), ("elector", r"\bELECTOR", 3),
                 ("voter id", r"\bVOTER\s*(?:ID|IDENTITY|CARD)\b", 3), ("epic", r"\bEPIC\b", 2)),
    "ADDRESS_PROOF": (("utility bill", r"\b(?:ELECTRICITY|UTILITY|WATER|GAS|TELEPHONE|BROADBAND|MOBILE)\s+BILL\b", 3),
                      ("bank statement", r"\b(?:BANK|ACCOUNT)\s+STATEMENT\b|STATEMENT\s+OF\s+ACCOUNT", 3),
                      ("address proof", r"\bADDRESS\s+PROOF\b|PROOF\s+OF\s+ADDRESS", 3),
                      ("billing", r"\bBILLING\s+(?:PERIOD|DATE)\b|\bCONSUMER\s+(?:NO|NUMBER)\b|\bAMOUNT\s+DUE\b", 2)),
}
FIELDS = {
    "name": r"\bNAME\b", "dob": r"DATE\s+OF\s+BIRTH|\bDOB\b|\bD\.O\.B", "yob": r"YEAR\s+OF\s+BIRTH",
    "gender": r"\b(?:MALE|FEMALE|TRANSGENDER|GENDER)\b", "expiry": r"EXPIRY|VALID\s+(?:TILL|UPTO|UP\s+TO)",
    "address": r"\bADDRESS\b", "father": r"FATHER'?S?\s+NAME",
}
TYPE_FIELDS = {
    "PAN_CARD": ("name", "dob", "father"), "AADHAAR_CARD": ("name", "dob", "yob", "gender"),
    "PASSPORT": ("name", "dob", "expiry"), "DRIVING_LICENCE": ("name", "dob", "expiry"),
    "VOTER_ID": ("name", "gender", "father"), "ADDRESS_PROOF": ("name", "address"),
}
PAN_FORMAT = re.compile(r"\b[A-Z]{5}[0-9]{4}[A-Z]\b")
AADHAAR_MASKED = re.compile(r"\b(?:[X*]{4}\s?){2}\d{4}\b")


def with_article(category: str) -> str:
    label = LABELS[category]
    return f"{'an' if label[0].lower() in 'aeiou' else 'a'} {label}"


@dataclass
class Classification:
    detected: str | None                                   # confidently detected type, or None
    scores: dict[str, int] = field(default_factory=dict)
    signals: dict[str, list[str]] = field(default_factory=dict)  # signal names only, never values

    def confidence(self, category: str) -> float:
        return round(min(1.0, self.scores.get(category, 0) / 8), 2)

    def supports(self, category: str, rules: Rules = DEFAULT_RULES) -> bool:
        return self.scores.get(category, 0) >= rules.type_match_score


def _identifier_signals(category: str, raw_text: str, text: str) -> list[tuple[str, int]]:
    found = []
    if category == "ADDRESS_PROOF":
        return found
    extraction = extract(category, raw_text, 1.0)
    if category == "PASSPORT" and any(note.startswith("MRZ") for note in extraction.notes):
        found.append(("mrz check", 3))
    elif category == "AADHAAR_CARD":
        if extraction.id_number_raw:
            found.append(("12-digit number, valid check digit", 3) if extraction.id_number_valid else ("12-digit number", 1))
        elif AADHAAR_MASKED.search(text):
            found.append(("masked 12-digit number", 2))
    elif category == "PAN_CARD":
        item = extraction.fields.get("id_number")
        if item is not None and item.confidence >= 0.85:
            found.append(("pan number, valid holder type", 3))
        elif PAN_FORMAT.search(text):
            found.append(("pan number format", 2))
        elif extraction.id_number_raw:
            found.append(("pan number after OCR correction", 1))
    elif category == "PASSPORT" and extraction.id_number_raw:
        found.append(("passport number format", 1))  # a letter and seven digits also appears elsewhere
    elif extraction.id_number_raw:
        item = extraction.fields.get("id_number")
        found.append(("identifier format", 3 if item is not None and item.confidence >= 0.85 else 1))
    return found


def classify(raw_text: str, rules: Rules = DEFAULT_RULES) -> Classification:
    # Upper-case, and treat underscores and separators as spaces ("DRIVING_LICENCE" -> "DRIVING LICENCE").
    text = re.sub(r"[_|•]+", " ", normalize(raw_text))
    text = re.sub(r"[ \t]+", " ", text)
    scores, signals = {}, {}
    for category in SCORED_TYPES:
        score, names = 0, []
        for name, pattern, weight in HEADINGS[category]:
            if re.search(pattern, text):
                score += weight
                names.append(f"heading:{name}")
        for name, weight in _identifier_signals(category, raw_text, text):
            score += weight
            names.append(f"identifier:{name}")
        if score:  # supporting fields only strengthen a type that already has a specific signal
            present = [name for name in TYPE_FIELDS[category] if re.search(FIELDS[name], text)]
            score += min(len(present), 2)
            names += [f"field:{name}" for name in present[:2]]
        scores[category], signals[category] = score, names
    ranked = sorted(scores.items(), key=lambda item: -item[1])
    (best, best_score), (_, runner_up) = ranked[0], ranked[1]
    detected = best if best_score >= rules.type_match_score and best_score - runner_up >= rules.type_margin else None
    return Classification(detected, scores, signals)


@dataclass
class TypeDecision:
    outcome: str                 # MATCH, WRONG_TYPE, UNCERTAIN, NOT_CHECKED
    expected: str
    detected: str | None
    confidence: float
    reason: str
    signals: list[str] = field(default_factory=list)


def decide(expected: str, result: Classification, *, text_is_clear: bool, rules: Rules = DEFAULT_RULES) -> TypeDecision:
    """Compare the classification with the type the customer selected.

    ``text_is_clear``: the text was read with good OCR confidence and is substantial, so the
    absence of any sign of the selected type is itself meaningful.
    """
    if expected not in ID_TYPES:
        return TypeDecision("NOT_CHECKED", expected, result.detected, 0.0, "address proof acceptance is bank policy")
    own = result.scores.get(expected, 0)
    other = max((score for category, score in result.scores.items() if category != expected), default=0)
    signals = result.signals.get(expected, [])
    if result.detected and result.detected != expected and own < rules.type_match_score:
        return TypeDecision("WRONG_TYPE", expected, result.detected, result.confidence(result.detected),
                            f"detected {result.detected}", result.signals.get(result.detected, []))
    if own >= rules.type_match_score and own - other >= rules.type_margin:
        return TypeDecision("MATCH", expected, expected, result.confidence(expected), "selected type confirmed", signals)
    if own >= rules.type_match_score:
        return TypeDecision("UNCERTAIN", expected, None, result.confidence(expected), "signals for more than one type", signals)
    if own == 0 and other == 0 and text_is_clear:
        # Clearly read and nothing suggests any identity document (e.g. a certificate or letter).
        return TypeDecision("WRONG_TYPE", expected, None, 0.0, "clearly read, no sign of the selected type", [])
    # Partial evidence (for this or another type), or text that was not read clearly: we are not sure.
    return TypeDecision("UNCERTAIN", expected, None, result.confidence(expected), "too few signals to confirm the type", signals)


def log_decision(decision: TypeDecision, *, ocr_status: str) -> None:
    """Diagnostics for each attempt: types, outcome, confidence and signal names. No document values."""
    log.info("document type classified", extra={"classification": {
        "selected_type": decision.expected, "detected_type": decision.detected, "outcome": decision.outcome,
        "confidence": decision.confidence, "ocr_status": ocr_status, "signals": decision.signals, "reason": decision.reason,
    }})


def mismatch(expected: str, result: Classification) -> str | None:
    """Backward-compatible helper: reason code if the text does not look like ``expected``."""
    decision = decide(expected, result, text_is_clear=True)
    if decision.outcome == "WRONG_TYPE":
        return "OTHER_TYPE_DETECTED" if decision.detected else "EXPECTED_TYPE_NOT_FOUND"
    return None if decision.outcome in ("MATCH", "NOT_CHECKED") else "UNCERTAIN"
