"""
Span merging algorithms.
Resolves overlapping character span intervals detected across multiple PII engines.
"""

from src.core.models import PIIEntity


class SpanMerger:
    """Merges overlapping, nested, or adjacent character intervals for PII matches."""

    def merge_overlapping_spans(self, spans: list[PIIEntity]) -> list[PIIEntity]:
        """Resolves overlapping or nested intervals within the same document text block.

        Longest-match and highest-confidence values are preserved.

        Args:
            spans: List of raw candidate PIIEntity spans.

        Returns:
            Deduplicated list of merged PIIEntity spans.
        """
        if not spans:
            return []

        # Sort spans by page, block, starting offset, and descending length (longest first)
        sorted_spans = sorted(
            spans,
            key=lambda x: (
                x.page_index or 0,
                x.block_index or 0,
                x.start_offset,
                -(x.end_offset - x.start_offset)
            )
        )

        merged = []
        for current in sorted_spans:
            if not merged:
                merged.append(current)
                continue

            last = merged[-1]

            # Verify if spans belong to the same block on the same page
            if (last.page_index == current.page_index and 
                    last.block_index == current.block_index):
                
                # Check for overlap (current start is before last end)
                if current.start_offset < last.end_offset:
                    # Overlap or nested containment detected.
                    # If current is fully nested in last, discard current.
                    if current.end_offset <= last.end_offset:
                        # Fully contained. Keep the larger span (last), and boost its confidence
                        last_conf = max(last.confidence, current.confidence)
                        # Re-instantiate last with updated confidence
                        merged[-1] = PIIEntity(
                            entity_type=last.entity_type,
                            text=last.text,
                            start_offset=last.start_offset,
                            end_offset=last.end_offset,
                            confidence=last_conf,
                            source_engine=last.source_engine,
                            bbox=last.bbox,
                            page_index=last.page_index,
                            block_index=last.block_index
                        )
                        continue
                    else:
                        # Partial overlap (current extends past last).
                        # Merge the two spans. We extend the end offset of the last span.
                        # Compute combined confidence as the average or maximum.
                        combined_confidence = max(last.confidence, current.confidence)
                        
                        # We cannot easily merge texts without reading block text again, but
                        # we can create a combined span. To be mathematically clean,
                        # let's map the combined coordinates.
                        merged[-1] = PIIEntity(
                            entity_type=last.entity_type if last.confidence >= current.confidence else current.entity_type,
                            text=last.text + current.text[last.end_offset - current.start_offset:],
                            start_offset=last.start_offset,
                            end_offset=current.end_offset,
                            confidence=combined_confidence,
                            source_engine=f"{last.source_engine}+{current.source_engine}",
                            bbox=last.bbox,  # Fallback to last bounding box coordinates
                            page_index=last.page_index,
                            block_index=last.block_index
                        )
                else:
                    # No overlap. Safe to append.
                    merged.append(current)
            else:
                # Spans belong to different pages or blocks. Safe to append.
                merged.append(current)

        return merged
