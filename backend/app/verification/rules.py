"""Verification thresholds. Every check reads its limits from here so they can be tuned
(and, in Milestone 5, configured per bank) without changing check logic."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Rules:
    # Image quality
    min_side_fail: int = 500
    min_side_warn: int = 900
    sharpness_fail: float = 40.0
    sharpness_warn: float = 100.0
    brightness_low: float = 60.0
    brightness_high: float = 215.0
    contrast_low: float = 25.0
    # Washed out: share of near-white pixels (>= 250). Clean cards on white paper sit around
    # 45-70%; an overexposed photo, where the text itself is bleached, is above this.
    washed_out_share: float = 0.9
    blank_contrast_fail: float = 6.0   # upload gate: almost no variation at all means a blank image
    small_region_ratio: float = 0.2
    # OCR
    ocr_confidence_pass: float = 0.7
    ocr_confidence_warn: float = 0.45
    min_text_chars: int = 20
    # Document type classification (classify.py): score needed to call a type, and its lead over the runner-up.
    type_match_score: int = 4
    type_margin: int = 2
    # Text counts as "clearly read" (so finding no sign of the selected type means a different document)
    # at this OCR confidence and word count; below it, an unidentified document is reported as unclear.
    type_clear_text_confidence: float = 0.75
    type_clear_text_words: int = 8
    # Matching (0-1 similarity of normalized names)
    name_match_pass: float = 0.9
    name_match_warn: float = 0.75
    # Validity
    expiry_warning_days: int = 30
    address_proof_max_age_days: int = 90
    min_field_confidence: float = 0.5
    # Alteration indicators
    error_level_warn: float = 0.02


DEFAULT_RULES = Rules()
