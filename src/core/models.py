"""
Universal Document Model (UDM) and domain entities.
Contains the frozen, immutable dataclass structures that represent documents
and detected entities throughout the PII Redaction Platform.
"""

from dataclasses import dataclass, field
from pathlib import Path
from enum import Enum


@dataclass(frozen=True)
class UnifiedDocumentSource:
    """Raw container representing the loaded source document."""
    file_path: Path
    mime_type: str
    raw_bytes: bytes




class BlockType(str, Enum):
    """Supported structural block types in the Unified Document representation."""
    PARAGRAPH = "paragraph"
    TABLE = "table"
    IMAGE = "image"
    HEADER = "header"
    FOOTER = "footer"
    FOOTNOTE = "footnote"
    ENDNOTE = "endnote"
    TEXTBOX = "textbox"


@dataclass(frozen=True)
class Bbox:
    """Bounding box coordinates normalized relative to page dimensions."""
    x0: float
    y0: float
    x1: float
    y1: float


@dataclass(frozen=True)
class NativeReference:
    """Reference tracking mapping tokens back to format-specific structural elements."""
    container_type: str                  # e.g., "docx_paragraph", "docx_cell", "pdf_page"
    index_path: tuple[int, ...]          # Index path (e.g., paragraph index, table/row/col index)
    run_index: int | None = None         # Specific run index inside the container if applicable
    start_char: int | None = None        # Start character index within the native node
    end_char: int | None = None          # End character index within the native node


@dataclass(frozen=True)
class UnifiedToken:
    """Smallest text token containing positional, index, and native referencing details."""
    text: str
    bbox: Bbox | None
    start_offset: int
    end_offset: int
    reference: NativeReference | None


@dataclass(frozen=True)
class UnifiedBlock:
    """Structural layout block representing text sections, tables, or images."""
    type: BlockType
    bbox: Bbox | None
    text: str = ""
    tokens: tuple[UnifiedToken, ...] = field(default_factory=tuple)
    raw_bytes: bytes | None = None
    mime_type: str | None = None


@dataclass(frozen=True)
class UnifiedPage:
    """A physical page boundary containing dimensions, blocks, and page number details."""
    page_index: int
    dimensions: Bbox | None
    blocks: tuple[UnifiedBlock, ...] = field(default_factory=tuple)


@dataclass(frozen=True)
class DocumentMetadata:
    """Basic structural and descriptive metadata for parsed documents."""
    title: str | None = None
    author: str | None = None
    page_count: int = 0
    extra_properties: tuple[tuple[str, str], ...] = field(default_factory=tuple)


@dataclass(frozen=True)
class UnifiedDocument:
    """Immutable root element of the layout-agnostic Universal Document representation."""
    metadata: DocumentMetadata
    pages: tuple[UnifiedPage, ...] = field(default_factory=tuple)


@dataclass(frozen=True)
class PIIEntity:
    """Identified PII candidate span returned by an individual detector engine."""
    entity_type: str
    text: str
    start_offset: int
    end_offset: int
    confidence: float
    source_engine: str
    bbox: Bbox | None = None
    page_index: int | None = None
    block_index: int | None = None


@dataclass(frozen=True)
class ResolvedPIIEntity:
    """Unified resolved PII entity after deduplication and context/variant canonicalization."""
    canonical_id: str
    entity_type: str
    text: str
    normalized_text: str
    confidence: float
    spans: tuple[PIIEntity, ...] = field(default_factory=tuple)


@dataclass(frozen=True)
class MappingEntry:
    """A deterministic map matching an original PII string to its synthetic fake value."""
    canonical_id: str
    original_text: str
    fake_text: str
    entity_type: str


@dataclass(frozen=True)
class MappingTable:
    """Frozen lookup collection containing resolved replacements for document redaction."""
    entries: tuple[MappingEntry, ...] = field(default_factory=tuple)


@dataclass(frozen=True)
class Transformation:
    """Represents a targeted span transformation log entry."""
    block_original_text: str
    start_offset: int
    end_offset: int
    fake_text: str
    original_text: str
    entity_type: str
