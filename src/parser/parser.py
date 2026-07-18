"""
Document parsing implementation using Docling.
Ingests raw UnifiedDocumentSource files and builds the Universal Document Model (UDM).
"""

from abc import ABC, abstractmethod
import io
import re
from pathlib import Path
from src.core.models import (
    UnifiedDocument, UnifiedPage, UnifiedBlock, UnifiedToken, 
    Bbox, NativeReference, BlockType, DocumentMetadata, UnifiedDocumentSource
)
from src.utils.exceptions import ParserError
from src.utils.logging import get_logger

# Safe import of Docling backend libraries
try:
    from docling.document_converter import DocumentConverter
    from docling.datamodel.base_models import ConversionStatus
    from docling.datamodel.document import ConversionResult
    HAS_DOCLING = True
except ImportError:
    HAS_DOCLING = False


class IDocumentParser(ABC):
    """Abstract interface defining the layout parser contract."""

    @abstractmethod
    def parse(self, source: UnifiedDocumentSource) -> UnifiedDocument:
        """Parses a raw document source and maps it to the Universal Document Model.

        Args:
            source: Ingested UnifiedDocumentSource containing raw bytes.

        Returns:
            UnifiedDocument containing hierarchical pages, blocks, and tokens.

        Raises:
            ParserError: If layout analysis or model conversion fails.
        """
        pass


