"""
Entity variant canonicalizer.
Normalizes text strings to cluster variants under a single canonical key.
"""

import re


class EntityCanonicalizer:
    """Provides text normalization methods to resolve variations of PII values."""

    def canonicalize(self, text: str, entity_type: str) -> str:
        """Normalizes an entity string based on its category type.

        Args:
            text: Raw matched string.
            entity_type: Standard UDM entity category (e.g. PERSON, EMAIL, PHONE).

        Returns:
            Clean canonical string representation.
        """
        if not text:
            return ""

        clean = text.strip()

        if entity_type == "PERSON":
            # Remove standard title prefixes
            clean = re.sub(r'^(?:Mr\.|Mrs\.|Ms\.|Shri|Smt\.?|Dr\.)\s*', '', clean, flags=re.IGNORECASE)
            # Remove punctuation marks and clean whitespace formatting
            clean = re.sub(r'[^\w\s]', '', clean)
            clean = re.sub(r'\s+', ' ', clean)
            return clean.strip().lower()

        elif entity_type == "COMPANY":
            # Strip standard legal suffix terms
            clean = re.sub(
                r'\s+(?:Private\s+Limited|Pvt\s+Ltd|Pty\s+Ltd|Pvt\.\s*Ltd\.|Ltd|Limited|LLP|Inc|Corp)\.?$', 
                '', 
                clean, 
                flags=re.IGNORECASE
            )
            clean = re.sub(r'[^\w\s]', '', clean)
            clean = re.sub(r'\s+', ' ', clean)
            return clean.strip().lower()

        elif entity_type == "EMAIL":
            # Email comparison is case-insensitive
            return clean.lower()

        elif entity_type == "PHONE":
            # Strip country codes, spacing, hyphens, and parentheses
            digits = "".join(char for char in clean if char.isdigit())
            # For Indian mobile numbers, capture last 10 digits
            if len(digits) > 10 and digits.startswith("91"):
                return digits[-10:]
            return digits

        elif entity_type in ("PAN", "AADHAAR", "CIN", "GSTIN", "DIN"):
            # Strip spacing, hyphens, and lowercase formatting
            return "".join(char for char in clean if not char.isspace()).upper()

        # Fallback normalization
        return clean.lower()

    def are_variants(self, val1: str, val2: str, entity_type: str) -> bool:
        """Checks if two strings refer to the same canonical entity.

        Handles common variant overlaps (e.g., "Kushal Hegde" vs "Kushal Subbayya Hegde").

        Args:
            val1: First value.
            val2: Second value.
            entity_type: Entity category type.

        Returns:
            True if values are identified as variations of the same target.
        """
        c1 = self.canonicalize(val1, entity_type)
        c2 = self.canonicalize(val2, entity_type)

        if not c1 or not c2:
            return False

        if c1 == c2:
            return True

        if entity_type == "PERSON":
            # If one name contains the other as components, they are likely variants
            words1 = set(c1.split())
            words2 = set(c2.split())
            
            # Require at least 2 matching name parts (e.g., first and last name)
            intersection = words1.intersection(words2)
            if len(intersection) >= 2:
                return True
            
            # Substring matching if one is a subset of the other
            if len(words1) > 1 and len(words2) > 1:
                if c1 in c2 or c2 in c1:
                    return True

        return False
