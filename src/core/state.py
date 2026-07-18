"""
Pipeline execution state models.
Contains classes to accumulate and verify execution steps, runtime metrics,
and error state trackers.
"""

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from src.core.models import UnifiedDocument, PIIEntity, ResolvedPIIEntity, MappingTable, Transformation


@dataclass
class PipelineMetrics:
    """Consolidated performance, runtime, and model call diagnostics statistics."""
    execution_times: dict[str, float] = field(default_factory=dict)
    memory_usage_mb: dict[str, float] = field(default_factory=dict)
    entities_detected: int = 0
    entities_redacted: int = 0
    ocr_time_seconds: float = 0.0
    llm_calls_count: int = 0
    llm_token_usage: int = 0
    images_processed_count: int = 0


@dataclass
class PipelineState:
    """The central state container passed across step boundaries of the processing pipeline."""
    input_path: Path
    output_dir: Path
    
    # State data populated during execution phases
    raw_source: Any = None                         # UnifiedDocumentSource placeholder
    document: UnifiedDocument | None = None       # UDM representation tree
    normalized_document: UnifiedDocument | None = None  # Normalizer output
    detected_entities: list[PIIEntity] = field(default_factory=list)
    resolved_entities: list[ResolvedPIIEntity] = field(default_factory=list)
    mapping_table: MappingTable | None = None
    redacted_document: UnifiedDocument | None = None
    transformations: list[Transformation] = field(default_factory=list)
    
    # Execution metrics and failure logs
    metrics: PipelineMetrics = field(default_factory=PipelineMetrics)
    errors: list[str] = field(default_factory=list)
