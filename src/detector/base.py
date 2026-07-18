"""
Base interfaces and class definitions for PII detectors.
"""

from abc import ABC, abstractmethod
from typing import Any
from src.core.models import UnifiedDocument, PIIEntity
from src.config.settings import AppSettings


class IPIIDetector(ABC):
    """Abstract interface defining the contract for all PII engine detector implementations."""

    @abstractmethod
    def detect(self, doc: UnifiedDocument, config: AppSettings, **kwargs: Any) -> list[PIIEntity]:
        """Identifies candidate PII entity spans inside a UnifiedDocument model.

        Args:
            doc: Normalized UnifiedDocument tree.
            config: Read-only AppSettings configurations.
            kwargs: Optional detector-specific execution overrides.

        Returns:
            List of detected candidate PIIEntity spans.
        """
        pass
