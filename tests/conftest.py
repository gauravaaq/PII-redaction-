"""
Comparative configuration for the Pytest suite.
Defines central reusable fixtures for temporary folders, settings, and pipeline states.
"""

import pytest
from pathlib import Path
from src.config.settings import AppSettings
from src.core.state import PipelineState, PipelineMetrics


@pytest.fixture
def temp_output_dir(tmp_path: Path) -> Path:
    """Fixture providing a temporary output directory path."""
    return tmp_path / "output"


@pytest.fixture
def mock_input_file(tmp_path: Path) -> Path:
    """Fixture creating a mock input file path."""
    file_path = tmp_path / "test_doc.html"
    file_path.write_bytes(b"<html><body><p>Mock document text content</p></body></html>")
    return file_path


@pytest.fixture
def test_config() -> AppSettings:
    """Fixture creating standard AppSettings configurations."""
    return AppSettings(
        log_level="DEBUG",
        allowed_extensions=[".docx", ".pdf", ".html"]
    )


@pytest.fixture
def pipeline_state(mock_input_file: Path, temp_output_dir: Path) -> PipelineState:
    """Fixture initializing a baseline PipelineState."""
    return PipelineState(
        input_path=mock_input_file,
        output_dir=temp_output_dir
    )