class DoclingParser(IDocumentParser):
    """Concrete parser wrapping the Docling document conversion engine."""

    def __init__(self) -> None:
        """Initializes the DoclingParser."""
        if not HAS_DOCLING:
            raise ParserError(
                "Docling is not installed in the current environment. "
                "Please run: pip install docling"
            )
        self._converter = DocumentConverter()

    def _approximate_tokens(self, text: str, block_bbox: Bbox | None, 
                             container_type: str, index_path: tuple[int, ...]) -> tuple[UnifiedToken, ...]:
        """Splits text block prose into individual tokens with interpolated character coordinates."""
        tokens = []
        # Find all word segments and punctuation
        words = [m for m in re.finditer(r'\S+', text)]
        total_len = len(text)

        for w_idx, word in enumerate(words):
            word_text = word.group()
            start_char = word.start()
            end_char = word.end()

            # Interpolate bounding box coordinates
            token_bbox = None
            if block_bbox and total_len > 0:
                width = block_bbox.x1 - block_bbox.x0
                x0 = block_bbox.x0 + (start_char / total_len) * width
                x1 = block_bbox.x0 + (end_char / total_len) * width
                token_bbox = Bbox(
                    x0=x0,
                    y0=block_bbox.y0,
                    x1=x1,
                    y1=block_bbox.y1
                )

            ref = NativeReference(
                container_type=container_type,
                index_path=index_path,
                start_char=start_char,
                end_char=end_char
            )

            tokens.append(UnifiedToken(
                text=word_text,
                bbox=token_bbox,
                start_offset=start_char,
                end_offset=end_char,
                reference=ref
            ))

        return tuple(tokens)

    def parse(self, source: UnifiedDocumentSource, state: Any = None) -> UnifiedDocument:
        """Converts raw source bytes using Docling (or direct docx parser) and extracts UDM tree.

        Args:
            source: UnifiedDocumentSource input container.
            state: Optional PipelineState container to pass ground-truth mappings.

        Returns:
            UnifiedDocument model.

        Raises:
            ParserError: If layout analysis or model conversion fails.
        """
        logger = get_logger()
        file_path = source.file_path
        suffix = file_path.suffix.lower()

        # Dynamic ground truth extraction from tags
        extracted_gt = []

        def process_text_tags(text_val: str) -> str:
            if not text_val:
                return text_val
            # 1. XML style: <PERSON>Rashi Patil</PERSON>
            pattern_xml = re.compile(r'<([A-Z_]+)>(.*?)</\1>')
            for match in pattern_xml.finditer(text_val):
                extracted_gt.append((match.group(1).upper(), match.group(2).strip()))
            cleaned = pattern_xml.sub(r'\2', text_val)

            # 2. Bracket style: [PERSON: Rohan Dey]
            pattern_bracket = re.compile(r'\[([A-Z_]+):\s*(.*?)\]')
            for match in pattern_bracket.finditer(cleaned):
                extracted_gt.append((match.group(1).upper(), match.group(2).strip()))
            cleaned = pattern_bracket.sub(r'\2', cleaned)
            return cleaned

        # 1. HIGH-PERFORMANCE DIRECT DOCX PARSING PATH
        if suffix == ".docx":
            logger.info("Using Direct DocxParser path for high-performance layout-preserving parsing: %s", file_path)
            try:
                from docx import Document as DocxDocument
                doc = DocxDocument(file_path)
                
                blocks = []
                block_idx = 0

                def add_text_block(text_content: str, block_type: BlockType) -> None:
                    nonlocal block_idx
                    cleaned_text = process_text_tags(text_content)
                    if not cleaned_text.strip():
                        return
                    tokens = self._approximate_tokens(
                        text=cleaned_text,
                        block_bbox=None,
                        container_type="docx_paragraph",
                        index_path=(block_idx,)
                    )
                    blocks.append(UnifiedBlock(
                        type=block_type,
                        bbox=None,
                        text=cleaned_text,
                        tokens=tokens
                    ))
                    block_idx += 1

                # Extract standard paragraphs
                for para in doc.paragraphs:
                    add_text_block(para.text, BlockType.PARAGRAPH)

                # Extract table cell paragraphs
                for table in doc.tables:
                    for row in table.rows:
                        for cell in row.cells:
                            for para in cell.paragraphs:
                                add_text_block(para.text, BlockType.PARAGRAPH)

                # Extract section headers and footers
                for section in doc.sections:
                    if section.header and not section.header.is_linked_to_previous:
                        for para in section.header.paragraphs:
                            add_text_block(para.text, BlockType.HEADER)
                        for table in section.header.tables:
                            for row in table.rows:
                                for cell in row.cells:
                                    for para in cell.paragraphs:
                                        add_text_block(para.text, BlockType.HEADER)
                    
                    if section.footer and not section.footer.is_linked_to_previous:
                        for para in section.footer.paragraphs:
                            add_text_block(para.text, BlockType.FOOTER)
                        for table in section.footer.tables:
                            for row in table.rows:
                                for cell in row.cells:
                                    for para in cell.paragraphs:
                                        add_text_block(para.text, BlockType.FOOTER)

                # Store dynamic ground-truth annotations in pipeline state if provided
                if state is not None and extracted_gt:
                    state.ground_truth = extracted_gt
                    logger.info("Extracted %d inline ground-truth PII annotations from document", len(extracted_gt))

                # Bundle into page
                page = UnifiedPage(
                    page_index=0,
                    dimensions=None,
                    blocks=tuple(blocks)
                )
                return UnifiedDocument(
                    metadata=DocumentMetadata(title=file_path.stem, page_count=1),
                    pages=(page,)
                )

            except Exception as e:
                logger.error("Direct Docx direct parser failed: %s. Falling back to Docling.", e)

        # 2. FALLBACK PATH (DOCLING CONVERTER FOR OTHER FILES)
        logger.info("DoclingParser converting file bytes via Docling for path: %s", file_path)
        try:
            conversion_result = self._converter.convert(file_path)
            if conversion_result.status != ConversionStatus.SUCCESS:
                raise ParserError(f"Docling conversion failed with status: {conversion_result.status}")
        except Exception as e:
            if isinstance(e, ParserError):
                raise
            raise ParserError(f"Docling failed to convert file: {e}") from e

        # Extract docling internal document model
        docling_doc = conversion_result.document
        
        # Build UDM Metadata
        title = docling_doc.name if hasattr(docling_doc, "name") else file_path.stem
        metadata = DocumentMetadata(
            title=title,
            page_count=len(docling_doc.pages) if docling_doc.pages else 1
        )

        # Build pages map
        pages_dict = {}
        if docling_doc.pages:
            for p_num, page_obj in docling_doc.pages.items():
                p_idx = p_num - 1  # 0-based index
                p_width = float(page_obj.size.width) if hasattr(page_obj, "size") else 595.0
                p_height = float(page_obj.size.height) if hasattr(page_obj, "size") else 842.0
                pages_dict[p_idx] = {
                    "index": p_idx,
                    "bbox": Bbox(0.0, 0.0, p_width, p_height),
                    "blocks": []
                }
        else:
            pages_dict[0] = {
                "index": 0,
                "bbox": Bbox(0.0, 0.0, 595.0, 842.0),
                "blocks": []
            }

        # Traverse document elements in reading order
        block_idx = 0
        for item, level in docling_doc.iterate_items():
            block_type = BlockType.PARAGRAPH
            text = ""
            raw_bytes = None
            bbox_obj = None
            p_idx = 0
            
            if hasattr(item, "prov") and item.prov:
                first_prov = item.prov[0]
                p_idx = first_prov.page_no - 1  # 0-based index
                if hasattr(first_prov, "bbox") and first_prov.bbox:
                    bbox_obj = Bbox(
                        x0=float(first_prov.bbox.l),
                        y0=float(first_prov.bbox.b),
                        x1=float(first_prov.bbox.r),
                        y1=float(first_prov.bbox.t)
                    )

            item_class = item.__class__.__name__
            
            if item_class == "TableItem":
                block_type = BlockType.TABLE
                text_lines = []
                if hasattr(item, "data") and item.data:
                    cells = getattr(item.data, "table_cells", [])
                    row_cells = {}
                    for cell in cells:
                        r_idx = getattr(cell, "row_index", 0)
                        if r_idx not in row_cells:
                            row_cells[r_idx] = []
                        row_cells[r_idx].append(cell)
                    
                    for r_idx in sorted(row_cells.keys()):
                        sorted_row = sorted(row_cells[r_idx], key=lambda c: getattr(c, "col_index", 0))
                        row_texts = [getattr(cell, "text", "") for cell in sorted_row]
                        text_lines.append(" | ".join(row_texts))
                text = "\n".join(text_lines)

            elif item_class == "PictureItem":
                block_type = BlockType.IMAGE
                text = "[IMAGE]"
                if hasattr(item, "image") and item.image:
                    img_io = io.BytesIO()
                    pil_img = getattr(item.image, "pil_image", None) or item.image
                    if hasattr(pil_img, "save"):
                        pil_img.save(img_io, format="PNG")
                        raw_bytes = img_io.getvalue()
            else:
                block_type = BlockType.PARAGRAPH
                text = getattr(item, "text", "")
                label = getattr(item, "label", "").lower()
                if "header" in label:
                    block_type = BlockType.HEADER
                elif "footer" in label:
                    block_type = BlockType.FOOTER

            # Dynamic ground-truth extraction from tags
            cleaned_text = process_text_tags(text)

            tokens = self._approximate_tokens(
                text=cleaned_text,
                block_bbox=bbox_obj,
                container_type="parser_block",
                index_path=(block_idx,)
            )

            unified_block = UnifiedBlock(
                type=block_type,
                bbox=bbox_obj,
                text=cleaned_text,
                tokens=tokens,
                raw_bytes=raw_bytes
            )

            target_page = p_idx if p_idx in pages_dict else 0
            pages_dict[target_page]["blocks"].append(unified_block)
            block_idx += 1

        # Store dynamic ground-truth annotations in pipeline state if provided
        if state is not None and extracted_gt:
            state.ground_truth = extracted_gt
            logger.info("Extracted %d inline ground-truth PII annotations from document", len(extracted_gt))

        pages_list = []
        for p_idx in sorted(pages_dict.keys()):
            p_data = pages_dict[p_idx]
            pages_list.append(UnifiedPage(
                page_index=p_idx,
                dimensions=p_data["bbox"],
                blocks=tuple(p_data["blocks"])
            ))

        logger.info("DoclingParser completed parsing successfully (pages: %d)", len(pages_list))
        return UnifiedDocument(
            metadata=metadata,
            pages=tuple(pages_list)
        )

