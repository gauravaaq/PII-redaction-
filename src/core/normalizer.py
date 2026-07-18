"""
Document layout and text normalizer.
Applies Unicode normalization (NFKC), cleanups redundant whitespace characters,
and adjusts UDM token bounds and character index offsets.
"""

import re
import unicodedata
from src.core.models import (
    UnifiedDocument, UnifiedPage, UnifiedBlock, UnifiedToken, Bbox
)
from src.utils.logging import get_logger


class DocumentNormalizer:
    """Performs Unicode NFKC normalization and token alignment on UnifiedDocuments."""

    def normalize_text(self, text: str) -> str:
        """Applies Unicode NFKC normalization and strips trailing/leading whitespaces.

        Args:
            text: Raw input string.

        Returns:
            Normalized clean string.
        """
        if not text:
            return ""
        # Apply standard NFKC normalization (reconciles ligatures and visual characters)
        normalized = unicodedata.normalize("NFKC", text)
        # Collapse multiple spaces to a single space
        normalized = re.sub(r' +', ' ', normalized)
        return normalized

    def normalize_token(self, token: UnifiedToken) -> UnifiedToken:
        """Normalizes text within a UnifiedToken, preserving its positional metadata.

        Args:
            token: UnifiedToken container.

        Returns:
            UnifiedToken containing normalized text content.
        """
        normalized_text = self.normalize_text(token.text)
        return UnifiedToken(
            text=normalized_text,
            bbox=token.bbox,
            start_offset=token.start_offset,
            end_offset=token.start_offset + len(normalized_text),
            reference=token.reference
        )

    def normalize_block(self, block: UnifiedBlock) -> UnifiedBlock:
        """Normalizes block text and aligns token character offsets.

        Args:
            block: Raw UnifiedBlock model.

        Returns:
            UnifiedBlock with normalized text and aligned tokens.
        """
        normalized_text = self.normalize_text(block.text)
        
        # Normalize and align child tokens
        normalized_tokens = []
        current_offset = 0
        for token in block.tokens:
            norm_token_text = self.normalize_text(token.text)
            
            # Find the position of the normalized token inside the normalized block text
            # to keep offsets aligned with the parent block text.
            start_pos = normalized_text.find(norm_token_text, current_offset)
            if start_pos == -1:
                # Fallback to appending at the current tracking boundary if exact match fails
                start_pos = current_offset
            
            end_pos = start_pos + len(norm_token_text)
            current_offset = end_pos

            normalized_tokens.append(UnifiedToken(
                text=norm_token_text,
                bbox=token.bbox,
                start_offset=start_pos,
                end_offset=end_pos,
                reference=token.reference
            ))

        return UnifiedBlock(
            type=block.type,
            bbox=block.bbox,
            text=normalized_text,
            tokens=tuple(normalized_tokens),
            raw_bytes=block.raw_bytes,
            mime_type=block.mime_type
        )

    def normalize(self, doc: UnifiedDocument) -> UnifiedDocument:
        """Walks the document tree and returns a normalized copy.

        Args:
            doc: Raw parsed UnifiedDocument.

        Returns:
            Normalized UnifiedDocument.
        """
        logger = get_logger()
        logger.info("Normalizing text and character alignments in UnifiedDocument: %s", doc.metadata.title)

        normalized_pages = []
        for page in doc.pages:
            normalized_blocks = []
            for block in page.blocks:
                normalized_blocks.append(self.normalize_block(block))
            
            normalized_pages.append(UnifiedPage(
                page_index=page.page_index,
                dimensions=page.dimensions,
                blocks=tuple(normalized_blocks)
            ))

        logger.debug("Unicode normalization complete (pages processed: %d)", len(normalized_pages))

        return UnifiedDocument(
            metadata=doc.metadata,
            pages=tuple(normalized_pages)
        )
