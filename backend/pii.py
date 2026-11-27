from __future__ import annotations

import re
from typing import List, Tuple

# Lightweight regex patterns for common PII in support transcripts
_PII_PATTERNS = [
    (
        "EMAIL",
        re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"),
        "[EMAIL]",
    ),
    (
        "CARD_OR_AADHAAR",
        re.compile(r"\b(?:\d{4}[-\s]?){3,4}\b"),
        "[ID_NUMBER]",
    ),
    (
        "PHONE",
        re.compile(r"(?:\+?\d{1,3}[-\s]?)?\b[6-9]\d{9}\b|\b\d{3}[-.\s]\d{3}[-.\s]\d{4}\b"),
        "[PHONE]",
    ),
    (
        "PAN_ID",
        re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b"),
        "[GOV_ID]",
    ),
]


def mask_pii(text: str) -> Tuple[str, int, List[str]]:
    """
    Mask sensitive customer PII (emails, phone numbers, card/ID numbers)
    before sending a transcript to an external LLM API.

    Returns:
        (masked_text, total_redactions, list_of_detected_pii_types)
    """
    masked = text
    total_count = 0
    found_types: List[str] = []

    for label, pattern, replacement in _PII_PATTERNS:
        matches = pattern.findall(masked)
        if matches:
            total_count += len(matches)
            found_types.append(label)
            masked = pattern.sub(replacement, masked)

    return masked, total_count, found_types
