"""
Unit tests validating Phase 1 project skeleton.
Asserts correctness of configurations, metrics tracing, custom exceptions,
logging behaviors, and CLI argument parsing.
"""

import os
import pytest
import logging
from pathlib import Path
from src.config.settings import AppSettings
from src.core.state import PipelineState
from src.core.models import Bbox, BlockType, UnifiedBlock
from src.utils.exceptions import PIIRedactionError, LoaderError, ParserError
from src.utils.logging import setup_logger, get_logger
from src.utils.metrics_collector import track_step_performance, get_peak_memory_mb
from src.main import parse_args, main


def test_app_settings_default(test_config: AppSettings) -> None:
    """Verifies that default settings load correctly."""
    assert test_config.log_level == "DEBUG"
    assert ".docx" in test_config.allowed_extensions
    assert test_config.llm.enabled is False
    assert test_config.weights.regex == 0.99


def test_app_settings_env_loading(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verifies environment variables override default settings."""
    monkeypatch.setenv("LLM_ENABLED", "true")
    monkeypatch.setenv("LLM_PROVIDER", "anthropic")
    monkeypatch.setenv("LOG_LEVEL", "WARNING")
    monkeypatch.setenv("WEIGHT_GLINER", "0.95")

    config = AppSettings.load_from_env()
    assert config.llm.enabled is True
    assert config.llm.provider == "anthropic"
    assert config.log_level == "WARNING"
    assert config.weights.gliner == 0.95


def test_pipeline_state_metrics(pipeline_state: PipelineState) -> None:
    """Verifies PipelineState correctly initializes fields and updates metrics."""
    assert pipeline_state.input_path.name == "test_doc.html"
    assert pipeline_state.errors == []
    
    # Simulate step metrics accumulation
    pipeline_state.metrics.entities_detected = 10
    pipeline_state.metrics.entities_redacted = 8
    
    assert pipeline_state.metrics.entities_detected == 10
    assert pipeline_state.metrics.entities_redacted == 8


def test_custom_exception_hierarchy() -> None:
    """Asserts that platform exceptions correctly root to base PIIRedactionError."""
    with pytest.raises(PIIRedactionError):
        raise LoaderError("Failed to load document")

    with pytest.raises(PIIRedactionError):
        raise ParserError("Failed to parse document structure")


def test_logging_setup(tmp_path: Path) -> None:
    """Verifies that structured logger registers standard handlers and console filters."""
    log_file = tmp_path / "app.log"
    logger = setup_logger("DEBUG", log_file)
    
    assert logger.name == "pii_redactor"
    assert logger.level == logging.DEBUG
    
    # Assert log file gets created
    logger.debug("Test logging trace output")
    assert log_file.exists()
    content = log_file.read_text(encoding="utf-8")
    assert "Test logging trace output" in content
    
    # Verify get_logger retrieves identical configured instance
    assert get_logger() == logger


def test_metrics_collector(pipeline_state: PipelineState) -> None:
    """Verifies that track_step_performance gathers timing and peak memory metrics."""
    assert "test_step" not in pipeline_state.metrics.execution_times
    
    with track_step_performance(pipeline_state, "test_step"):
        # Simulate slight processing delay
        import time
        time.sleep(0.05)

    assert "test_step" in pipeline_state.metrics.execution_times
    assert pipeline_state.metrics.execution_times["test_step"] >= 0.05
    assert "test_step" in pipeline_state.metrics.memory_usage_mb
    assert pipeline_state.metrics.memory_usage_mb["test_step"] > 0.0


def test_cli_parser() -> None:
    """Verifies that CLI parser processes flags and parameters."""
    args = parse_args(["-i", "input_file.docx", "-o", "out_dir", "--log-level", "WARNING", "--llm-enabled"])
    assert args.input == Path("input_file.docx")
    assert args.output == Path("out_dir")
    assert args.log_level == "WARNING"
    assert args.llm_enabled is True


def test_main_cli_execution(mock_input_file: Path, temp_output_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Verifies that the main executor handles runs correctly and returns 0 exit code."""
    # Mock DoclingParser to bypass weight downloads
    from src.parser.parser import DoclingParser
    from src.core.models import UnifiedDocument, DocumentMetadata
    monkeypatch.setattr(DoclingParser, "parse", lambda self, src: UnifiedDocument(
        metadata=DocumentMetadata(title="Mock Title", page_count=1),
        pages=()
    ))

    # Mock Gliner, Presidio, and RapidOCR constructors to prevent weight downloads/initializations
    from src.detector.gliner import GlinerPIIDetector
    from src.detector.presidio import PresidioPIIDetector
    from src.ocr.ocr import RapidOCREngine
    monkeypatch.setattr(GlinerPIIDetector, "__init__", lambda self, *args, **kwargs: None)
    monkeypatch.setattr(PresidioPIIDetector, "__init__", lambda self, *args, **kwargs: None)
    monkeypatch.setattr(RapidOCREngine, "__init__", lambda self, *args, **kwargs: None)

    # Mock DetectionOrchestrator to bypass GLiNER/Presidio model loads
    from src.detector.orchestrator import DetectionOrchestrator
    monkeypatch.setattr(DetectionOrchestrator, "run", lambda self, doc, config: [])

    # Test valid runs
    exit_code = main([
        "-i", str(mock_input_file),
        "-o", str(temp_output_dir),
        "--log-level", "DEBUG"
    ])
    assert exit_code == 0

    # Test file-not-found error exit handling
    exit_code_err = main([
        "-i", "non_existent_file.docx",
        "-o", str(temp_output_dir)
    ])
    assert exit_code_err == 1
