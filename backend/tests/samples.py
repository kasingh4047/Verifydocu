"""Synthetic test files generated in memory. Never use real identity documents in tests."""

import io

import pymupdf
from PIL import Image, ImageDraw


def png(width=800, height=500, label="SYNTHETIC", color=(240, 244, 250)) -> bytes:
    image = Image.new("RGB", (width, height), color)
    ImageDraw.Draw(image).text((40, 40), label, fill=(20, 36, 58))
    output = io.BytesIO()
    image.save(output, format="PNG")
    return output.getvalue()


def jpeg(width=900, height=600, label="SYNTHETIC JPEG") -> bytes:
    image = Image.new("RGB", (width, height), (250, 248, 240))
    ImageDraw.Draw(image).text((40, 40), label, fill=(0, 0, 0))
    output = io.BytesIO()
    image.save(output, format="JPEG", quality=85)
    return output.getvalue()


def pdf(pages=1, text="Synthetic document", password=None) -> bytes:
    document = pymupdf.open()
    for index in range(pages):
        document.new_page().insert_text((72, 72), f"{text} page {index + 1}")
    options = {"encryption": pymupdf.PDF_ENCRYPT_AES_256, "owner_pw": password, "user_pw": password} if password else {}
    data = document.tobytes(**options)
    document.close()
    return data


def huge_png() -> bytes:
    """Small file whose dimensions exceed the pixel limit (decompression-bomb guard)."""
    image = Image.new("1", (8000, 6000))
    output = io.BytesIO()
    image.save(output, format="PNG")
    return output.getvalue()


