"""
Regex pattern-based PII detector implementation.
Uses compiled regex matches to identify structured fields (emails, phones, IDs).
"""

import re
from src.core.models import UnifiedDocument, PIIEntity, Bbox
from src.detector.base import IPIIDetector
from src.config.settings import AppSettings
from src.utils.logging import get_logger

# Verhoeff validation lookup tables
VERHOEFF_D = [
    [0, 1, 2, 3, 4, 5, 6, 7, 8, 9],
    [1, 2, 3, 4, 0, 6, 7, 8, 9, 5],
    [2, 3, 4, 0, 1, 7, 8, 9, 5, 6],
    [3, 4, 0, 1, 2, 8, 9, 5, 6, 7],
    [4, 0, 1, 2, 3, 9, 5, 6, 7, 8],
    [5, 9, 8, 7, 6, 0, 4, 3, 2, 1],
    [6, 5, 9, 8, 7, 1, 0, 4, 3, 2],
    [7, 6, 5, 9, 8, 2, 1, 0, 4, 3],
    [8, 7, 6, 5, 9, 3, 2, 1, 0, 4],
    [9, 8, 7, 6, 5, 4, 3, 2, 1, 0]
]

VERHOEFF_P = [
    [0, 1, 2, 3, 4, 5, 6, 7, 8, 9],
    [1, 5, 7, 6, 2, 8, 3, 0, 9, 4],
    [5, 8, 0, 3, 7, 9, 6, 1, 4, 2],
    [8, 9, 1, 6, 0, 4, 3, 5, 2, 7],
    [9, 4, 5, 3, 1, 2, 6, 8, 7, 0],
    [4, 2, 8, 6, 5, 7, 3, 9, 0, 1],
    [2, 7, 9, 3, 8, 0, 6, 4, 1, 5],
    [7, 0, 4, 6, 9, 1, 3, 2, 5, 8]
]


def validate_aadhaar_verhoeff(num_str: str) -> bool:
    """Performs Verhoeff check-sum validation on a 12-digit numeric sequence.

    Args:
        num_str: Standard digit string representation.

    Returns:
        True if check-sum verifies successfully.
    """
    digits = [int(char) for char in num_str if char.isdigit()]
    if len(digits) != 12:
        return False
    c = 0
    for idx, digit in enumerate(reversed(digits)):
        c = VERHOEFF_D[c][VERHOEFF_P[idx % 8][digit]]
    return c == 0


class RegexPIIDetector(IPIIDetector):
    """Regex scanner matching compiled pattern rules for structured PII from the centralized registry."""

    def __init__(self) -> None:
        """Initializes the registry-driven patterns."""
        from src.core.registry import global_registry
        self._registry = global_registry

    def detect(self, doc: UnifiedDocument, config: AppSettings) -> list[PIIEntity]:
        """Identifies structured patterns and returns candidate entities.

        Args:
            doc: Normalized UnifiedDocument.
            config: Read-only AppSettings configurations.

        Returns:
            List of detected PIIEntity objects.
        """
        logger = get_logger()
        logger.debug("Running Registry-driven RegexPIIDetector scanning loops")
        entities = []

        base_confidence = config.weights.regex
        specs = self._registry.get_all_specs()

        for p_idx, page in enumerate(doc.pages):
            for b_idx, block in enumerate(page.blocks):
                text = block.text
                if not text:
                    continue

                for spec in specs:
                    if not spec.regex_pattern:
                        continue
                    
                    for match in spec.regex_pattern.finditer(text):
                        match_text = match.group()
                        start_offset = match.start()
                        end_offset = match.end()

                        # Run custom validation check if defined (e.g. Aadhaar Verhoeff)
                        if spec.validator and not spec.validator(match_text):
                            continue

                        # Interpolate spatial coordinates based on character offsets
                        match_bbox = None
                        if block.bbox:
                            width = block.bbox.x1 - block.bbox.x0
                            x0 = block.bbox.x0 + (start_offset / len(text)) * width
                            x1 = block.bbox.x0 + (end_offset / len(text)) * width
                            match_bbox = Bbox(x0, block.bbox.y0, x1, block.bbox.y1)

                        entities.append(PIIEntity(
                            entity_type=spec.name,
                            text=match_text,
                            start_offset=start_offset,
                            end_offset=end_offset,
                            confidence=base_confidence,
                            source_engine="regex",
                            bbox=match_bbox,
                            page_index=p_idx,
                            block_index=b_idx
                        ))

        logger.debug("RegexPIIDetector scanner found %d PII candidates", len(entities))
        return entities

