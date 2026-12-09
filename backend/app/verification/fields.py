"""Document-specific field extraction and format validation from OCR or PDF text.

Pure functions, no I/O. Extraction is heuristic: each field carries a confidence
and the method used, and missing fields are normal (documents vary). Nothing here
proves identity; results feed checks that a human reviews.

Privacy: full Aadhaar numbers are never returned. ``redact_text`` masks them in any
stored text, and the extracted value is masked to the last four digits.
"""

import re
from dataclasses import dataclass, field
from datetime import date

# --- primitives --------------------------------------------------------------

DATE_PATTERNS = (
    (re.compile(r"\b(\d{1,2})[/\-.](\d{1,2})[/\-.](\d{4})\b"), "dmy"),
    (re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b"), "ymd"),
)
AADHAAR_MASKED_PATTERN = re.compile(r"\b(?:[X*]{4} ?){2}(\d{4})\b")
AADHAAR_PATTERN = re.compile(r"(?<!\d)([2-9]\d{3})[ \-]?(\d{4})[ \-]?(\d{4})(?!\d)")
NAME_LABEL = re.compile(r"\b(?:FULL NAME|NAME OF (?:THE )?(?:ACCOUNT )?HOLDER|ACCOUNT HOLDER(?:'?S)?(?: NAME)?|CUSTOMER NAME|"
                        r"CONSUMER NAME|ELECTOR'?S NAME|HOLDER'?S NAME|NAME)\b\s*[:\-/]?\s*(.*)$")
SURNAME_LABEL = re.compile(r"\bSURNAME\b\s*[:\-/]?\s*(.*)$")
GIVEN_LABEL = re.compile(r"\bGIVEN NAME(?:\s*\(S\)|S)?\s*[:\-/]?\s*(.*)$")
MONTHS = {"JAN": 1, "FEB": 2, "MAR": 3, "APR": 4, "MAY": 5, "JUN": 6, "JUL": 7, "AUG": 8, "SEP": 9, "OCT": 10, "NOV": 11, "DEC": 12}
# The day may come back from OCR with the letter O for a zero ("O5-NOV-2026").
MONTH_DATE = re.compile(r"\b([0-9O]{1,2})[ \-/.]?(JAN|FEB|MAR|APR|MAY|JUN|JUL|AUG|SEP|OCT|NOV|DEC)[A-Z]*[ \-/.,]*(\d{4})\b")
# Wording found on document templates rather than in a person's name (headings, watermarks,
# placeholders, field labels). Used by the unlabelled-name fallback.
DOCUMENT_WORDS = {"SPECIMEN", "SAMPLE", "VALID", "STYLE", "PORTRAIT", "PLACEHOLDER", "FICTIONAL", "TEST", "RECORD", "ISSUED",
                  "DOCUMENT", "REFERENCE", "PATTERN", "SYNTHETIC", "NOT", "MASKED", "GENDER", "SPECIFIED", "POSTAL", "CODE",
                  "ISSUER", "PROVIDER", "BANK", "UTILITY", "STATEMENT", "PERIOD", "SERVICE", "ADDRESS", "HOLDER", "LICENCE",
                  "LICENSE", "VEHICLE", "CLASSES", "UNTIL", "PASSPORT", "AADHAAR", "PAN", "VOTER", "ELECTOR", "PHOTO",
                  "SIGNATURE", "SEX", "MALE", "FEMALE", "NATIONALITY", "PLACE", "ISSUE", "EXPIRY", "OFFICIAL", "PROFILE",
                  "IDENTITY", "PERSONAL", "DETAILS", "CATEGORY", "CONTACT", "PARENT", "PERMANENT", "BILL", "PROOF", "ID",
                  "ELECTORAL", "REGISTRATION", "OFFICER", "AUTHORITY", "FILE", "OLD", "SPOUSE", "MOTHER", "FATHER",
                  "GUARDIAN", "LEGAL", "SURNAME", "GIVEN", "NAME", "NAMES",
                  # e-Aadhaar letter template (its right-hand column sits beside the "To" block)
                  "INFORMATION", "ENROLMENT", "CITIZENSHIP", "ESTABLISH", "AUTHENTICATE", "ELECTRONICALLY",
                  "GENERATED", "LETTER", "MOBILE"}
# Devanagari and other scripts' vertical strokes come back from English OCR as these letters.
STROKE_LETTERS = set("ILTJ")
NAME_STOPWORDS = {"FATHER", "MOTHER", "HUSBAND", "SON", "DAUGHTER", "WIFE", "OF", "S/O", "D/O", "W/O", "SIGNATURE"}
HEADER_WORDS = {"INCOME", "TAX", "DEPARTMENT", "GOVT", "GOVERNMENT", "INDIA", "PERMANENT", "ACCOUNT", "NUMBER", "CARD",
                "REPUBLIC", "PASSPORT", "ELECTION", "COMMISSION", "IDENTITY", "DRIVING", "LICENCE", "LICENSE", "UNION",
                "TRANSPORT", "UNIQUE", "IDENTIFICATION", "AUTHORITY", "OF", "THE", "STATE", "DATE", "BIRTH", "DOB"}


@dataclass
class Field:
    value: str
    confidence: float
    method: str


@dataclass
class Extraction:
    category: str
    fields: dict[str, Field] = field(default_factory=dict)
    # Full normalized ID number, used only to compute a keyed fingerprint; never persisted.
    id_number_raw: str | None = None
    id_number_valid: bool | None = None
    notes: list[str] = field(default_factory=list)

    def set(self, name: str, value, confidence: float, method: str) -> None:
        if value not in (None, "") and (name not in self.fields or self.fields[name].confidence < confidence):
            self.fields[name] = Field(str(value), round(confidence, 2), method)

    def public_fields(self) -> dict:
        return {name: {"value": item.value, "confidence": item.confidence, "method": item.method} for name, item in self.fields.items()}


def normalize(text: str) -> str:
    return "\n".join(" ".join(line.upper().split()) for line in text.splitlines() if line.strip())


def parse_dates(text: str) -> list[date]:
    found = []
    for pattern, order in DATE_PATTERNS:
        for match in pattern.finditer(text):
            first, second, third = (int(group) for group in match.groups())
            day, month, year = (first, second, third) if order == "dmy" else (third, second, first)
            try:
                found.append((match.start(), date(year, month, day)))
            except ValueError:
                continue
    for match in MONTH_DATE.finditer(text.upper()):
        try:
            day = int(match.group(1).replace("O", "0"))
            found.append((match.start(), date(int(match.group(3)), MONTHS[match.group(2)], day)))
        except ValueError:
            continue
    return [value for _, value in sorted(found, key=lambda item: item[0])]


# OCR often drops the spaces in grid labels ("DATEOFISSUE"); they still count as a column.
DATE_LABEL = re.compile(r"DATE\s*OF\s*(?:BIRTH|ISSUE|EXPIRY)|\bDOB\b|\bDOI\b|ISSUE DATE|EXPIRY DATE|VALID (?:TILL|UNTIL|UPTO)|VALIDITY")


def labelled_date(text: str, labels: tuple[str, ...]) -> date | None:
    """First date after a label on the same row, or on the row directly below it.

    Dates before the label on the same row belong to an earlier field (rows rebuilt from a
    form can hold "DATE OF ISSUE 14-08-2024 VALID TILL 13-08-2034").
    """
    lines = text.splitlines()
    for index, line in enumerate(lines):
        positions = [line.find(label) for label in labels if label in line]
        if not positions:
            continue
        start = min(positions)
        dates = parse_dates(line[start:])
        if dates:
            return dates[0]
        if index + 1 < len(lines):
            below = parse_dates(lines[index + 1])
            # Grid layouts (passport data page) put several labels on one row and their values on
            # the row below, in the same order: "Date of Issue | Date of Expiry" over "11/10/2011 10/10/2021".
            column = len(DATE_LABEL.findall(line[:start]))
            if len(below) > column:
                return below[column]
            if below:
                return below[0]
    return None


def clean_name(value: str) -> str | None:
    value = re.sub(r"[^A-Z .']", " ", value.upper())
    words = [word for word in value.split() if word not in {"MR", "MRS", "MS", "SHRI", "SMT"}]
    if not 1 <= len(words) <= 6 or any(word in NAME_STOPWORDS for word in words):
        return None
    name = " ".join(words).strip(" .")
    return name if len(name.replace(" ", "")) >= 3 else None


def split_name(lines: list[str]) -> str | None:
    """Passport-style names given as SURNAME and GIVEN NAME(S) on separate labelled rows."""
    surname = given = None
    for index, line in enumerate(lines):
        for pattern, kind in ((SURNAME_LABEL, "surname"), (GIVEN_LABEL, "given")):
            match = pattern.search(line)
            if match:
                rest = match.group(1).strip(" .:-/")  # "Surname." : a trailing full stop is not a value
                value = clean_name(rest) if rest else (clean_name(lines[index + 1]) if index + 1 < len(lines) else None)
                if kind == "surname":
                    surname = surname or value
                else:
                    given = given or value
    return " ".join(part for part in (given, surname) if part) or None


def labelled_name(lines: list[str]) -> str | None:
    for index, line in enumerate(lines):
        match = NAME_LABEL.search(line)
        if not match or any(word in line for word in ("FATHER", "MOTHER", "HUSBAND", "GUARDIAN", "SPOUSE", "SURNAME", "GIVEN NAME")):
            continue
        candidate = clean_name(match.group(1)) if match.group(1).strip(" .:-/") else None
        if candidate is None and index + 1 < len(lines):
            candidate = clean_name(lines[index + 1])
        if candidate:
            return candidate
    return None


def heuristic_name(lines: list[str]) -> str | None:
    """First plausible person-name line: 2-4 words of letters, no digits, no document wording."""
    for line in lines[:15]:
        tokens = re.findall(r"[A-Z]+", line)
        if not 2 <= len(tokens) <= 4 or re.search(r"\d|,", line) or set(tokens) & (HEADER_WORDS | DOCUMENT_WORDS):
            continue
        candidate = clean_name(line)
        if candidate:
            return candidate
    return None


def labelled_address(text: str, lines: list[str]) -> str | None:
    """Address from its labelled row, with the PIN code appended when it is on a separate labelled row."""
    for line in lines:
        match = re.search(r"\b(?:SERVICE |RESIDENTIAL |PERMANENT |BILLING |CURRENT )?ADDRESS\b(?!\s+PROOF)\s*[:\-]?\s*(.+)$", line)
        if match and len(match.group(1)) >= 8 and (re.search(r"\d|,", match.group(1))):
            address = match.group(1).strip()
            if not re.search(r"\b[1-9]\d{5}\b", address):
                pin = re.search(r"\b(?:POSTAL CODE|PIN ?CODE|PIN)\b\s*[:\-]?\s*([1-9]\d{5})\b", text)
                if pin:
                    address = f"{address} {pin.group(1)}"
            return address[:300]
    return None


def fix_alnum(token: str, pattern: str) -> str:
    """Correct common OCR confusions using the expected letter/digit position pattern ('A' or '9')."""
    to_digit = str.maketrans({"O": "0", "D": "0", "Q": "0", "I": "1", "L": "1", "Z": "2", "S": "5", "B": "8", "G": "6"})
    to_letter = str.maketrans({"0": "O", "1": "I", "2": "Z", "5": "S", "8": "B", "6": "G"})
    return "".join((char.translate(to_digit) if kind == "9" else char.translate(to_letter)) for char, kind in zip(token, pattern))


# --- Aadhaar -----------------------------------------------------------------

_VERHOEFF_D = [[0, 1, 2, 3, 4, 5, 6, 7, 8, 9], [1, 2, 3, 4, 0, 6, 7, 8, 9, 5], [2, 3, 4, 0, 1, 7, 8, 9, 5, 6],
               [3, 4, 0, 1, 2, 8, 9, 5, 6, 7], [4, 0, 1, 2, 3, 9, 5, 6, 7, 8], [5, 9, 8, 7, 6, 0, 4, 3, 2, 1],
               [6, 5, 9, 8, 7, 1, 0, 4, 3, 2], [7, 6, 5, 9, 8, 2, 1, 0, 4, 3], [8, 7, 6, 5, 9, 3, 2, 1, 0, 4],
               [9, 8, 7, 6, 5, 4, 3, 2, 1, 0]]
_VERHOEFF_P = [[0, 1, 2, 3, 4, 5, 6, 7, 8, 9], [1, 5, 7, 6, 2, 8, 3, 0, 9, 4], [5, 8, 0, 3, 7, 9, 6, 1, 4, 2],
               [8, 9, 1, 6, 0, 4, 3, 5, 2, 7], [9, 4, 5, 3, 1, 2, 6, 8, 7, 0], [4, 2, 8, 6, 5, 7, 3, 9, 0, 1],
               [2, 7, 9, 3, 8, 0, 6, 4, 1, 5], [7, 0, 4, 6, 9, 1, 3, 2, 5, 8]]


def verhoeff_valid(number: str) -> bool:
    check = 0
    for index, digit in enumerate(reversed(number)):
        check = _VERHOEFF_D[check][_VERHOEFF_P[index % 8][int(digit)]]
    return check == 0


def mask_aadhaar(number: str) -> str:
    return f"XXXX XXXX {number[-4:]}"


def redact_text(text: str) -> str:
    """Mask every Aadhaar-like 12-digit number before text is stored or shown."""
    return AADHAAR_PATTERN.sub(lambda match: mask_aadhaar("".join(match.groups())), text)


# --- passport MRZ (ICAO 9303 TD3) ----------------------------------------------

def mrz_check_digit(value: str) -> int:
    weights = (7, 3, 1)
    total = 0
    for index, char in enumerate(value):
        number = int(char) if char.isdigit() else ord(char) - 55 if char.isalpha() else 0
        total += number * weights[index % 3]
    return total % 10


def mrz_date(value: str, future: bool) -> date | None:
    try:
        year, month, day = int(value[0:2]), int(value[2:4]), int(value[4:6])
    except ValueError:
        return None
    current = date.today().year % 100
    century = 2000 if (year <= current + (20 if future else 0)) else 1900
    try:
        return date(century + year, month, day)
    except ValueError:
        return None


def parse_mrz(text: str) -> dict | None:
    lines = [re.sub(r"\s", "", line) for line in text.splitlines()]
    lines = [line.replace("«", "<") for line in lines if line.count("<") >= 3 and len(line) >= 40]
    for first, second in zip(lines, lines[1:]):
        if not first.startswith("P"):
            continue
        first, second = first[:44].ljust(44, "<"), second[:44].ljust(44, "<")
        number, number_check = second[0:9], second[9]
        if number[0].isdigit() and number_check.isdigit() and mrz_check_digit(number) != int(number_check):
            # Passport numbers start with a letter; OCR often reads Z as 2, O as 0, S as 5. Keep the
            # correction only if the check digit then agrees, so a number is never invented.
            corrected = fix_alnum(number[0], "A") + number[1:]
            if mrz_check_digit(corrected) == int(number_check):
                number = corrected
        dob, dob_check = second[13:19], second[19]
        expiry, expiry_check = second[21:27], second[27]
        checks = {
            "number": number_check.isdigit() and mrz_check_digit(number) == int(number_check),
            "dob": dob_check.isdigit() and mrz_check_digit(dob) == int(dob_check),
            "expiry": expiry_check.isdigit() and mrz_check_digit(expiry) == int(expiry_check),
        }
        names = first[5:].split("<<", 1)
        surname = names[0].replace("<", " ").strip()
        # Name fields end at the first "<<"; anything after it is filler (often misread as "ceee").
        given = names[1].split("<<")[0].replace("<", " ").strip() if len(names) > 1 else ""
        return {"number": number.replace("<", ""), "nationality": second[10:13], "dob": mrz_date(dob, False), "sex": second[20],
                "expiry": mrz_date(expiry, True), "name": " ".join(part for part in (given, surname) if part), "checks": checks}
    return None


# --- real-card field helpers ---------------------------------------------------------
# Labels are matched on the English part; bilingual cards print the regional label first
# (e.g. "जन्म तिथि/DOB"), which English OCR turns into noise before the slash.

RELATION_LABEL = re.compile(
    r"(?:\bFATHER'?S?(?: ?/ ?HUSBAND'?S?)? NAME|\bNAME OF FATHER(?: ?/ ?LEGAL GUARDIAN)?|\bHUSBAND'?S? NAME|\bMOTHER'?S? NAME|"
    r"\bNAME OF MOTHER|\bGUARDIAN'?S? NAME|\bS ?/ ?D ?/ ?W OF|\bSON ?/ ?DAUGHTER ?/ ?WIFE OF|(?<![A-Z])[SDWC] ?/ ?O\b)\s*[:\-]?\s*(.*)$")
GENDER_LABEL = re.compile(r"\b(?:SEX|GENDER)\s*[:/\-]?\s*(MALE|FEMALE|TRANSGENDER|M|F|T)\b")
GENDER_WORD = re.compile(r"(?:^|[/ ])(MALE|FEMALE|TRANSGENDER)\b", re.M)
GENDERS = {"M": "MALE", "F": "FEMALE", "T": "TRANSGENDER", "MALE": "MALE", "FEMALE": "FEMALE", "TRANSGENDER": "TRANSGENDER"}
ADDRESS_STOP = {"DATE", "PERIOD", "ISSUE", "REFERENCE", "ISSUER", "VALID", "VALIDITY", "DOB", "BIRTH", "EMAIL", "PHONE", "MOBILE",
                "FILE", "SIGNATURE", "CLASS", "BLOOD", "STATEMENT", "AMOUNT", "DUE", "VID", "HELP", "WWW", "UIDAI", "AUTHORITY",
                "OLD", "SEX", "GENDER", "COV", "HOLDER", "FICTIONAL", "SPECIMEN", "GOVERNMENT", "RECORD", "PORTRAIT",
                "PLACEHOLDER", "VEHICLE", "CLASSES", "LICENCE", "LICENSE", "NUMBER"}
PIN_PATTERN = re.compile(r"\b([1-9]\d{5})\b")


def labelled_value(lines: list[str], pattern: str) -> str | None:
    """Text after a label on the same row, or the next row when the label stands alone."""
    for index, line in enumerate(lines):
        match = re.search("(?:" + pattern + r")\s*[:\-]?\s*(.*)$", line)
        if match:
            value = match.group(match.lastindex).strip(" :-/")
            if not value and index + 1 < len(lines):
                value = lines[index + 1].strip(" :-/")
            if value:
                return value
    return None


def relation_name(lines: list[str]) -> str | None:
    """Father's / husband's / guardian's name, or S/O, D/O, W/O, C/O, S/D/W of."""
    for index, line in enumerate(lines):
        match = RELATION_LABEL.search(line)
        if match:
            value = match.group(1).split(",")[0]
            candidate = clean_name(value) if value.strip() else (clean_name(lines[index + 1]) if index + 1 < len(lines) else None)
            if candidate:
                return candidate
    return None


def gender(text: str) -> str | None:
    match = GENDER_LABEL.search(text) or GENDER_WORD.search(text)
    return GENDERS.get(match.group(1)) if match else None


def plausible_name(line: str, positional: bool = False) -> str | None:
    """A line that could be a person's name. ``positional``: the line's position already marks it
    as the name (e.g. just above the DOB), so only clear template wording rules it out."""
    tokens = re.findall(r"[A-Z]+", line)
    excluded = HEADER_WORDS | DOCUMENT_WORDS | NAME_STOPWORDS
    if positional:
        excluded = excluded - {"SYNTHETIC", "SAMPLE", "TEST"}
    if not 1 <= len(tokens) <= 5 or re.search(r"\d|,", line) or set(tokens) & excluded:
        return None
    if set("".join(tokens)) <= STROKE_LETTERS:
        return None  # regional script read as Latin strokes ("ILILI LI LIL"), not a name
    candidate = clean_name(line)
    return candidate if candidate and (len(tokens) >= 2 or len(candidate) >= 4) else None


def name_above(lines: list[str], anchor: re.Pattern) -> str | None:
    """Aadhaar front layout: the English name is the line just above the date / year of birth."""
    for index, line in enumerate(lines):
        if anchor.search(line):
            for previous in reversed(lines[max(0, index - 3):index]):
                candidate = plausible_name(previous, positional=True)
                if candidate:
                    return candidate
            return None
    return None


FRONT_CARD_PREFIX = re.compile(r"^.*?(?:\bDOB\b\s*[:\-]?\s*\d{1,2}[/\-.]\d{1,2}[/\-.]\d{4}|\b(?:MALE|FEMALE|TRANSGENDER)\b)\s*")


def _beside_front_card(line: str) -> str | None:
    """The address text to the right of a front-card DOB or gender entry on the same row, if the
    rest looks like an address (has a comma or a PIN code)."""
    match = FRONT_CARD_PREFIX.match(line)
    rest = line[match.end():].strip(" ,") if match else ""
    if rest and ("," in line[match.end():] or PIN_PATTERN.search(rest)) and not set(re.findall(r"[A-Z]+", rest)) & ADDRESS_STOP:
        return rest
    return None


def multiline_address(text: str, lines: list[str]) -> str | None:
    """Address after its label, continuing over following rows until the PIN code (Aadhaar back,
    passport last page, licence, voter card back), stopping at the next labelled field."""
    for index, line in enumerate(lines):
        match = re.search(r"\b(?:SERVICE |RESIDENTIAL |PERMANENT |PRESENT |BILLING |CURRENT )?ADDRESS\b(?!\s+PROOF)\s*[:\-]?\s*(.*)$", line)
        if not match:
            continue
        parts = [match.group(1).strip(" :-")] if match.group(1).strip(" :-") else []
        for following in lines[index + 1:index + 6]:
            if PIN_PATTERN.search(" ".join(parts)):
                break
            label_pin = re.search(r"\b(?:POSTAL CODE|PIN ?CODE|PIN)\b\s*[:\-]?\s*([1-9]\d{5})\b", following)
            if label_pin:
                # Keep the rest of the row ("HYDERABAD PIN:500081, TELANGANA"), not only the PIN.
                rest = re.sub(r"\b(?:POSTAL CODE|PIN ?CODE|PIN)\b\s*[:\-]?\s*", "", following).strip(" ,")
                parts.append(rest or label_pin.group(1))
                break
            beside = _beside_front_card(following)
            if beside:
                # e-Aadhaar letter: the back card's address shares the row with the front card's
                # DOB / gender line ("JANM TARIKH/DOB: 22/08/1995 HADAPSAR, PUNE,"); keep the address part.
                parts.append(beside)
                continue
            if set(re.findall(r"[A-Z]+", following)) & ADDRESS_STOP or re.fullmatch(r"[\dX ]{12,19}", following):
                break
            parts.append(following.strip())
        address = " ".join(part for part in parts if part)
        # Aadhaar addresses start with the relation ("S/O: name,"); that is not part of the address.
        # On a letter the front card's name can precede it on the same row, and OCR reads S as $.
        address = re.sub(r"^(?:[^,]*?\s)?(?:[SDWC$] ?/ ?O|S ?/ ?D ?/ ?W OF)\s*[:\-]?\s*[^,]*,\s*", "", address)
        if len(address) >= 8 and re.search(r"\d|,", address):
            if not PIN_PATTERN.search(address):
                pin = re.search(r"\b(?:POSTAL CODE|PIN ?CODE|PIN)\b\s*[:\-]?\s*([1-9]\d{5})\b", text)
                if pin:
                    address = f"{address} {pin.group(1)}"
            return " ".join(address.split())[:300]
    return None


def _set_address(extraction, text, lines, confidence):
    address = multiline_address(text, lines)
    if address:
        extraction.set("address", address, confidence * 0.75, "label")
        pin = PIN_PATTERN.search(address)
        if pin:
            extraction.set("pincode", pin.group(1), confidence * 0.8, "label")


def _set_relation_and_gender(extraction, text, lines, confidence):
    relation = relation_name(lines)
    if relation:
        extraction.set("father_name", relation, confidence * 0.85, "label")
    sex = gender(text)
    if sex:
        extraction.set("gender", sex, confidence * 0.85, "label")


# --- per-document extraction ----------------------------------------------------

def _common(extraction: Extraction, text: str, lines: list[str], base_confidence: float) -> None:
    name = split_name(lines) or labelled_name(lines)
    if name:
        extraction.set("name", name, base_confidence * 0.9, "label")
    else:
        guess = heuristic_name(lines)
        if guess:
            # Unlabelled guesses stay below the review threshold so they are always flagged.
            extraction.set("name", guess, base_confidence * 0.45, "heuristic")
    dob = labelled_date(text, ("DOB", "DATE OF BIRTH", "BIRTH", "D.O.B"))
    if dob:
        extraction.set("date_of_birth", dob.isoformat(), base_confidence * 0.9, "label")


def extract_pan(extraction, text, lines, confidence):
    tokens = re.findall(r"\b[A-Z0-9]{10}\b", text)
    for token in tokens:
        candidate = fix_alnum(token, "AAAAA9999A")
        if re.fullmatch(r"[A-Z]{3}[ABCFGHLJPT][A-Z][0-9]{4}[A-Z]", candidate):
            extraction.id_number_raw, extraction.id_number_valid = candidate, True
            extraction.set("id_number", candidate, confidence * (0.95 if candidate == token else 0.75), "pattern")
            break
    _common(extraction, text, lines, confidence)
    _set_relation_and_gender(extraction, text, lines, confidence)
    # OCR of a photographed card often puts stray marks between the words ("GOVT. | OF INDIA |").
    header = next((index for index, line in enumerate(lines) if re.search(r"GOVT\W*OF\W*INDIA|GOVERNMENT\W*OF\W*INDIA", line)), None)
    if header is not None and extraction.fields.get("name", Field("", 0, "")).method != "label":
        # Older PAN cards print the name, then the father's name, then the date of birth, without labels.
        names = [candidate for candidate in (plausible_name(line) for line in lines[header + 1:header + 6]) if candidate]
        if names:
            extraction.set("name", names[0], confidence * 0.75, "layout")
        if len(names) > 1 and "father_name" not in extraction.fields:
            extraction.set("father_name", names[1], confidence * 0.7, "layout")
    if "date_of_birth" not in extraction.fields:
        dates = parse_dates(text)
        if dates:
            extraction.set("date_of_birth", dates[0].isoformat(), confidence * 0.7, "pattern")
    # The 4th PAN character is the holder type: only "P" is a person. A company, firm or trust PAN
    # shows the entity's name and its date of incorporation, and no father's name.
    if extraction.id_number_raw and extraction.id_number_raw[3] != "P":
        extraction.notes.append(f"Non-individual PAN (holder type {extraction.id_number_raw[3]})")
        if "date_of_birth" in extraction.fields:
            extraction.fields["date_of_incorporation"] = extraction.fields.pop("date_of_birth")
        extraction.fields.pop("father_name", None)


def extract_aadhaar(extraction, text, lines, confidence):
    for match in AADHAAR_PATTERN.finditer(text):
        number = "".join(match.groups())
        valid = verhoeff_valid(number)
        if valid or extraction.id_number_raw is None:
            extraction.id_number_raw, extraction.id_number_valid = number, valid
            extraction.set("id_number", mask_aadhaar(number), confidence * (0.9 if valid else 0.5), "pattern")
        if valid:
            break
    if extraction.id_number_raw is None and AADHAAR_MASKED_PATTERN.search(text):
        extraction.set("id_number", "XXXX XXXX " + AADHAAR_MASKED_PATTERN.search(text).group(1), confidence * 0.8, "pattern")
    vid = re.search(r"\bVID\s*[:\-]?\s*((?:[\dX]{4} ?){3}\d{4})\b", text)
    if vid:
        extraction.set("vid", "XXXX XXXX XXXX " + vid.group(1).replace(" ", "")[-4:], confidence * 0.8, "label")
    _common(extraction, text, lines, confidence)
    # "DOB" is often glued to the regional-script label by OCR ("TARIKHDOB:"), so no leading word boundary.
    birth_line = re.compile(r"DOB\b|DATE OF BIRTH|YEAR OF BIRTH|\bYOB\b")
    if extraction.fields.get("name", Field("", 0, "")).method == "heuristic":
        # A guessed name is unreliable on Aadhaar (the back has only an address); use the layout rule instead.
        del extraction.fields["name"]
    if "name" not in extraction.fields:
        # The front of an Aadhaar card has no "Name" label: the English name sits just above the DOB line.
        above = name_above(lines, birth_line)
        if above:
            extraction.set("name", above, confidence * 0.8, "layout")
    if "name" not in extraction.fields:
        # e-Aadhaar letter: the addressee block starts with "To", then the name (regional script
        # first, then English), then the relation and address.
        for index, line in enumerate(lines):
            if line.strip(" :.") == "TO":
                candidate = next((name for name in (plausible_name(item, positional=True) for item in lines[index + 1:index + 5]) if name), None)
                if candidate:
                    extraction.set("name", candidate, confidence * 0.75, "layout")
                break
    if "date_of_birth" not in extraction.fields:
        year = re.search(r"(?:YEAR OF BIRTH|\bYOB\b)\s*[:\-/]?\s*((?:19|20)\d{2})", text)
        if year:
            extraction.set("year_of_birth", year.group(1), confidence * 0.85, "label")
    _set_relation_and_gender(extraction, text, lines, confidence)
    _set_address(extraction, text, lines, confidence)
    if "address" not in extraction.fields:
        address = re.search(r"ADDRESS\s*[:\-]?\s*(.+?\b\d{6}\b)", text, re.S)
        if address:
            extraction.set("address", " ".join(address.group(1).split())[:300], confidence * 0.7, "label")


def extract_passport(extraction, text, lines, confidence):
    mrz = parse_mrz(text)
    if mrz:
        valid = all(mrz["checks"].values())
        extraction.notes.append("MRZ check digits " + ("valid" if valid else "invalid: " + ", ".join(k for k, v in mrz["checks"].items() if not v)))
        extraction.id_number_raw, extraction.id_number_valid = mrz["number"], mrz["checks"]["number"]
        extraction.set("id_number", mrz["number"], confidence * (0.95 if mrz["checks"]["number"] else 0.5), "mrz")
        if mrz["name"]:
            extraction.set("name", mrz["name"], confidence * 0.9, "mrz")
        if mrz["dob"]:
            extraction.set("date_of_birth", mrz["dob"].isoformat(), confidence * (0.95 if mrz["checks"]["dob"] else 0.5), "mrz")
        if mrz["expiry"]:
            extraction.set("expiry_date", mrz["expiry"].isoformat(), confidence * (0.95 if mrz["checks"]["expiry"] else 0.5), "mrz")
        if re.fullmatch(r"[A-Z]{3}", mrz["nationality"] or ""):  # an OCR-shifted line gives e.g. "1IN"
            extraction.set("nationality", mrz["nationality"], confidence * 0.9, "mrz")
    number = re.search(r"\b([A-Z][0-9]{7})\b", text)
    if number:
        extraction.set("id_number", number.group(1), confidence * 0.7, "pattern")
        if extraction.id_number_raw is None:
            extraction.id_number_raw, extraction.id_number_valid = number.group(1), True
    _common(extraction, text, lines, confidence)
    expiry = labelled_date(text, ("EXPIRY", "DATE OF EXPIRY", "VALID UNTIL"))
    if expiry:
        extraction.set("expiry_date", expiry.isoformat(), confidence * 0.8, "label")
    if "date_of_birth" not in extraction.fields:
        # The data page always prints Nationality | Sex | Date of Birth on one row ("INDIAN F 23/09/1959");
        # the small bilingual labels above it are often lost to OCR.
        row = re.search(r"\bINDIAN\s+[MFT]\b\W*(\d{1,2}[/\-.]\d{1,2}[/\-.]\d{4})", text)
        dates = parse_dates(row.group(1)) if row else []
        if dates:
            extraction.set("date_of_birth", dates[0].isoformat(), confidence * 0.75, "layout")
    if mrz and mrz.get("sex") in GENDERS:
        extraction.set("gender", GENDERS[mrz["sex"]], confidence * 0.9, "mrz")
    issued = labelled_date(text, ("DATE OF ISSUE", "ISSUE DATE"))
    if issued:
        extraction.set("issue_date", issued.isoformat(), confidence * 0.8, "label")
    for key, pattern in (("place_of_birth", r"\bPLACE OF BIRTH"), ("place_of_issue", r"\bPLACE OF ISSUE")):
        value = labelled_value(lines, pattern)
        # A value that is itself a label (e.g. "FILE NO." after "...Place of Issue") is not a place.
        if value and not re.search(r"\d", value) and not set(re.findall(r"[A-Z]+", value)) & (DOCUMENT_WORDS | ADDRESS_STOP | {"NO"}):
            extraction.set(key, value[:60], confidence * 0.75, "label")
    file_number = re.search(r"\bFILE (?:NO|NUMBER)\.?\s*[:\-]?\s*([A-Z0-9]{8,16})\b", text)
    if file_number:
        extraction.set("file_number", file_number.group(1), confidence * 0.75, "label")
    # Last page (often uploaded as the "back"): father / legal guardian, mother, spouse, address.
    _set_relation_and_gender(extraction, text, lines, confidence)
    for key, pattern in (("mother_name", r"\bNAME OF MOTHER|\bMOTHER'?S? NAME"), ("spouse_name", r"\bNAME OF SPOUSE|\bSPOUSE'?S? NAME")):
        value = labelled_value(lines, pattern)
        candidate = plausible_name(value) if value else None  # an empty field followed by "Address" is not a name
        if candidate:
            extraction.set(key, candidate, confidence * 0.8, "label")
    _set_address(extraction, text, lines, confidence)


def extract_driving_licence(extraction, text, lines, confidence):
    number = re.search(r"\b([A-Z]{2})[ \-/]?(\d{2})[ \-/]?((?:19|20)\d{2})[ \-/]?(\d{7})\b", text)
    corrected = False
    if not number:
        # OCR swaps look-alike characters in the two-digit RTO code ("TNO9" for "TN09"); correct
        # only that position, and only to digits. A garbled code of another length is left alone.
        number = re.search(r"\b([A-Z]{2})[ \-/]?([0-9OISZB]{2})[ \-/]?((?:19|20)\d{2})[ \-/]?(\d{7})\b", text)
        corrected = number is not None
    if number:
        state, rto, year, serial = number.groups()
        value = state + fix_alnum(rto, "99") + year + serial
        extraction.id_number_raw, extraction.id_number_valid = value, True
        extraction.set("id_number", f"{value[:4]} {value[4:]}", confidence * (0.7 if corrected else 0.85), "pattern")
    _common(extraction, text, lines, confidence)
    # Smart-card licences give separate validity for non-transport (NT) and transport (TR) vehicles.
    non_transport = labelled_date(text, ("(NT)", "VALIDITY NT", "NON-TRANSPORT", "NON TRANSPORT"))
    transport = labelled_date(text, ("(TR)", "VALIDITY TR", "TRANSPORT)"))
    expiry = non_transport or labelled_date(text, ("VALID TILL", "VALID UNTIL", "VALIDITY", "VALID UPTO", "VALID UP TO", "EXPIRY"))
    if expiry:
        extraction.set("expiry_date", expiry.isoformat(), confidence * 0.8, "label")
    if transport and transport != expiry:
        extraction.set("transport_validity", transport.isoformat(), confidence * 0.75, "label")
    issued = labelled_date(text, ("DATE OF ISSUE", "ISSUE DATE", "DOI", "ISSUED ON"))
    if issued:
        extraction.set("issue_date", issued.isoformat(), confidence * 0.8, "label")
    classes = sorted(set(re.findall(r"\b(MCWG|MCWOG|LMV-NT|LMV-TR|LMV|HMV|HGMV|HPMV|MGV|TRANS|INVCRG|FVG|E-RIKSHAW|ADPVEH)\b", text)))
    if classes:
        extraction.set("vehicle_classes", ", ".join(classes), confidence * 0.8, "pattern")
    _set_relation_and_gender(extraction, text, lines, confidence)
    _set_address(extraction, text, lines, confidence)


def extract_voter_id(extraction, text, lines, confidence):
    for token in re.findall(r"\b[A-Z0-9]{10}\b", text):
        candidate = fix_alnum(token, "AAA9999999")
        if re.fullmatch(r"[A-Z]{3}[0-9]{7}", candidate):
            extraction.id_number_raw, extraction.id_number_valid = candidate, True
            extraction.set("id_number", candidate, confidence * (0.9 if candidate == token else 0.7), "pattern")
            break
    _common(extraction, text, lines, confidence)
    _set_relation_and_gender(extraction, text, lines, confidence)
    if "date_of_birth" not in extraction.fields:
        # Older cards give an age on a reference date instead of a date of birth.
        age = re.search(r"\bAGE AS ON\s*[:\-]?\s*(\d{1,2}[./\-]\d{1,2}[./\-](\d{4}))\s*[:\-]?\s*(\d{2,3})\b", text)
        if age:
            extraction.set("year_of_birth", str(int(age.group(2)) - int(age.group(3))), confidence * 0.6, "age")
    _set_address(extraction, text, lines, confidence)


def extract_address_proof(extraction, text, lines, confidence):
    _common(extraction, text, lines, confidence)
    pincode = re.search(r"\b([1-9]\d{5})\b", text)
    if pincode:
        extraction.set("pincode", pincode.group(1), confidence * 0.8, "pattern")
    # Bills and statements print the address over several lines down to the PIN, like the cards.
    _set_address(extraction, text, lines, confidence)
    if "address" not in extraction.fields:
        address = re.search(r"ADDRESS\s*[:\-]?\s*(.+?\b[1-9]\d{5}\b)", text, re.S)
        if address:
            extraction.set("address", " ".join(address.group(1).split())[:300], confidence * 0.7, "label")
    issued = labelled_date(text, ("ISSUE DATE", "DATE OF ISSUE", "BILL DATE", "STATEMENT DATE", "INVOICE DATE"))
    if issued and issued <= date.today():
        extraction.set("issue_date", issued.isoformat(), confidence * 0.8, "label")
    else:
        dates = [value for value in parse_dates(text) if value <= date.today()]
        if dates:
            extraction.set("issue_date", max(dates).isoformat(), confidence * 0.6, "pattern")


EXTRACTORS = {
    "PAN_CARD": extract_pan, "AADHAAR_CARD": extract_aadhaar, "PASSPORT": extract_passport,
    "DRIVING_LICENCE": extract_driving_licence, "VOTER_ID": extract_voter_id, "ADDRESS_PROOF": extract_address_proof,
}
# Fields a document of each type is normally expected to show.
EXPECTED_FIELDS = {
    "PAN_CARD": ("id_number", "name", "date_of_birth"),
    "AADHAAR_CARD": ("id_number", "name"),
    "PASSPORT": ("id_number", "name", "date_of_birth", "expiry_date"),
    "DRIVING_LICENCE": ("id_number", "name", "date_of_birth", "expiry_date"),
    "VOTER_ID": ("id_number", "name"),
    "ADDRESS_PROOF": ("name", "address"),
}
TYPE_KEYWORDS = {
    "PAN_CARD": ("INCOME TAX", "PERMANENT ACCOUNT NUMBER"),
    "AADHAAR_CARD": ("AADHAAR", "UNIQUE IDENTIFICATION", "ENROLMENT", "VID"),
    "PASSPORT": ("PASSPORT", "REPUBLIC OF INDIA", "P<IND"),
    "DRIVING_LICENCE": ("DRIVING LICENCE", "DRIVING LICENSE", "TRANSPORT", "DL NO"),
    "VOTER_ID": ("ELECTION COMMISSION", "ELECTOR", "EPIC"),
    "ADDRESS_PROOF": ("BILL", "STATEMENT", "ADDRESS", "ACCOUNT", "CONSUMER", "INVOICE"),
}


def extract(category: str, raw_text: str, base_confidence: float, alternative_text: str | None = None) -> Extraction:
    """Fields from the document text.

    ``raw_text`` is normally the visual rows (labels beside their values); ``alternative_text`` the
    OCR reading order, which keeps the columns of multi-column pages (e.g. an e-Aadhaar letter)
    apart. Fields missing from the first are filled from the second.
    """
    if category == "AADHAAR_CARD" and alternative_text:
        # Aadhaar cards and letters are not label-value forms, and letters have side-by-side columns
        # (front card | back card): the reading order keeps them apart, so it comes first.
        raw_text, alternative_text = alternative_text, raw_text
    extraction = _extract_once(category, raw_text, base_confidence)
    if alternative_text and alternative_text.strip() != raw_text.strip():
        fallback = _extract_once(category, alternative_text, base_confidence)
        for key, item in fallback.fields.items():
            if key not in extraction.fields or (key == "name" and extraction.fields["name"].method == "heuristic" and item.method != "heuristic"):
                extraction.fields[key] = item
        if extraction.id_number_raw is None and fallback.id_number_raw:
            extraction.id_number_raw, extraction.id_number_valid = fallback.id_number_raw, fallback.id_number_valid
        extraction.notes += [note for note in fallback.notes if note not in extraction.notes]
    return extraction


def _extract_once(category: str, raw_text: str, base_confidence: float) -> Extraction:
    text = normalize(raw_text)
    # OCR often reads the "DOB" label as DOS / D0B / DO8 / DOR, glued to the regional-script label
    # ("TRALDOS:"). Only when a date follows directly is it taken as the DOB label.
    text = re.sub(r"D[O0][BS8R]\s*:\s*(?=\d{1,2}[/\-.]\d{1,2}[/\-.]\d{4})", " DOB: ", text)
    extraction = Extraction(category)
    EXTRACTORS[category](extraction, text, text.splitlines(), max(0.0, min(base_confidence, 1.0)))
    name = extraction.fields.get("name")
    relatives = {item.value for key, item in extraction.fields.items() if key in ("father_name", "mother_name", "spouse_name")}
    if name and name.method == "heuristic" and (category == "PASSPORT" or name.value in relatives):
        # A guess that is really a relative's name (passport last page, card backs) is worse than no name.
        del extraction.fields["name"]
    return extraction


def type_evidence(category: str, raw_text: str, extraction: Extraction) -> list[str]:
    text = normalize(raw_text)
    evidence = [keyword for keyword in TYPE_KEYWORDS[category] if keyword in text]
    if extraction.id_number_raw and category != "ADDRESS_PROOF":
        evidence.append("identifier pattern")
    return evidence
