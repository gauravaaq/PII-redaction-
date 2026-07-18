"""
Microsoft Presidio Analyzer engine wrapper.
Interfaces with offline presidio-analyzer model libraries for PII classification.
"""

from src.core.models import UnifiedDocument, PIIEntity, Bbox
from src.detector.base import IPIIDetector
from src.config.settings import AppSettings
from src.utils.logging import get_logger

# Import Presidio safely
try:
    from presidio_analyzer import AnalyzerEngine
    HAS_PRESIDIO = True
except ImportError:
    HAS_PRESIDIO = False


class PresidioPIIDetector(IPIIDetector):
    """Presidio adapter managing token classification via SpaCy pipeline wrappers."""

    def __init__(self) -> None:
        """Initializes the Presidio AnalyzerEngine instance."""
        from src.core.registry import global_registry
        self._registry = global_registry
        self._engine = None
        if HAS_PRESIDIO:
            try:
                self._engine = AnalyzerEngine()
            except Exception as e:
                get_logger().warning("Failed to initialize Presidio AnalyzerEngine: %s. "
                                    "Is the SpaCy model en_core_web_sm downloaded?", e)

    def detect(self, doc: UnifiedDocument, config: AppSettings) -> list[PIIEntity]:
        """Identifies structured and unstructured entities using Presidio.

        Args:
            doc: Normalized UnifiedDocument.
            config: Read-only AppSettings configurations.

        Returns:
            List of detected PIIEntity objects.
        """
        logger = get_logger()
        if not self._engine:
            logger.debug("Presidio engine not initialized or installed. Skipping Presidio detection.")
            return []

        logger.debug("Running Registry-driven PresidioPIIDetector scanning loops")
        entities = []
        base_confidence = config.weights.presidio

        # Map Presidio internal labels to platform UDM entity tags dynamically from registry
        label_mapping = {}
        for spec in self._registry.get_all_specs():
            if spec.presidio_entity:
                label_mapping[spec.presidio_entity] = spec.name

        for p_idx, page in enumerate(doc.pages):
            for b_idx, block in enumerate(page.blocks):
                text = block.text
                if not text:
                    continue

                try:
                    results = self._engine.analyze(
                        text=text,
                        language="en",
                        entities=list(label_mapping.keys())
                    )

                    for result in results:
                        presidio_conf = float(result.score)
                        fused_conf = presidio_conf * base_confidence

                        mapped_type = label_mapping.get(result.entity_type, result.entity_type)
                        start_offset = result.start
                        end_offset = result.end
                        match_text = text[start_offset:end_offset]

                        match_bbox = None
                        if block.bbox:
                            width = block.bbox.x1 - block.bbox.x0
                            x0 = block.bbox.x0 + (start_offset / len(text)) * width
                            x1 = block.bbox.x0 + (end_offset / len(text)) * width
                            match_bbox = Bbox(x0, block.bbox.y0, x1, block.bbox.y1)

                        entities.append(PIIEntity(
                            entity_type=mapped_type,
                            text=match_text,
                            start_offset=start_offset,
                            end_offset=end_offset,
                            confidence=fused_conf,
                            source_engine="presidio",
                            bbox=match_bbox,
                            page_index=p_idx,
                            block_index=b_idx
                        ))

                except Exception as e:
                    logger.warning("Error running Presidio analyzer on block %d: %s", b_idx, e)

        logger.debug("PresidioPIIDetector scanner found %d PII candidates", len(entities))
        return sorted(entities, key=lambda x: (x.page_index or 0, x.block_index or 0, x.start_offset))

