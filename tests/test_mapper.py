"""
Unit tests for the replacements mapping module.
"""

from src.core.models import ResolvedPIIEntity, PIIEntity
from src.mapper.faker_impl import FakerMapper
from src.mapper.mapper import Mapper
from src.config.settings import AppSettings


def test_deterministic_seeded_fake_values() -> None:
    """Verifies that the same seed always yields the identical synthetic replacement value."""
    mapper = Mapper(AppSettings())
    
    entity = ResolvedPIIEntity(
        canonical_id="person_001",
        entity_type="PERSON",
        text="Kushal Hegde",
        normalized_text="kushal hegde",
        confidence=0.95
    )
    
    fake1 = mapper.resolve_consistent_fake(entity)
    fake2 = mapper.resolve_consistent_fake(entity)
    
    # Assert exact value matching across runs
    assert fake1 == fake2


def test_family_surname_consistency() -> None:
    """Verifies that family members sharing the same surname are mapped to the same fake surname."""
    mapper = Mapper(AppSettings())
    
    member1 = ResolvedPIIEntity(
        canonical_id="person_001",
        entity_type="PERSON",
        text="Kushal Hegde",
        normalized_text="kushal hegde",
        confidence=0.95
    )
    
    member2 = ResolvedPIIEntity(
        canonical_id="person_002",
        entity_type="PERSON",
        text="Pushpa Hegde",
        normalized_text="pushpa hegde",
        confidence=0.95
    )
    
    fake1 = mapper.resolve_consistent_fake(member1)
    fake2 = mapper.resolve_consistent_fake(member2)
    
    # Surnames (the last word of the string) must match exactly
    surname1 = fake1.split()[-1]
    surname2 = fake2.split()[-1]
    
    assert surname1 == surname2
    # But first names must differ
    assert fake1 != fake2
