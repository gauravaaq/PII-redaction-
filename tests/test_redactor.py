"""
Unit tests for UDM text and image redactors.
"""

import io
from PIL import Image
from src.core.models import (
    UnifiedDocument, UnifiedPage, UnifiedBlock, UnifiedToken, 
    BlockType, Bbox, DocumentMetadata, MappingEntry, MappingTable
)
from src.redactor.text_redactor import TextRedactor
from src.redactor.image_redactor import ImageRedactor


def test_text_redactor_subs() -> None:
    """Verifies that UDM token and block text values are replaced matching mappings."""
    doc = UnifiedDocument(
        metadata=DocumentMetadata(title="Test"),
        pages=(UnifiedPage(
            page_index=0,
            dimensions=None,
            blocks=(UnifiedBlock(
                type=BlockType.PARAGRAPH,
                bbox=None,
                text="Hello Kushal",
                tokens=(UnifiedToken("Kushal", None, 6, 12, None),)
            ),)
        ),)
    )

    mapping = MappingTable(entries=(
        MappingEntry("person_001", "Kushal", "Vikram", "PERSON"),
    ))

    redactor = TextRedactor()
    redacted_doc, transformations = redactor.redact(doc, mapping)
    
    assert redacted_doc.pages[0].blocks[0].text == "Hello Vikram"
    assert len(redacted_doc.pages[0].blocks[0].tokens) == 0
    assert len(transformations) == 1
    assert transformations[0].original_text == "Kushal"
    assert transformations[0].fake_text == "Vikram"


def test_image_redactor_blur_and_qr_masks() -> None:
    """Verifies that image redactor modifies target image byte payloads."""
    # Create mock large image matching ID card criteria (e.g. 700x700)
    img = Image.new("RGB", (700, 700), color=(255, 255, 255))
    img_io = io.BytesIO()
    img.save(img_io, format="PNG")
    raw_bytes = img_io.getvalue()

    block = UnifiedBlock(
        type=BlockType.IMAGE,
        bbox=Bbox(0.0, 0.0, 1.0, 1.0),
        raw_bytes=raw_bytes,
        tokens=tuple()
    )

    mapping = MappingTable(entries=tuple())

    redactor = ImageRedactor()
    redacted_bytes = redactor.redact_image_bytes(raw_bytes, block, mapping)
    
    # Redacted bytes should be non-empty and differ from original due to masks drawn
    assert len(redacted_bytes) > 0
    assert redacted_bytes != raw_bytes
