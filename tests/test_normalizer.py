"""
Unit tests for the UDM normalizer module.
"""

from src.core.models import UnifiedBlock, UnifiedToken, BlockType, Bbox
from src.core.normalizer import DocumentNormalizer


def test_unicode_normalization() -> None:
    """Verifies Unicode normalization maps ligatures and cleans formatting whitespace."""
    norm = DocumentNormalizer()
    assert norm.normalize_text("ﬁﬃ  office") == "fiffi office"
    assert norm.normalize_text("") == ""


def test_token_offset_alignment() -> None:
    """Verifies that block normalization realigns token boundary offsets correctly."""
    norm = DocumentNormalizer()
    
    token = UnifiedToken(
        text="ﬁﬃ",
        bbox=Bbox(0.0, 0.0, 10.0, 10.0),
        start_offset=0,
        end_offset=2,
        reference=None
    )
    
    block = UnifiedBlock(
        type=BlockType.PARAGRAPH,
        bbox=Bbox(0.0, 0.0, 100.0, 20.0),
        text="ﬁﬃ office",
        tokens=(token,)
    )
    
    norm_block = norm.normalize_block(block)
    assert norm_block.text == "fiffi office"
    assert norm_block.tokens[0].text == "fiffi"
    assert norm_block.tokens[0].start_offset == 0
    assert norm_block.tokens[0].end_offset == 5
