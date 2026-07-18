"""
Pipeline execution orchestrator.
Manages the registration and sequential execution of processing steps.
"""

from src.core.state import PipelineState
from src.config.settings import AppSettings
from src.pipeline.steps import IPipelineStep
from src.utils.logging import get_logger


class Pipeline:
    """Orchestrator managing sequence runs of IPipelineStep instances."""

    def __init__(self, steps: list[IPipelineStep]) -> None:
        """Initializes the pipeline with a sequence of execution steps.

        Args:
            steps: List of IPipelineStep instances (constructor dependency injection).
        """
        self._steps = steps

    def run(self, state: PipelineState, config: AppSettings) -> None:
        """Executes all registered pipeline steps sequentially.

        Terminates early if any step appends errors to the state.

        Args:
            state: PipelineState container.
            config: Read-only AppSettings config parameters.
        """
        logger = get_logger()
        logger.info("Starting pipeline execution with %d registered steps", len(self._steps))

        for step in self._steps:
            step_name = step.__class__.__name__
            logger.info("Pipeline runner invoking step: %s", step_name)
            
            try:
                step.execute(state, config)
            except Exception as e:
                # Capture unhandled exceptions as state errors to allow validation reporting
                state.errors.append(f"Unhandled exception in step '{step_name}': {e}")
                logger.exception("Step %s failed with an unhandled exception", step_name)

            if state.errors:
                logger.error("Pipeline run aborted early due to step errors")
                break

        logger.info("Pipeline run finished (success=%s)", len(state.errors) == 0)
