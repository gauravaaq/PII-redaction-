"""
GLiNER zero-shot Named Entity Recognition (NER) engine wrapper.
Uses offline transformer checkpoints to classify custom structured entities.
"""

from typing import Any
from src.core.models import UnifiedDocument, PIIEntity, Bbox
from src.detector.base import IPIIDetector
from src.config.settings import AppSettings
from src.utils.logging import get_logger

# Import GLiNER safely
try:
    from gliner import GLiNER
    HAS_GLINER = True
except ImportError:
    HAS_GLINER = False


class GlinerPIIDetector(IPIIDetector):
    """GLiNER adapter managing zero-shot entity identification."""

    def __init__(self, model_name: str = "urchade/gliner_mediumv2.1") -> None:
        """Initializes the GLiNER model context.

        Args:
            model_name: HuggingFace hub checkpoint path or local dir path.
        """
        import os
        self._model = None
        self._enabled = os.environ.get("GLINER_ENABLED", "true").lower() == "true"
        if HAS_GLINER and self._enabled:
            try:
                # Load pre-trained medium model
                self._model = GLiNER.from_pretrained(model_name)
            except Exception as e:
                get_logger().warning("Failed to download or load GLiNER model %s: %s. "
                                    "Is the model checkpoint cached locally?", model_name, e)

    def detect(self, doc: UnifiedDocument, config: AppSettings, **kwargs: Any) -> list[PIIEntity]:
        """Identifies candidate entities using zero-shot labels.

        Args:
            doc: Normalized UnifiedDocument.
            config: Read-only AppSettings configurations.
            kwargs: Optional execution arguments.

        Returns:
            List of detected PIIEntity objects.
        """
        logger = get_logger()
        if not self._enabled or not self._model:
            logger.debug("GLiNER model disabled or not loaded. Skipping GLiNER detection.")
            return []

        logger.debug("Running GlinerPIIDetector scanning loops")

        entities = []
        base_confidence = config.weights.gliner
        blocks_to_scan = kwargs.get("blocks_to_scan")

        # Zero-shot targets matching document contexts
        labels = ["person", "organization", "company", "location", "address", "date of birth", "id number"]
        
        # Mapping labels to standard internal platform codes
        label_mapping = {
            "person": "PERSON",
            "organization": "COMPANY",
            "company": "COMPANY",
            "location": "ADDRESS",
            "address": "ADDRESS",
            "date of birth": "DATE",
            "id number": "PAN"
        }

        import re

        for p_idx, page in enumerate(doc.pages):
            for b_idx, block in enumerate(page.blocks):
                text = block.text
                if not text or len(text.strip()) < 3:
                    continue

                # Segment-level bypass check
                if blocks_to_scan is not None:
                    # Retrieve the list of uncovered slices for this block
                    slices = blocks_to_scan.get((p_idx, b_idx))
                    if not slices:
                        continue
                    chunks = slices
                else:
                    # Segment block text into small, token-safe chunks (< 300 chars)
                    # to prevent GLiNER sequence truncation warnings and improve context accuracy
                    chunks = []
                    # Find all line segments
                    for line_match in re.finditer(r'[^\n\r]+', text):
                        line_text = line_match.group(0)
                        line_start = line_match.start()
                        
                        if len(line_text) < 300:
                            chunks.append((line_text, line_start))
                        else:
                            # Split very long lines by sentence punctuation
                            last_idx = 0
                            for sent_match in re.finditer(r'[^.!?]+[.!?]*', line_text):
                                sent_text = sent_match.group(0)
                                sent_start = sent_match.start()
                                
                                if len(sent_text) > 300:
                                    words = sent_text.split()
                                    curr_chunk = []
                                    curr_len = 0
                                    chunk_start = last_idx
                                    for word in words:
                                        if curr_len + len(word) + 1 > 250:
                                            chunk_str = " ".join(curr_chunk)
                                            chunks.append((chunk_str, line_start + chunk_start))
                                            chunk_start += len(chunk_str) + 1
                                            curr_chunk = [word]
                                            curr_len = len(word)
                                        else:
                                            curr_chunk.append(word)
                                            curr_len += len(word) + 1
                                    if curr_chunk:
                                        chunks.append((" ".join(curr_chunk), line_start + chunk_start))
                                else:
                                    chunks.append((sent_text, line_start + sent_start))
                                last_idx = sent_match.end()

                # Process each segment independently
                for chunk_text, chunk_start in chunks:
                    chunk_text_stripped = chunk_text.strip()
                    if len(chunk_text_stripped) < 3:
                        continue

                    # If blocks_to_scan is not provided, run the default heuristics filter
                    if blocks_to_scan is None:
                        words = chunk_text_stripped.split()
                        capitalized_indices = [i for i, w in enumerate(words) if w and w[0].isupper()]
                        has_proper_nouns = any(idx > 0 for idx in capitalized_indices)
                        has_digits = any(c.isdigit() for c in chunk_text_stripped)
                        has_email = "@" in chunk_text_stripped

                        if not (has_proper_nouns or has_digits or has_email):
                            continue
                    try:
                        # Run GLiNER model predictions on chunk
                        predictions = self._model.predict_entities(
                            chunk_text, 
                            labels, 
                            flat_ner=True, 
                            threshold=0.40
                        )

                        for pred in predictions:
                            start_offset = chunk_start + int(pred["start"])
                            end_offset = chunk_start + int(pred["end"])
                            match_text = pred["text"]
                            raw_label = pred["label"]
                            score = float(pred.get("score", 0.70))

                            mapped_type = label_mapping.get(raw_label, raw_label.upper())
                            fused_conf = score * base_confidence

                            # Interpolate spatial coordinates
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
                                source_engine="gliner",
                                bbox=match_bbox,
                                page_index=p_idx,
                                block_index=b_idx
                            ))

                    except Exception as e:
                        logger.warning("Error running GLiNER model on block %d chunk %d: %s", b_idx, chunk_start, e)

        logger.debug("GlinerPIIDetector scanner found %d PII candidates", len(entities))
        return sorted(entities, key=lambda x: (x.page_index or 0, x.block_index or 0, x.start_offset))
