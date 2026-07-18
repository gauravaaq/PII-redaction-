"""
Unit tests validating Phase 2 document loader.
Asserts correct filesystem boundary checks, extension filters, MIME mapping,
and LoaderStep pipeline operations.
"""

import pytest
from pathlib import Path
from src.core.state import PipelineState
from src.core.models import UnifiedDocumentSource
from src.loader.loader import LocalFileLoader
from src.pipeline.steps import LoaderStep
from src.config.settings import AppSettings
from src.utils.exceptions import LoaderError


def test_loader_file_not_found() -> None:
    """Verifies that loader raises LoaderError if the file does not exist."""
    loader = LocalFileLoader(allowed_extensions=[".docx"])
    non_existent = Path("non_existent_file_path_123.docx")
    
    with pytest.raises(LoaderError) as exc_info:
        loader.load(non_existent)
    assert "does not exist" in str(exc_info.value)


def test_loader_path_is_directory(tmp_path: Path) -> None:
    """Verifies that loader raises LoaderError if path is a directory."""
    loader = LocalFileLoader(allowed_extensions=[".docx"])
    
    with pytest.raises(LoaderError) as exc_info:
        loader.load(tmp_path)
    assert "is a directory" in str(exc_info.value)


def test_loader_invalid_extension(tmp_path: Path) -> None:
    """Verifies that loader raises LoaderError on blocked file extensions."""
    loader = LocalFileLoader(allowed_extensions=[".docx"])
    invalid_file = tmp_path / "test.pdf"
    invalid_file.touch()
    
    with pytest.raises(LoaderError) as exc_info:
        loader.load(invalid_file)
    assert "is not permitted" in str(exc_info.value)


def test_loader_successful_load(mock_input_file: Path) -> None:
    """Verifies successful loading of valid files into UnifiedDocumentSource."""
    loader = LocalFileLoader(allowed_extensions=[".docx", ".pdf", ".html"])
    source = loader.load(mock_input_file)
    
    assert isinstance(source, UnifiedDocumentSource)
    assert source.file_path == mock_input_file.resolve()
    assert source.raw_bytes == b"<html><body><p>Mock document text content</p></body></html>"
    assert "html" in source.mime_type


def test_loader_mime_type_guessing(tmp_path: Path) -> None:
    """Verifies mime-type resolution maps accurately to target extensions."""
    loader = LocalFileLoader(allowed_extensions=[".png", ".pdf", ".jpeg", ".tiff"])
    
    # Test PNG
    png_file = tmp_path / "test.png"
    png_file.write_bytes(b"png data")
    assert loader.load(png_file).mime_type == "image/png"
    
    # Test PDF
    pdf_file = tmp_path / "test.pdf"
    pdf_file.write_bytes(b"pdf data")
    assert loader.load(pdf_file).mime_type == "application/pdf"


def test_loader_step_execution(pipeline_state: PipelineState, test_config: AppSettings) -> None:
    """Verifies that LoaderStep updates state with correct UnifiedDocumentSource."""
    assert pipeline_state.raw_source is None
    
    step = LoaderStep()
    step.execute(pipeline_state, test_config)
    
    assert pipeline_state.raw_source is not None
    assert isinstance(pipeline_state.raw_source, UnifiedDocumentSource)
    assert pipeline_state.raw_source.raw_bytes == b"<html><body><p>Mock document text content</p></body></html>"
    assert "loader" in pipeline_state.metrics.execution_times
    assert len(pipeline_state.errors) == 0
