"""
Unit tests for the PII detection module.
"""

from pathlib import Path
from src.core.models import (
    UnifiedDocument, UnifiedPage, UnifiedBlock, BlockType, Bbox, DocumentMetadata
)
from src.config.settings import AppSettings
from src.detector.regex import RegexPIIDetector, validate_aadhaar_verhoeff
from src.detector.context import ContextPIIDetector
from src.detector.orchestrator import DetectionOrchestrator


def test_aadhaar_checksum_validation() -> None:
    """Verifies that Verhoeff checksum successfully accepts valid Aadhaars and rejects invalid sequences."""
    # Real validation card number from KSH prospectus: 294365933461
    assert validate_aadhaar_verhoeff("2943 6593 3461") is True
    # Mismatched digits fail
    assert validate_aadhaar_verhoeff("1234 5678 9012") is False


def test_regex_pii_detector_matches() -> None:
    """Verifies that the Regex scanner correctly extracts emails and PAN targets."""
    doc = UnifiedDocument(
        metadata=DocumentMetadata(title="Test"),
        pages=(UnifiedPage(
            page_index=0,
            dimensions=None,
            blocks=(UnifiedBlock(
                type=BlockType.PARAGRAPH,
                bbox=Bbox(0.0, 0.0, 1.0, 1.0),
                text="Send email to test.user@nuvama.com and verify PAN: ABCDE1234F"
            ),)
        ),)
    )
    
    config = AppSettings()
    detector = RegexPIIDetector()
    entities = detector.detect(doc, config)
    
    types = [e.entity_type for e in entities]
    assert "EMAIL" in types
    assert "PAN" in types
    
    # Assert values
    email_entity = [e for e in entities if e.entity_type == "EMAIL"][0]
    assert email_entity.text == "test.user@nuvama.com"


def test_context_table_detector() -> None:
    """Verifies that table cells receive appropriate context labeling."""
    doc = UnifiedDocument(
        metadata=DocumentMetadata(title="Test Table"),
        pages=(UnifiedPage(
            page_index=0,
            dimensions=None,
            blocks=(UnifiedBlock(
                type=BlockType.TABLE,
                bbox=Bbox(0.0, 0.0, 1.0, 1.0),
                text="Name | DIN | Address\nKushal Hegde | 00135070 | Pune Road"
            ),)
        ),)
    )
    
    config = AppSettings()
    detector = ContextPIIDetector()
    entities = detector.detect(doc, config)
    
    types = [e.entity_type for e in entities]
    assert "PERSON" in types
    assert "DIN" in types
    assert "ADDRESS" in types
