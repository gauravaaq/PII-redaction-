"""
OCR engine implementation using RapidOCR/PaddleOCR.
Extracts text and spatial bounding coordinates from raw image blocks.
"""

from abc import ABC, abstractmethod
import io
from PIL import Image
from src.core.models import Bbox, UnifiedToken, NativeReference
from src.utils.exceptions import OCRError
from src.utils.logging import get_logger

# Import RapidOCR safely
try:
    from rapidocr_onnxruntime import RapidOCR
    HAS_RAPID_OCR = True
except ImportError:
    HAS_RAPID_OCR = False

# Import PaddleOCR safely
try:
    from paddleocr import PaddleOCR
    HAS_PADDLE_OCR = True
except ImportError:
    HAS_PADDLE_OCR = False


class IOCREngine(ABC):
    """Abstract interface defining the visual OCR text extraction contract."""

    @abstractmethod
    def extract_text_tokens(self, raw_bytes: bytes, parent_block_idx: int) -> tuple[UnifiedToken, ...]:
        """Performs layout text extraction from raw image bytes.

        Args:
            raw_bytes: Raw compressed image data (PNG/JPEG).
            parent_block_idx: Key identifier index path of parent UDM block.

        Returns:
            Tuple of UnifiedToken objects containing recognized texts and bounding coordinates.

        Raises:
            OCRError: If visual character segmentation fails.
        """
        pass


class RapidOCREngine(IOCREngine):
    """Concrete OCR engine wrapper utilizing RapidOCR (ONNX execution runtime)."""

    def __init__(self) -> None:
        """Initializes the RapidOCR engine."""
        self._engine = None
        if HAS_RAPID_OCR:
            self._engine = RapidOCR()
        elif HAS_PADDLE_OCR:
            self._engine = PaddleOCR(use_angle_cls=True, lang="en")
        else:
            get_logger().warning("OCR engines (RapidOCR / PaddleOCR) are not installed. Loader will run in mock mode.")

    def extract_text_tokens(self, raw_bytes: bytes, parent_block_idx: int) -> tuple[UnifiedToken, ...]:
        """Extracts text tokens with exact coordinates from visual image boundaries.

        Args:
            raw_bytes: PNG or JPEG raw bytes.
            parent_block_idx: Bounding parent UDM block index.

        Returns:
            UnifiedToken tuple.
        """
        logger = get_logger()
        if not raw_bytes:
            return tuple()

        # Try to open the visual canvas from raw byte streams
        try:
            image = Image.open(io.BytesIO(raw_bytes))
            width, height = image.size
        except Exception as e:
            raise OCRError(f"OCR failed to parse raw image stream: {e}") from e

        # Fallback if no engine dependency exists in runtime environment
        if not self._engine:
            logger.warning("No OCR engine found in classpath. Skipping character segmentation on block: %d", parent_block_idx)
            return tuple()

        logger.debug("Executing visual OCR segment analysis on image (%dx%d)", width, height)
        tokens = []

        try:
            # Run engine detection (RapidOCR takes PIL image directly)
            if HAS_RAPID_OCR:
                # RapidOCR engine call
                result, _ = self._engine(raw_bytes)
            else:
                # PaddleOCR engine call
                # PaddleOCR requires path or numpy array
                import numpy as np
                img_array = np.array(image)
                result = self._engine.ocr(img_array, cls=True)[0]

            if not result:
                return tuple()

            current_char_offset = 0
            for item in result:
                # RapidOCR output format: [box, text, confidence]
                # box: [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]
                box, text_val, conf = item[0], item[1], item[2]
                
                # Check confidence score bounds
                if float(conf) < 0.40:
                    continue

                # Parse coordinates and normalize relative to image boundaries
                x0, y0 = float(box[0][0]), float(box[0][1])
                x1, y1 = float(box[2][0]), float(box[2][1])

                bbox = Bbox(
                    x0=x0 / width if width > 0 else 0.0,
                    y0=y0 / height if height > 0 else 0.0,
                    x1=x1 / width if width > 0 else 1.0,
                    y1=y1 / height if height > 0 else 1.0
                )

                ref = NativeReference(
                    container_type="ocr_image_block",
                    index_path=(parent_block_idx,),
                    start_char=current_char_offset,
                    end_char=current_char_offset + len(text_val)
                )

                # Tokenize segmented line text into individual words
                words = text_val.split()
                line_len = len(text_val)
                word_offset = 0

                for word in words:
                    start_idx = text_val.find(word, word_offset)
                    end_idx = start_idx + len(word)
                    word_offset = end_idx

                    # Interpolate word bounding coordinates inside the segment line box
                    token_x0 = x0 + (start_idx / line_len) * (x1 - x0)
                    token_x1 = x0 + (end_idx / line_len) * (x1 - x0)

                    token_bbox = Bbox(
                        x0=token_x0 / width if width > 0 else 0.0,
                        y0=y0 / height if height > 0 else 0.0,
                        x1=token_x1 / width if width > 0 else 1.0,
                        y1=y1 / height if height > 0 else 1.0
                    )

                    tokens.append(UnifiedToken(
                        text=word,
                        bbox=token_bbox,
                        start_offset=current_char_offset + start_idx,
                        end_offset=current_char_offset + end_idx,
                        reference=ref
                    ))

                current_char_offset += len(text_val) + 1

        except Exception as e:
            raise OCRError(f"OCR run encountered runtime segment failure: {e}") from e

        logger.debug("OCR complete. Found %d text tokens on image block %d", len(tokens), parent_block_idx)
        return tuple(tokens)