def _font(size):
    from PIL import ImageFont
    for name in ("arial.ttf", "DejaVuSans.ttf", "LiberationSans-Regular.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default(size)


def card_image(lines, size=(1400, 900), rotate=0, blur=0, background=(255, 255, 255), fmt="PNG", software=None, font_size=34) -> bytes:
    """Synthetic document image: dark text on a plain background, with optional degradations."""
    from PIL import ImageFilter
    image = Image.new("RGB", size, background)
    draw = ImageDraw.Draw(image)
    font = _font(font_size)
    for index, line in enumerate(lines):
        draw.text((70, 50 + index * int(font_size * 2.3)), line, fill=(15, 15, 15), font=font)
    if blur:
        image = image.filter(ImageFilter.GaussianBlur(blur))
    if rotate:
        image = image.rotate(rotate, expand=True, fillcolor=background)
    output = io.BytesIO()
    options = {}
    if software:
        exif = Image.Exif()
        exif[0x0131] = software  # Software tag
        options["exif"] = exif
    image.save(output, format=fmt, **({"quality": 92} if fmt == "JPEG" else {}), **options)
    return output.getvalue()


def readable_card(label="SYNTHETIC", fmt="PNG", category="PAN_CARD") -> bytes:
    """A clear, legible synthetic document image of ``category`` that passes the upload gate.

    ``png()``/``jpeg()`` are almost-blank canvases: the quality gate rejects them as blank,
    which is right for a real customer upload. Use this when a test needs an upload the
    customer can submit. The gate also checks the document type, so the image carries the
    requested type's text. Different labels give different bytes (duplicates are rejected).
    """
    lines = [*id_document_lines(category), f"Reference {label}"] if category != "ADDRESS_PROOF" else [
        "SYNTHETIC UTILITY BILL", f"Reference {label}", "Name: Synthetic Person", "Address: 12 Synthetic Road, Pune 411001"]
    return card_image(lines, size=(1400, 1000), fmt=fmt)


def text_pdf(lines, producer=None) -> bytes:
    """Digital PDF with a text layer (no OCR needed)."""
    document = pymupdf.open()
    page = document.new_page()
    for index, line in enumerate(lines):
        page.insert_text((72, 80 + index * 22), line, fontsize=12)
    if producer:
        document.set_metadata({"producer": producer})
    data = document.tobytes()
    document.close()
    return data


def aadhaar_number(base="49731582640") -> str:
    """Synthetic 12-digit number with a valid Verhoeff check digit (not a real Aadhaar)."""
    from app.verification.fields import verhoeff_valid
    return next(base + str(digit) for digit in range(10) if verhoeff_valid(base + str(digit)))


def passport_mrz(number="Z1234567", surname="SYNTHETIC", given="ASHA", dob="900817", expiry="341231", corrupt=False):
    from app.verification.fields import mrz_check_digit
    line1 = f"P<IND{surname}<<{given}".ljust(44, "<")
    number_field = number.ljust(9, "<")
    number_check = (mrz_check_digit(number_field) + (1 if corrupt else 0)) % 10
    body = f"{number_field}{number_check}IND{dob}{mrz_check_digit(dob)}F{expiry}{mrz_check_digit(expiry)}"
    return line1, body.ljust(42, "<") + "0" + "4"


def id_document_lines(category, name="Synthetic Person", dob="17/05/1990", seed=0) -> list[str]:
    """Text of a SYNTHETIC identity document of the given type (layout only loosely modelled).

    Numbers are generated (the Aadhaar one has a valid check digit but is not real) and every
    document is marked as a specimen. Used to exercise document-type classification.
    """
    surname, given = name.split()[-1].upper(), name.split()[0].upper()
    if category == "PAN_CARD":
        return ["INCOME TAX DEPARTMENT", "GOVT. OF INDIA", "Permanent Account Number Card", f"ABCP{'KLMNOPQRST'[seed % 10]}{1234 + seed:04d}E",
                f"Name: {name}", f"DOB: {dob}"]
    if category == "AADHAAR_CARD":
        number = aadhaar_number(f"4973158{seed:04d}")
        return ["Government of India", "AADHAAR - SPECIMEN", f"Name: {name}", f"DOB: {dob}", "Gender: Female",
                f"{number[:4]} {number[4:8]} {number[8:]}"]
    if category == "PASSPORT":
        line1, line2 = passport_mrz(number=f"Z{1234567 + seed}", surname=surname, given=given)
        return ["REPUBLIC OF INDIA", "PASSPORT - SPECIMEN", f"Passport No: Z{1234567 + seed}", f"Name: {name}", f"DOB: {dob}",
                "Date of Expiry: 31/12/2034", line1, line2]
    if category == "DRIVING_LICENCE":
        return ["Union of India", "DRIVING LICENCE - SPECIMEN", f"DL No: MH12 2015{1234567 + seed:07d}", f"Name: {name}",
                f"DOB: {dob}", "Valid Till: 31/12/2035"]
    if category == "VOTER_ID":
        return ["ELECTION COMMISSION OF INDIA", "Elector Photo Identity Card - SPECIMEN", f"EPIC No: XYZ{1234567 + seed:07d}",
                f"Elector's Name: {name}", f"DOB: {dob}"]
    raise ValueError(category)


def passport_pdf(pages=2) -> bytes:
    """Multi-page digital PDF of a SYNTHETIC passport (passes the document-type check)."""
    import pymupdf
    document = pymupdf.open()
    for index in range(pages):
        page = document.new_page()
        for row, line in enumerate(id_document_lines("PASSPORT") + [f"Page {index + 1}"]):
            page.insert_text((72, 80 + row * 22), line, fontsize=11)
    data = document.tobytes()
    document.close()
    return data


def layout_image(items, size=(1400, 900), background=(246, 248, 250)) -> bytes:
    """A SYNTHETIC card drawn from positioned text items: (x, y, text, font_size).

    Used to imitate real card layouts (two-column headers, labels above values in a grid)
    with made-up values. Never a copy of a real document.
    """
    image = Image.new("RGB", size, background)
    draw = ImageDraw.Draw(image)
    for x, y, text, font_size in items:
        draw.text((x, y), text, fill=(20, 20, 30), font=_font(font_size))
    output = io.BytesIO()
    image.save(output, format="PNG")
    return output.getvalue()
