"""
Global replacements mapper.
Generates, stores, and coordinates deterministic replacement mappings.
"""

import hashlib
from src.core.models import ResolvedPIIEntity, MappingEntry, MappingTable
from src.mapper.base import IMapper
from src.mapper.faker_impl import FakerMapper
from src.config.settings import AppSettings
from src.utils.logging import get_logger


class Mapper:
    """Manages the mapping table tracking original PII to synthetic replacements."""

    def __init__(self, config: AppSettings, generator: IMapper | None = None) -> None:
        """Initializes the mapper with a generator engine.

        Args:
            config: Read-only AppSettings configurations.
            generator: Custom IMapper implementation (dependency injection).
        """
        self._config = config
        self._generator = generator or FakerMapper()
        self._global_seed = 42  # Base seed for reproducibility
        self._mappings: dict[str, MappingEntry] = {}
        
        # Family surname tracking: original surname -> fake surname
        self._surname_map: dict[str, str] = {}

    def _get_seeded_state(self, key: str) -> int:
        """Generates a stable integer seed from a string key."""
        hash_bytes = hashlib.sha256(f"{self._global_seed}:{key}".encode("utf-8")).digest()
        # Convert first 4 bytes to an unsigned integer (fits in 32-bit state seed)
        return int.from_bytes(hash_bytes[:4], byteorder="big")

    def _extract_surname(self, name: str) -> str:
        """Extracts the final word block as a surname."""
        parts = name.strip().split()
        return parts[-1] if parts else ""

    def resolve_consistent_fake(self, entity: ResolvedPIIEntity) -> str:
        """Generates a fake value, enforcing cross-entity and relational consistency rules.

        Args:
            entity: Target ResolvedPIIEntity.

        Returns:
            The generated synthetic string.
        """
        seed = self._get_seeded_state(entity.canonical_id)
        raw_fake = self._generator.generate_fake(entity, seed)

        # Enforce relational surname consistency for PERSON names
        if entity.entity_type == "PERSON":
            original_surname = self._extract_surname(entity.text)
            
            if original_surname:
                original_surname_lower = original_surname.lower()
                
                # Check if this original family surname has already been mapped to a fake surname
                if original_surname_lower in self._surname_map:
                    fake_surname = self._surname_map[original_surname_lower]
                    # Replace generated fake surname with the registered family fake surname
                    fake_parts = raw_fake.split()
                    if len(fake_parts) > 1:
                        fake_parts[-1] = fake_surname
                        raw_fake = " ".join(fake_parts)
                    else:
                        # Append the surname if generated name is single word
                        raw_fake = f"{raw_fake} {fake_surname}"
                else:
                    # Register new family mapping
                    fake_surname = self._extract_surname(raw_fake)
                    if fake_surname:
                        self._surname_map[original_surname_lower] = fake_surname

        return raw_fake

    def build_mapping_table(self, resolved_entities: list[ResolvedPIIEntity]) -> MappingTable:
        """Constructs a deterministic MappingTable mapping all original texts to fakes.

        Args:
            resolved_entities: List of ResolvedPIIEntity objects.

        Returns:
            MappingTable container.
        """
        logger = get_logger()
        logger.info("Building global replacement mappings table (entities: %d)", len(resolved_entities))

        entries = []
        global_seen = {}  # original_text.lower() -> fake_text
        
        for entity in resolved_entities:
            # Map canonical entity name to consistent fake
            if entity.text.lower() in global_seen:
                fake_text = global_seen[entity.text.lower()]
            else:
                fake_text = self.resolve_consistent_fake(entity)
                global_seen[entity.text.lower()] = fake_text
            
            # Map original values
            entry = MappingEntry(
                canonical_id=entity.canonical_id,
                original_text=entity.text,
                fake_text=fake_text,
                entity_type=entity.entity_type
            )
            self._mappings[entity.canonical_id] = entry
            entries.append(entry)

            # Map variant spans identically
            for span in entity.spans:
                if span.text != entity.text:
                    span_text_lower = span.text.lower()
                    if span_text_lower in global_seen:
                        span_fake = global_seen[span_text_lower]
                    else:
                        # For variant spans, if the entity is PERSON, we can generate a consistent fake name segment
                        if entity.entity_type == "PERSON" and span.text in entity.text:
                            span_fake = fake_text.split()[0] if fake_text.split() else fake_text
                        else:
                            span_fake = fake_text
                        global_seen[span_text_lower] = span_fake
                        
                    entries.append(MappingEntry(
                        canonical_id=entity.canonical_id,
                        original_text=span.text,
                        fake_text=span_fake,
                        entity_type=span.entity_type
                    ))

        # Filter duplicates in entries to ensure the final MappingTable has unique original_text mappings
        unique_entries = []
        seen_original = set()
        for e in entries:
            key = e.original_text.lower()
            if key not in seen_original:
                seen_original.add(key)
                unique_entries.append(e)

        logger.info("Replacements mapping complete (entries mapped: %d)", len(unique_entries))
        return MappingTable(entries=tuple(unique_entries))
