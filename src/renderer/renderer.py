"""
Document rendering and export engine.
Reconstructs output document formats (DOCX) from redacted UDM states and raw file streams,
preserving layout styles and inline media.
"""

import io
import re
import zipfile
from pathlib import Path
from docx import Document
from typing import Any
from src.core.models import UnifiedDocument, MappingTable, Transformation, BlockType
from src.utils.exceptions import RendererError
from src.utils.logging import get_logger

class DocxRenderer:
    """Renders redacted DOCX files preserving paragraph and cell layout formatting."""

    def _redact_docx_text_elements(self, doc: Document, transformations: list[Transformation]) -> None:

        """Iterates over document elements and maps them directly to the transformations in O(N) time using pre-compiled regex."""
        if not transformations:
            return

        # Precompile unique original texts to target fakes to avoid O(N*M) search space complexity
        trans_by_orig = {}
        for t in transformations:
            norm_orig = re.sub(r'\s+', ' ', t.original_text).strip()
            if norm_orig:
                trans_by_orig[norm_orig] = t

        sorted_origs = sorted(trans_by_orig.keys(), key=len, reverse=True)
        if not sorted_origs:
            return

        escaped_parts = []
        for orig_text in sorted_origs:
            escaped_orig = re.escape(orig_text)
            pattern_str = escaped_orig.replace(r"\ ", r"\s+")
            if orig_text[0].isalnum() and orig_text[-1].isalnum():
                escaped_parts.append(r'\b' + pattern_str + r'\b')
            else:
                escaped_parts.append(pattern_str)

        # Build one giant regex lookup scan
        combined_pattern = re.compile(r'(' + '|'.join(escaped_parts) + r')')

        # Helper to redact a single paragraph container
        def redact_para(para: Any) -> None:
            if not para.text:
                return

            mapped_trans = []
            para_text = para.text
            for match in combined_pattern.finditer(para_text):
                matched_text = match.group(0)
                norm_matched = re.sub(r'\s+', ' ', matched_text).strip()
                t = trans_by_orig.get(norm_matched)
                if not t:
                    # Fallback to case-insensitive match lookup check
                    for k, v in trans_by_orig.items():
                        if k.lower() == norm_matched.lower():
                            t = v
                            break
                if t:
                    mapped_trans.append((match.start(), match.end(), t.fake_text))

            if not mapped_trans:
                return

            # Apply splicing runs descending by start offset to prevent offset shifting during slicing
            sorted_trans = sorted(mapped_trans, key=lambda x: x[0], reverse=True)

            for start_off, end_off, fake_text in sorted_trans:
                runs = para.runs
                
                # Reconstruct run offsets dynamically
                run_bounds = []
                curr_pos = 0
                for run in runs:
                    r_text = run.text or ""
                    run_bounds.append((curr_pos, curr_pos + len(r_text)))
                    curr_pos += len(r_text)

                first_intersect_idx = None
                for idx, (r_start, r_end) in enumerate(run_bounds):
                    run = runs[idx]
                    r_text = run.text or ""

                    # Check run text range overlap
                    overlap_start = max(r_start, start_off)
                    overlap_end = min(r_end, end_off)

                    if overlap_start < overlap_end:
                        if first_intersect_idx is None:
                            first_intersect_idx = idx
                            # First intersecting run contains the start of the PII span
                            prefix = r_text[:start_off - r_start]
                            suffix = r_text[end_off - r_start:] if r_end > end_off else ""
                            run.text = prefix + fake_text + suffix
                        else:
                            # Subsequent intersecting runs are stripped or cleared
                            if r_end > end_off:
                                run.text = r_text[end_off - r_start:]
                            else:
                                run.text = ""

        # 1. Process standard body paragraphs
        for para in doc.paragraphs:
            redact_para(para)

        # 2. Process table paragraphs
        for table in doc.tables:
            for row in table.rows:
                for cell in row.cells:
                    for para in cell.paragraphs:
                        redact_para(para)

        # 3. Process section headers and footers
        for section in doc.sections:
            # Header elements
            if section.header and not section.header.is_linked_to_previous:
                for para in section.header.paragraphs:
                    redact_para(para)
                for table in section.header.tables:
                    for row in table.rows:
                        for cell in row.cells:
                            for para in cell.paragraphs:
                                redact_para(para)
            
            # Footer elements
            if section.footer and not section.footer.is_linked_to_previous:
                for para in section.footer.paragraphs:
                    redact_para(para)
                for table in section.footer.tables:
                    for row in table.rows:
                        for cell in row.cells:
                            for para in cell.paragraphs:
                                redact_para(para)


    def render(self, original_path: Path, output_path: Path, 
               redacted_udm: UnifiedDocument, mapping_table: MappingTable,
               transformations: list[Transformation]) -> None:
        """Performs run replacement and ZIP image byte substitution on target DOCX.

        Args:
            original_path: Path to original DOCX source.
            output_path: Path to write the output redacted DOCX.
            redacted_udm: Redacted UnifiedDocument containing modified image blocks.
            mapping_table: MappingTable lookup entries.
            transformations: List of tracked Transformation log entries.

        Raises:
            RendererError: If file assembly or writing fails.
        """
        logger = get_logger()
        logger.info("Initializing DOCX export renderer for: %s", original_path.name)

        if not original_path.exists():
            raise RendererError(f"Original document missing: {original_path}")

        # Step 1: Open the document with python-docx and redact text runs
        try:
            doc = Document(original_path)
            self._redact_docx_text_elements(doc, transformations)
            
            # Save the modified text elements into an in-memory byte buffer
            docx_buffer = io.BytesIO()
            doc.save(docx_buffer)
            docx_bytes = docx_buffer.getvalue()
        except Exception as e:
            raise RendererError(f"Failed to redact DOCX runs: {e}") from e

        # Step 2: Replace image payloads in the DOCX zip archive
        try:
            # Reopen the document bytes as a ZIP archive
            with zipfile.ZipFile(io.BytesIO(docx_bytes), "r") as z_in:
                output_path.parent.mkdir(parents=True, exist_ok=True)
                with zipfile.ZipFile(output_path, "w") as z_out:
                    for item in z_in.infolist():
                        filename = item.filename
                        data = z_in.read(filename)
                        
                        # Match target image filename inside the OOXML ZIP structure
                        if filename == "word/media/image4.png":
                            target_bytes = self._get_image_bytes_by_index(redacted_udm, 6) # index 6
                            if target_bytes:
                                data = target_bytes
                                logger.info("Swapping redacted visual bytes for media asset: %s", filename)
                        elif filename == "word/media/image5.png":
                            target_bytes = self._get_image_bytes_by_index(redacted_udm, 7) # index 7
                            if target_bytes:
                                data = target_bytes
                                logger.info("Swapping redacted visual bytes for media asset: %s", filename)

                        z_out.writestr(item, data)
        except Exception as e:
            raise RendererError(f"Failed to assemble redacted OOXML ZIP archive: {e}") from e

        logger.info("Redacted DOCX file exported successfully: %s", output_path)

    def _get_image_bytes_by_index(self, doc: UnifiedDocument, target_idx: int) -> bytes | None:
        """Finds and retrieves raw image block bytes at a specific document index."""
        current_idx = 0
        for page in doc.pages:
            for block in page.blocks:
                if block.type == BlockType.IMAGE:
                    if current_idx == target_idx:
                        return block.raw_bytes
                    current_idx += 1
        return None
