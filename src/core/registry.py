"""
Extensible specification registry for PII types.
Provides a single source of truth for adding, detecting, and redacting PII categories.
"""

import re
from dataclasses import dataclass
from typing import Callable, Any

@dataclass
class PIISpec:
    """Defines the detection, validation, and redaction rules for a single PII category."""
    name: str                                         # Unique internal name (e.g. "PERSON", "PAN")
    display_name: str                                 # Human-readable name
    regex_pattern: re.Pattern | None = None           # Optional regex pattern for L1 detection
    presidio_entity: str | None = None                # Optional Presidio entity name for L2 detection
    faker_provider: str | None = None                 # Faker provider method name (e.g. "name", "email")
    validator: Callable[[str], bool] | None = None    # Optional checksum or validation function
    custom_faker: Callable[[Any], str] | None = None  # Optional custom fake generator function

class PIIRegistry:
    """Central registry holding definitions of all active PII categories."""
    
    def __init__(self) -> None:
        self._specs: dict[str, PIISpec] = {}
        self._initialize_defaults()

    def register(self, spec: PIISpec) -> None:
        """Registers a new PII specification. Makes extending to new PII types trivial.
        
        Args:
            spec: The PIISpec rule definition.
        """
        self._specs[spec.name] = spec

    def get_spec(self, name: str) -> PIISpec | None:
        """Retrieves specification details by PII type name."""
        return self._specs.get(name)

    def get_all_specs(self) -> list[PIISpec]:
        """Returns all registered PII specifications."""
        return list(self._specs.values())

    def _initialize_defaults(self) -> None:
        """Registers default out-of-the-box specs matching assignment requirements."""
        
        # 1. Full Names
        self.register(PIISpec(
            name="PERSON",
            display_name="Full Name",
            presidio_entity="PERSON",
            faker_provider="name"
        ))

        # 2. Email Addresses
        self.register(PIISpec(
            name="EMAIL",
            display_name="Email Address",
            regex_pattern=re.compile(r'\b[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}\b', re.IGNORECASE),
            presidio_entity="EMAIL_ADDRESS",
            faker_provider="email"
        ))

        # 3. Phone Numbers
        self.register(PIISpec(
            name="PHONE",
            display_name="Phone Number",
            regex_pattern=re.compile(r'(?:\+91[\s-]?)?(?:0)?[6-9]\d{9}|\b(?:0\d{2,4})[\s-]?\d{6,8}\b'),
            presidio_entity="PHONE_NUMBER",
            faker_provider="phone_number"
        ))

        # 4. Company/Organization Names
        self.register(PIISpec(
            name="COMPANY",
            display_name="Company Name",
            presidio_entity="COMPANY",
            faker_provider="company"
        ))

        # 5. Mailing/Physical Addresses
        self.register(PIISpec(
            name="ADDRESS",
            display_name="Physical Address",
            presidio_entity="LOCATION",
            faker_provider="address"
        ))

        # 6. Social Security Numbers (SSNs)
        self.register(PIISpec(
            name="SSN",
            display_name="Social Security Number",
            regex_pattern=re.compile(r'\b\d{3}-\d{2}-\d{4}\b'),
            presidio_entity="US_SSN",
            faker_provider="ssn"
        ))

        # 7. Credit Card Numbers
        self.register(PIISpec(
            name="CREDIT_CARD",
            display_name="Credit Card Number",
            regex_pattern=re.compile(r'\b(?:\d{4}[\s-]?){3}\d{4}\b'),
            presidio_entity="CREDIT_CARD",
            faker_provider="credit_card"
        ))

        # 8. Dates of Birth
        self.register(PIISpec(
            name="DATE",
            display_name="Date of Birth / Date",
            regex_pattern=re.compile(
                r'\b\d{1,2}[/\-\.]\d{1,2}[/\-\.]\d{2,4}\b|'
                r'\b\d{1,2}(?:st|nd|rd|th)?\s+(?:January|February|March|April|May|June|July|August|September|October|November|December)\s*,?\s*\d{4}\b|'
                r'\b(?:January|February|March|April|May|June|July|August|September|October|November|December)\s+\d{1,2},?\s+\d{4}\b',
                re.IGNORECASE
            ),
            presidio_entity="DATE_TIME",
            faker_provider="date"
        ))

        # 9. IP Addresses
        self.register(PIISpec(
            name="IP_ADDRESS",
            display_name="IP Address",
            regex_pattern=re.compile(
                r'\b(?:(?:25[0-5]|2[0-4][0-9]|[01]?[0-9][0-9]?)\.){3}'
                r'(?:25[0-5]|2[0-4][0-9]|[01]?[0-9][0-9]?)\b'
            ),
            presidio_entity="IP_ADDRESS",
            faker_provider="ipv4"
        ))

        # 10. Indian PAN Cards (Verify structure and add validator check)
        self.register(PIISpec(
            name="PAN",
            display_name="PAN Card Number",
            regex_pattern=re.compile(r'\b[A-Z]{5}\d{4}[A-Z]\b'),
            presidio_entity="IN_PAN",
            custom_faker=lambda faker: faker.bothify("?????####?")
        ))

        # 11. Indian Aadhaar Card (Verify checksum using Verhoeff validation)
        # Verhoeff tables definition for Aadhaar validation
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
        
        def validate_aadhaar(num_str: str) -> bool:
            digits = [int(char) for char in num_str if char.isdigit()]
            if len(digits) != 12:
                return False
            c = 0
            for idx, digit in enumerate(reversed(digits)):
                c = VERHOEFF_D[c][VERHOEFF_P[idx % 8][digit]]
            return c == 0

        self.register(PIISpec(
            name="AADHAAR",
            display_name="Aadhaar Card Number",
            regex_pattern=re.compile(r'\b\d{4}\s?\d{4}\s?\d{4}\b'),
            presidio_entity="IN_AADHAAR",
            custom_faker=lambda faker: faker.bothify("#### #### ####"),
            validator=validate_aadhaar
        ))

# Global registry instance
global_registry = PIIRegistry()
