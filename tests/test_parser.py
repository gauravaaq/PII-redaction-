"""
Unit tests validating Phase 3 document parser.
Asserts correct mapping to Universal Document Model (UDM) and ParserStep pipeline runs.
"""

import pytest
from pathlib import Path
from src.core.state import PipelineState
from src.core.models import (
    UnifiedDocument, UnifiedPage, UnifiedBlock, UnifiedToken, 
    BlockType, UnifiedDocumentSource, DocumentMetadata, Bbox
)
from src.parser.parser import IDocumentParser, DoclingParser, HAS_DOCLING
from src.pipeline.steps import ParserStep
from src.config.settings import AppSettings
from src.utils.exceptions import ParserError


class MockDocumentParser(IDocumentParser):
    """Mock parser to isolate parsing integration tests from docling models library."""

    def parse(self, source: UnifiedDocumentSource) -> UnifiedDocument:
        metadata = DocumentMetadata(title="Mock Title", page_count=1)
        
        token = UnifiedToken(
            text="MockText",
            bbox=Bbox(0.0, 0.0, 10.0, 10.0),
            start_offset=0,
            end_offset=8,
            reference=None
        )
        
        block = UnifiedBlock(
            type=BlockType.PARAGRAPH,
            bbox=Bbox(0.0, 0.0, 100.0, 20.0),
            text="MockText",
            tokens=(token,)
        )
        
        page = UnifiedPage(
            page_index=0,
            dimensions=Bbox(0.0, 0.0, 500.0, 800.0),
            blocks=(block,)
        )
        
        return UnifiedDocument(metadata=metadata, pages=(page,))


def test_parser_step_missing_source(pipeline_state: PipelineState, test_config: AppSettings) -> None:
    """Verifies ParserStep raises ParserError if LoaderStep has not populated source state."""
    step = ParserStep(MockDocumentParser())
    with pytest.raises(ParserError) as exc_info:
        step.execute(pipeline_state, test_config)
    assert "raw_source is missing" in str(exc_info.value)


def test_parser_step_mock_success(pipeline_state: PipelineState, test_config: AppSettings) -> None:
    """Verifies ParserStep successfully updates PipelineState with UnifiedDocument."""
    pipeline_state.raw_source = UnifiedDocumentSource(
        file_path=Path("dummy.docx"),
        mime_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        raw_bytes=b"dummy content"
    )
    
    step = ParserStep(MockDocumentParser())
    step.execute(pipeline_state, test_config)
    
    assert pipeline_state.document is not None
    assert pipeline_state.document.metadata.title == "Mock Title"
    assert len(pipeline_state.document.pages) == 1
    assert pipeline_state.document.pages[0].blocks[0].text == "MockText"
    assert "parser" in pipeline_state.metrics.execution_times


def test_docling_parser_init_guard() -> None:
    """Asserts that DoclingParser raises ParserError if Docling is not installed."""
    if not HAS_DOCLING:
        with pytest.raises(ParserError) as exc_info:
            DoclingParser()
        assert "not installed" in str(exc_info.value)


@pytest.mark.skipif(not HAS_DOCLING, reason="Docling is not installed in the environment")
def test_docling_parser_real_execution(tmp_path: Path) -> None:
    """Tests DoclingParser execution on a dummy empty docx if Docling is available."""
    # Write a dummy html file as source
    test_file = tmp_path / "test.html"
    test_file.write_bytes(b"<html><body><p>This is dummy document data.</p></body></html>")
    
    source = UnifiedDocumentSource(
        file_path=test_file,
        mime_type="text/html",
        raw_bytes=test_file.read_bytes()
    )
    
    parser = DoclingParser()
    doc = parser.parse(source)
    
    assert isinstance(doc, UnifiedDocument)
    assert doc.metadata.page_count >= 1
