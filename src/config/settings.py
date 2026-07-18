"""
Application configuration schema definitions.
Loads and validates settings from environment variables and configuration objects
using Pydantic validation boundaries.
"""

import os
from pathlib import Path
from pydantic import BaseModel, Field
from dotenv import load_dotenv

load_dotenv()


class DetectorWeights(BaseModel):
    """Configurable weights assigned to different engine detection confidence calculations."""
    regex: float = Field(default=0.99, description="Confidence multiplier for Regex detection")
    gliner: float = Field(default=0.90, description="Confidence multiplier for GLiNER detection")
    presidio: float = Field(default=0.80, description="Confidence multiplier for Presidio detection")
    context: float = Field(default=0.20, description="Proximity contextual bonus score")


class LLMResolverSettings(BaseModel):
    """Configuration settings parameterizing the optional batched LLM classification step."""
    enabled: bool = Field(default=False, description="Whether to route low-confidence entities to LLM")
    provider: str = Field(default="openai", description="API provider type (e.g. openai, anthropic, gemini)")
    model: str = Field(default="gpt-4o-mini", description="Target model deployment identifier")
    api_key: str | None = Field(default=None, description="Authorization key token")
    threshold: float = Field(default=0.80, description="Confidence threshold under which LLM resolver fires")
    batch_size: int = Field(default=20, description="Grouping batch size of ambiguous entities")


class AppSettings(BaseModel):
    """The central application configuration container for the redaction platform."""
    log_level: str = Field(default="INFO", description="Global log filtering level")
    log_file_path: Path | None = Field(default=None, description="Output file log target location")
    allowed_extensions: list[str] = Field(
        default_factory=lambda: [".docx", ".pdf", ".png", ".jpg", ".jpeg", ".tiff", ".html"],
        description="List of supported file type suffixes"
    )
    detector_threshold: float = Field(
        default=0.70,
        description="Fitted confidence threshold above which entities are automatically marked for redaction"
    )
    resolution_threshold: float = Field(
        default=0.70,
        description="Confidence threshold above which Layer 1/2 candidates are marked as resolved"
    )
    agreement_bonus: float = Field(
        default=0.15,
        description="Confidence score bonus added when multiple engines agree on a span"
    )
    conflict_penalty: float = Field(
        default=0.15,
        description="Confidence score penalty subtracted when engines predict conflicting types on a span"
    )
    weights: DetectorWeights = Field(default_factory=DetectorWeights)
    llm: LLMResolverSettings = Field(default_factory=LLMResolverSettings)

    @classmethod
    def load_from_env(cls) -> "AppSettings":
        """Loads and parses environment configuration overrides."""
        llm_settings = LLMResolverSettings(
            enabled=os.environ.get("LLM_ENABLED", "false").lower() == "true",
            provider=os.environ.get("LLM_PROVIDER", "openai"),
            model=os.environ.get("LLM_MODEL", "gpt-4o-mini"),
            api_key=os.environ.get("OPENAI_API_KEY") or os.environ.get("LLM_API_KEY"),
            threshold=float(os.environ.get("LLM_THRESHOLD", "0.80")),
            batch_size=int(os.environ.get("LLM_BATCH_SIZE", "20"))
        )
        
        weights = DetectorWeights(
            regex=float(os.environ.get("WEIGHT_REGEX", "0.99")),
            gliner=float(os.environ.get("WEIGHT_GLINER", "0.90")),
            presidio=float(os.environ.get("WEIGHT_PRESIDIO", "0.80")),
            context=float(os.environ.get("WEIGHT_CONTEXT", "0.20"))
        )

        return cls(
            log_level=os.environ.get("LOG_LEVEL", "INFO"),
            log_file_path=Path(os.environ.get("LOG_FILE")) if os.environ.get("LOG_FILE") else None,
            detector_threshold=float(os.environ.get("DETECTOR_THRESHOLD", "0.70")),
            weights=weights,
            llm=llm_settings
        )
