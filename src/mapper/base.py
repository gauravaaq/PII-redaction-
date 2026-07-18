"""
Mapper interfaces.
Defines the replacement text generation contract.
"""

from abc import ABC, abstractmethod
from src.core.models import ResolvedPIIEntity


class IMapper(ABC):
    """Abstract interface defining the synthetic fake value generator contract."""

    @abstractmethod
    def generate_fake(self, entity: ResolvedPIIEntity, seed: int) -> str:
        """Generates a realistic, deterministic synthetic fake value based on category type.

        Args:
            entity: ResolvedPIIEntity metadata wrapper.
            seed: Target random state integer seed.

        Returns:
            Seeded synthetic replacement string.
        """
        pass
