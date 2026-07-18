import re
from src.core.models import (
    UnifiedDocument, UnifiedPage, UnifiedBlock, MappingTable, Transformation
)
from src.utils.logging import get_logger


class TextRedactor:
    """Modifies block text values inside UDM models matching PII maps using character offsets."""

    def redact(self, doc: UnifiedDocument, mapping_table: MappingTable) -> tuple[UnifiedDocument, list[Transformation]]:
        """Walks the UDM tree, generating span transformations and splicing block texts.

        Args:
            doc: Normalized UnifiedDocument.
            mapping_table: MappingTable containing replacements.

        Returns:
            Tuple of (Redacted UnifiedDocument, list of recorded Transformation objects).
        """
        logger = get_logger()
        logger.info("Executing UDM span transformation engine on document: %s", doc.metadata.title)

        # Sort mapping table entries by original text length descending to ensure longer matches take precedence
        sorted_entries = sorted(mapping_table.entries, key=lambda e: len(e.original_text), reverse=True)

        transformations = []
        redacted_pages = []

        for page in doc.pages:
            redacted_blocks = []
            for block in page.blocks:
                block_text = block.text
                block_original_text = block.text
                block_trans = []

                # Find all exact coordinate matches of original PII in block text
                for entry in sorted_entries:
                    orig = entry.original_text
                    if not orig or len(orig) < 1:
                        continue
                    
                    # Construct regex pattern with word boundaries for word-based PII
                    # to prevent partial word matching (e.g., matching "in" in "being")
                    # Replace literal spaces with whitespace wildcard \s+ to match newlines/tabs
                    parts = orig.split()
                    if not parts:
                        continue
                    escaped_parts = [re.escape(p) for p in parts]
                    pattern_str = r'\s+'.join(escaped_parts)
                    
                    if orig[0].isalnum() and orig[-1].isalnum():
                        pattern = r'\b' + pattern_str + r'\b'
                    else:
                        pattern = pattern_str

                    for match in re.finditer(pattern, block_original_text):
                        start_offset = match.start()
                        end_offset = match.end()
                        
                        # Verify that this span does not overlap with already matched spans in the block
                        overlap = False
                        for trans in block_trans:
                            if not (end_offset <= trans.start_offset or start_offset >= trans.end_offset):
                                overlap = True
                                break
                        
                        if not overlap:
                            t = Transformation(
                                block_original_text=block_original_text,
                                start_offset=start_offset,
                                end_offset=end_offset,
                                fake_text=entry.fake_text,
                                original_text=entry.original_text,
                                entity_type=entry.entity_type
                            )
                            block_trans.append(t)
                            transformations.append(t)

                # Sort transformations for this block descending by start offset
                # and apply them right-to-left using exact character offset splicing (NO text.replace!)
                block_trans_sorted = sorted(block_trans, key=lambda tx: tx.start_offset, reverse=True)
                for tx in block_trans_sorted:
                    block_text = block_text[:tx.start_offset] + tx.fake_text + block_text[tx.end_offset:]

                # Remove the token loop completely (tokens = empty tuple)
                redacted_blocks.append(UnifiedBlock(
                    type=block.type,
                    bbox=block.bbox,
                    text=block_text,
                    tokens=(),
                    raw_bytes=block.raw_bytes,
                    mime_type=block.mime_type
                ))

            redacted_pages.append(UnifiedPage(
                page_index=page.page_index,
                dimensions=page.dimensions,
                blocks=tuple(redacted_blocks)
            ))

        logger.info("UDM span transformation complete. Total transformations logged: %d", len(transformations))

        redacted_doc = UnifiedDocument(
            metadata=doc.metadata,
            pages=tuple(redacted_pages)
        )
        return redacted_doc, transformations
