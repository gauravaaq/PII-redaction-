"""
Contextual PII analyzer and score booster.
Scans surrounding tokens and table cell properties to identify keyword matches
and layout configurations.
"""

from src.core.models import UnifiedDocument, PIIEntity, BlockType, Bbox
from src.detector.base import IPIIDetector
from src.config.settings import AppSettings
from src.utils.logging import get_logger


class ContextPIIDetector(IPIIDetector):
    """Context scanner validating token contexts and column-proximity triggers."""

    def __init__(self) -> None:
        """Initializes proximity keyword definitions."""
        self._keywords = {
            "DIN": ["din", "director identification number"],
            "PAN": ["pan", "permanent account number"],
            "AADHAAR": ["aadhaar", "adhar", "uid"],
            "EMAIL": ["email", "e-mail", "mail"],
            "PHONE": ["phone", "tel", "telephone", "mobile", "fax"],
            "ADDRESS": ["address", "registered office", "residential office"],
            "PERSON": ["mr.", "mrs.", "ms.", "shri", "smt.", "director", "promoter"]
        }

    def _score_proximity(self, text: str, entity: PIIEntity, entity_type: str) -> float:
        """Applies a context boost if proximity keywords are found near the matched text."""
        kws = self._keywords.get(entity_type, [])
        if not kws:
            return 0.0

        # Scan text within a 60-character window before the match index
        start_scan = max(0, entity.start_offset - 60)
        window = text[start_scan:entity.start_offset].lower()

        for kw in kws:
            if kw in window:
                return 0.20  # Static context bonus score increment

        return 0.0

    def detect(self, doc: UnifiedDocument, config: AppSettings) -> list[PIIEntity]:
        """Runs the context scanner over the document.

        Args:
            doc: Normalized UnifiedDocument.
            config: AppSettings configurations.

        Returns:
            List of context candidate hits and boosts.
        """
        logger = get_logger()
        logger.debug("Running ContextPIIDetector contextual analyzer")
        boosted = []

        for p_idx, page in enumerate(doc.pages):
            for b_idx, block in enumerate(page.blocks):
                # Table-specific column context
                if block.type == BlockType.TABLE and block.text:
                    lines = block.text.split("\n")
                    if not lines:
                        continue
                    
                    # Assume first line contains column headers
                    headers = [h.strip().lower() for h in lines[0].split("|")]
                    
                    for r_idx, line in enumerate(lines[1:], start=1):
                        cells = [c.strip() for c in line.split("|")]
                        for col_idx, cell_text in enumerate(cells):
                            if not cell_text or col_idx >= len(headers):
                                continue

                            header = headers[col_idx]
                            matched_type = None
                            
                            # Identify target categories from column header mappings
                            if any(kw in header for kw in ["name", "director", "promoter"]):
                                matched_type = "PERSON"
                            elif any(kw in header for kw in ["din"]):
                                matched_type = "DIN"
                            elif any(kw in header for kw in ["pan"]):
                                matched_type = "PAN"
                            elif any(kw in header for kw in ["address", "registered"]):
                                matched_type = "ADDRESS"

                            if matched_type:
                                # Safe token offset estimations
                                cell_start = line.find(cell_text)
                                cell_end = cell_start + len(cell_text)
                                
                                entities_in_cell = []
                                # Treat the entire cell content as a context-identified entity
                                boosted.append(PIIEntity(
                                    entity_type=matched_type,
                                    text=cell_text,
                                    start_offset=cell_start,
                                    end_offset=cell_end,
                                    confidence=config.weights.context,
                                    source_engine="context_table",
                                    bbox=block.bbox,  # Inherit table block bounding box
                                    page_index=p_idx,
                                    block_index=b_idx
                                ))

        logger.debug("ContextPIIDetector identified %d structural candidates", len(boosted))
        return boosted
