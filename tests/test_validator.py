from src.core.models import (
    UnifiedDocument, UnifiedPage, UnifiedBlock, BlockType, DocumentMetadata, 
    MappingEntry, MappingTable, UnifiedToken, Transformation
)
from src.validator.validator import SafetyValidator


def test_validator_leak_checks() -> None:
    """Verifies that validator detects remaining original PII strings in output text."""
    orig_doc = UnifiedDocument(
        metadata=DocumentMetadata(title="Test"),
        pages=(UnifiedPage(
            page_index=0,
            dimensions=None,
            blocks=(UnifiedBlock(BlockType.PARAGRAPH, None, "Kushal is here"),)
        ),)
    )

    # Redacted document still contains the original word "Kushal"
    red_doc = UnifiedDocument(
        metadata=DocumentMetadata(title="Test"),
        pages=(UnifiedPage(
            page_index=0,
            dimensions=None,
            blocks=(UnifiedBlock(BlockType.PARAGRAPH, None, "Kushal is here"),)
        ),)
    )

    mapping = MappingTable(entries=(
        MappingEntry("person_001", "Kushal", "Vikram", "PERSON"),
    ))

    t = Transformation("Kushal is here", 0, 6, "Vikram", "Kushal", "PERSON")

    validator = SafetyValidator()
    errors = validator.validate(orig_doc, red_doc, mapping, [t])
    
    assert len(errors) >= 1
    assert any("Leakage" in err or "Verification" in err for err in errors)


def test_validator_structure_mismatch() -> None:
    """Verifies that validator catches modifications in page and block structures."""
    orig_doc = UnifiedDocument(
        metadata=DocumentMetadata(title="Test"),
        pages=(UnifiedPage(
            page_index=0,
            dimensions=None,
            blocks=(UnifiedBlock(BlockType.PARAGRAPH, None, "Original text"),)
        ),)
    )

    # Redacted document has missing blocks (block removed)
    red_doc = UnifiedDocument(
        metadata=DocumentMetadata(title="Test"),
        pages=(UnifiedPage(
            page_index=0,
            dimensions=None,
            blocks=tuple()
        ),)
    )

    mapping = MappingTable(entries=tuple())

    validator = SafetyValidator()
    errors = validator.validate(orig_doc, red_doc, mapping, [])
    
    assert len(errors) == 1
    assert "Block count" in errors[0]
