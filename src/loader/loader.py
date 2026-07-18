"""
Document loader implementation.
Handles safe ingestion, extension validation, and MIME-type classification of local files.
"""

import mimetypes
from abc import ABC, abstractmethod
from pathlib import Path
from src.core.models import UnifiedDocumentSource
from src.utils.exceptions import LoaderError
from src.utils.logging import get_logger


class ILoader(ABC):
    """Abstract interface defining the document loader contract."""

    @abstractmethod
    def load(self, file_path: Path) -> UnifiedDocumentSource:
        """Loads a document source from a given filesystem path.

        Args:
            file_path: The absolute or relative Path to the target document.

        Returns:
            UnifiedDocumentSource representing the loaded raw document.

        Raises:
            LoaderError: If file loading, access, or suffix verification fails.
        """
        pass


class LocalFileLoader(ILoader):
    """Concrete loader implementing filesystem document ingestion with validation checks."""

    def __init__(self, allowed_extensions: list[str]) -> None:
        """Initializes the loader with validation parameters.

        Args:
            allowed_extensions: List of lowercase file extensions (e.g. ['.pdf', '.docx']).
        """
        self._allowed_extensions = [ext.lower() for ext in allowed_extensions]

    def load(self, file_path: Path) -> UnifiedDocumentSource:
        """Ingests a file from local storage, performs suffix checks, and infers MIME type.

        Args:
            file_path: Path to the target file.

        Returns:
            UnifiedDocumentSource containing the file metadata and raw byte contents.

        Raises:
            LoaderError: If file not found, permission denied, or suffix is blocked.
        """
        logger = get_logger()
        logger.info("LocalFileLoader checking file path: %s", file_path)

        # 1. Existence and Directory Checks
        if not file_path.exists():
            raise LoaderError(f"Target file does not exist: {file_path}")
        if file_path.is_dir():
            raise LoaderError(f"Target path is a directory, not a file: {file_path}")

        # 2. Extension Suffix Checks
        suffix = file_path.suffix.lower()
        if suffix not in self._allowed_extensions:
            raise LoaderError(
                f"File extension '{suffix}' is not permitted. Allowed: {self._allowed_extensions}"
            )

        # 3. Read Binary Stream
        try:
            raw_bytes = file_path.read_bytes()
        except PermissionError as e:
            raise LoaderError(f"Permission denied accessing file: {file_path}") from e
        except Exception as e:
            raise LoaderError(f"Failed to read file bytes: {file_path}") from e

        # 4. Infer MIME Type
        mime_type, _ = mimetypes.guess_type(file_path)
        if not mime_type:
            # Fallback mappings for standard targets
            if suffix == ".docx":
                mime_type = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
            elif suffix == ".pdf":
                mime_type = "application/pdf"
            elif suffix == ".png":
                mime_type = "image/png"
            elif suffix in (".jpg", ".jpeg"):
                mime_type = "image/jpeg"
            elif suffix in (".tiff", ".tif"):
                mime_type = "image/tiff"
            else:
                mime_type = "application/octet-stream"

        logger.debug("Ingested file %s successfully (MIME: %s, size: %d bytes)", 
                     file_path.name, mime_type, len(raw_bytes))

        return UnifiedDocumentSource(
            file_path=file_path.resolve(),
            mime_type=mime_type,
            raw_bytes=raw_bytes
        )
