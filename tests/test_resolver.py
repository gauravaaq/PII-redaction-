"""
Unit tests for the entity resolution module.
"""

from src.core.models import PIIEntity, ResolvedPIIEntity
from src.resolver.merge import SpanMerger
from src.resolver.canonicalizer import EntityCanonicalizer
from src.resolver.confidence import ConfidenceFusion
from src.resolver.entity_resolver import EntityResolver
from src.config.settings import AppSettings


def test_span_merger_overlapping() -> None:
    """Verifies overlapping character intervals are merged cleanly into single entities."""
    merger = SpanMerger()
    
    cand1 = PIIEntity(
        entity_type="PERSON", text="Kushal", start_offset=0, end_offset=6,
        confidence=0.90, source_engine="engine_a", page_index=0, block_index=0
    )
    cand2 = PIIEntity(
        entity_type="PERSON", text="Kushal Hegde", start_offset=0, end_offset=12,
        confidence=0.80, source_engine="engine_b", page_index=0, block_index=0
    )
    
    merged = merger.merge_overlapping_spans([cand1, cand2])
    assert len(merged) == 1
    # Should resolve to the longer span with the maximum confidence
    assert merged[0].text == "Kushal Hegde"
    assert merged[0].end_offset == 12


def test_entity_canonicalizer_variants() -> None:
    """Verifies that name prefixes are stripped and name variations are grouped."""
    canon = EntityCanonicalizer()
    
    # Prefix tests
    assert canon.canonicalize("Mr. Kushal Hegde", "PERSON") == "kushal hegde"
    assert canon.canonicalize("KSH International Limited", "COMPANY") == "ksh international"

    # Variant validation
    assert canon.are_variants("Kushal Subbayya Hegde", "Kushal Hegde", "PERSON") is True
    assert canon.are_variants("Mr. Kushal Hegde", "Kushal Hegde", "PERSON") is True
    assert canon.are_variants("John Miller", "Kushal Hegde", "PERSON") is False


def test_confidence_fusion_bonuses() -> None:
    """Verifies confidence fusion applies multi-engine agreement and context modifiers."""
    fusion = ConfidenceFusion()
    
    span1 = PIIEntity(
        entity_type="PERSON", text="Kushal", start_offset=0, end_offset=6,
        confidence=0.80, source_engine="regex"
    )
    span2 = PIIEntity(
        entity_type="PERSON", text="Kushal", start_offset=0, end_offset=6,
        confidence=0.70, source_engine="presidio"
    )
    
    # 1. Single engine, no context
    score = fusion.fuse([span1], has_context=False)
    assert score == 0.80

    # 2. Two engines agree, no context: +0.15 agreement bonus
    score_agree = fusion.fuse([span1, span2], has_context=False)
    assert score_agree == 0.80 + 0.15

    # 3. Two engines agree + context matches: +0.15 agreement + 0.20 context
    score_context = fusion.fuse([span1, span2], has_context=True)
    assert score_context == 1.0  # Max limit
