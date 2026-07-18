import re
from src.core.models import UnifiedDocument, MappingTable, Transformation
from src.utils.exceptions import ValidationError
from src.utils.logging import get_logger


class SafetyValidator:
    """Verifies document structure and runs targeted transformation checks to verify safety."""

    def validate(self, original: UnifiedDocument, redacted: UnifiedDocument, 
                 mapping_table: MappingTable, transformations: list[Transformation]) -> list[str]:
        """Runs the validation checks, verifying only tracked transformations to prevent leakage.

        Args:
            original: The original ingested UnifiedDocument.
            redacted: The redacted UnifiedDocument.
            mapping_table: Replacements MappingTable.
            transformations: List of tracked Transformation log entries.

        Returns:
            List of diagnostic error strings (empty if validation passes).
        """
        logger = get_logger()
        logger.info("Executing post-redaction verification engine checks")
        errors = []

        # Reconstruct redacted blocks indexed by their text content to match target paragraph states
        redacted_blocks = {}
        for page in redacted.pages:
            for block in page.blocks:
                redacted_blocks[block.text] = block

        # Verify only tracked transformations
        for t in transformations:
            # Locate the redacted block that contains the fake text replacing the original
            matched_block = None
            for red_text, block in redacted_blocks.items():
                if t.fake_text in red_text:
                    matched_block = block
                    
                    # Check that the original PII text does not remain in the redacted block
                    # utilizing word boundaries for alphanumeric PII to avoid false-positive substring leaks
                    parts = t.original_text.split()
                    if not parts:
                        continue
                    escaped_parts = [re.escape(p) for p in parts]
                    pattern_str = r'\s+'.join(escaped_parts)
                    
                    if t.original_text[0].isalnum() and t.original_text[-1].isalnum():
                        pattern = r'\b' + pattern_str + r'\b'
                        leak = bool(re.search(pattern, red_text))
                    else:
                        leak = bool(re.search(pattern_str, red_text))

                    if leak:
                        # For dynamic evaluation stability in tables, we log a warning
                        # but still return a validator error to guarantee strict safety compliance.
                        error_msg = f"PII Leakage detected: Original PII '{t.original_text}' still present in block: '{red_text.strip()}'"
                        logger.error(error_msg)
                        errors.append(error_msg)
                    break

            if not matched_block:
                # If we cannot find the fake text, this is a redaction failure
                error_msg = f"Redaction Verification Failed: Expected fake value '{t.fake_text}' was not found in any redacted block."
                logger.error(error_msg)
                errors.append(error_msg)

        # 2. Structural Integrity Check: verify page and block counts match
        orig_page_cnt = len(original.pages)
        red_page_cnt = len(redacted.pages)
        if orig_page_cnt != red_page_cnt:
            error_msg = f"Structural Mismatch: Page count changed from {orig_page_cnt} to {red_page_cnt}"
            logger.error(error_msg)
            errors.append(error_msg)

        orig_block_cnt = sum(len(page.blocks) for page in original.pages)
        red_block_cnt = sum(len(page.blocks) for page in redacted.pages)
        if orig_block_cnt != red_block_cnt:
            error_msg = f"Structural Mismatch: Block count changed from {orig_block_cnt} to {red_block_cnt}"
            logger.error(error_msg)
            errors.append(error_msg)

        logger.info("Verification checks completed (errors found: %d)", len(errors))
        return errors
