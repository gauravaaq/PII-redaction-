"""
PII confidence fusion system.
Combines multiple engine confidence scores, applying agreement bonuses and context weights.
"""

from src.core.models import PIIEntity
from src.config.settings import AppSettings


class ConfidenceFusion:
    """Computes joint confidence scores across candidate PII detections."""

    def fuse(self, duplicate_spans: list[PIIEntity], has_context: bool, config: AppSettings | None = None) -> float:
        """Fuses multiple raw scores for the same span, applying agreement bonuses and conflict penalties.

        Args:
            duplicate_spans: List of matching PIIEntity candidate spans.
            has_context: True if proximity keyword hits were flagged for this span.
            config: Optional AppSettings containing bonus and penalty weights.

        Returns:
            A floats score bounded between 0.0 and 1.0.
        """
        if not duplicate_spans:
            return 0.0

        # Load weights from config if available, fallback to defaults
        ag_bonus_rate = config.agreement_bonus if config else 0.15
        conf_penalty_rate = config.conflict_penalty if config else 0.15

        # Base score is the maximum confidence among all matching engines
        base_score = max(span.confidence for span in duplicate_spans)

        # Count unique engines that identified the target span
        unique_engines = {span.source_engine for span in duplicate_spans}
        num_engines = len(unique_engines)

        # 1. Agreement Bonus: add bonus for each additional engine agreeing on the match
        agreement_bonus = ag_bonus_rate * (num_engines - 1) if num_engines > 1 else 0.0

        # 2. Context Bonus: +0.20 if surrounding keywords are matched
        context_bonus = 0.20 if has_context else 0.0

        # 3. Disagreement/Conflict Penalty: subtract penalty if engines label the same span differently
        unique_types = {span.entity_type for span in duplicate_spans if span.entity_type}
        conflict_penalty = 0.0
        if len(unique_types) > 1:
            conflict_penalty = conf_penalty_rate * (len(unique_types) - 1)

        # Calculate final consolidated score
        fused_score = base_score + agreement_bonus + context_bonus - conflict_penalty

        # Bounding limits between 0.0 and 1.0
        return min(1.0, max(0.0, fused_score))
