"""
Diagnostic and performance metrics collection utilities.
Utilizes context managers and standard library resource constraints to log step timings
and memory footprints.
"""

import time
import resource
from contextlib import contextmanager
from typing import Iterator
from src.core.state import PipelineState
from src.utils.logging import get_logger


def get_peak_memory_mb() -> float:
    """Calculates peak memory usage of the current process in Megabytes."""
    # On macOS, maxrss is returned in bytes. On Linux, it is kilobytes.
    usage_bytes = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    # Check OS: on macOS, usage is in bytes, so divide by 1024 * 1024
    # On BSD/macOS ru_maxrss is bytes. Let's convert assuming bytes on macOS.
    import sys
    if sys.platform == "darwin":
        return usage_bytes / (1024.0 * 1024.0)
    return usage_bytes / 1024.0


@contextmanager
def track_step_performance(state: PipelineState, step_name: str) -> Iterator[None]:
    """Context manager to measure and log execution runtime and memory changes for a step.

    Args:
        state: The mutable PipelineState container
        step_name: The string identifier of the pipeline step
    """
    logger = get_logger()
    logger.info("Executing step: %s", step_name)
    
    start_time = time.perf_counter()
    start_mem = get_peak_memory_mb()
    
    try:
        yield
    finally:
        end_time = time.perf_counter()
        end_mem = get_peak_memory_mb()
        
        elapsed = end_time - start_time
        mem_diff = max(0.0, end_mem - start_mem)
        
        # Save metrics inside the pipeline state
        state.metrics.execution_times[step_name] = elapsed
        state.metrics.memory_usage_mb[step_name] = end_mem
        
        logger.info(
            "Step %s finished in %.4f seconds (peak memory: %.2f MB)",
            step_name, elapsed, end_mem
        )
