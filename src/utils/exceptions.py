"""
Custom exception tree for the PII Redaction Platform.
Defines explicit, isolated runtime exception domains matching each execution stage.
"""


class PIIRedactionError(Exception):
    """Base exception for all errors occurring within the PII Redaction Platform."""
    pass


class ConfigurationError(PIIRedactionError):
    """Raised when environment variables or configurations are invalid."""
    pass


class LoaderError(PIIRedactionError):
    """Raised when document loading, type inference, or MIME validation fails."""
    pass


class ParserError(PIIRedactionError):
    """Raised when layout parsing or document structural extraction fails."""
    pass


class NormalizerError(PIIRedactionError):
    """Raised during text normalization, run merging, or run-character offset mapping."""
    pass


class OCRError(PIIRedactionError):
    """Raised when image extraction, character segmentation, or visual OCR alignment fails."""
    pass


class DetectorError(PIIRedactionError):
    """Raised when PII token model inference or pattern analysis fails."""
    pass


class ResolverError(PIIRedactionError):
    """Raised when overlapping entity reconciliation, clustering, or LLM resolution fails."""
    pass


class MapperError(PIIRedactionError):
    """Raised when deterministic fake replacement lookups or value generators fail."""
    pass


class RedactorError(PIIRedactionError):
    """Raised when modifying layout structures or editing character run collections fails."""
    pass


class ValidationError(PIIRedactionError):
    """Raised when post-redaction integrity checks or leak checks fail."""
    pass


class RendererError(PIIRedactionError):
    """Raised when generating or exporting output file formats."""
    pass


class EvaluationError(PIIRedactionError):
    """Raised when calculations for comparative diagnostic scoring reports fail."""
    pass
