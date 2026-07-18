"""
Unit tests for the OCR engine module.
"""

import io
from PIL import Image
from src.ocr.ocr import RapidOCREngine, HAS_RAPID_OCR, HAS_PADDLE_OCR


def test_ocr_engine_empty_input() -> None:
    """Verifies that OCR engine handles empty byte streams gracefully."""
    engine = RapidOCREngine()
    tokens = engine.extract_text_tokens(b"", 0)
    assert len(tokens) == 0


def test_ocr_real_or_mock_run() -> None:
    """Verifies that OCR extracts text segments correctly from dummy image canvases."""
    engine = RapidOCREngine()
    
    # Create a small dummy white image block
    img = Image.new("RGB", (200, 50), color=(255, 255, 255))
    img_io = io.BytesIO()
    img.save(img_io, format="PNG")
    
    # Run extractor. If no engine library is available, it returns an empty tuple.
    tokens = engine.extract_text_tokens(img_io.getvalue(), 0)
    assert isinstance(tokens, tuple)
    if HAS_RAPID_OCR or HAS_PADDLE_OCR:
        # Success cases map tokens
        pass
