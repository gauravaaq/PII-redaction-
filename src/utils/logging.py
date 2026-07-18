"""
Structured logging configuration system.
Sets up runtime console handlers and optional file logs for the platform.
"""

import logging
import sys
from pathlib import Path


def setup_logger(level_str: str = "INFO", log_file: Path | None = None) -> logging.Logger:
    """Configures and returns the central logger instance for the platform.

    Args:
        level_str: Log level string name (e.g. "DEBUG", "INFO")
        log_file: Optional file path target for writing logs

    Returns:
        logging.Logger configured with standard formatters and handlers.
    """
    logger = logging.getLogger("pii_redactor")
    
    # Map level string to integer level values
    level = getattr(logging, level_str.upper(), logging.INFO)
    logger.setLevel(level)

    # Clear existing handlers
    if logger.hasHandlers():
        logger.handlers.clear()

    # Formatter for uniform diagnostic logs
    formatter = logging.Formatter(
        fmt="%(asctime)s [%(levelname)s] %(name)s (%(filename)s:%(lineno)d) - %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S"
    )

    # Console output handler targeting stdout
    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setFormatter(formatter)
    logger.addHandler(console_handler)

    # Optional file output handler
    if log_file:
        log_file.parent.mkdir(parents=True, exist_ok=True)
        file_handler = logging.FileHandler(filename=str(log_file), encoding="utf-8")
        file_handler.setFormatter(formatter)
        logger.addHandler(file_handler)

    # Prevent logs from propagating to root handlers
    logger.propagate = False

    return logger


def get_logger() -> logging.Logger:
    """Retrieves the default configured logger instance."""
    return logging.getLogger("pii_redactor")
