"""
PII Detection Orchestrator implementation.
Runs active sub-detectors and pools all candidate PIIEntity objects.
"""

from src.core.models import UnifiedDocument, PIIEntity
from src.detector.base import IPIIDetector
from src.config.settings import AppSettings
from src.utils.logging import get_logger


class DetectionOrchestrator:
    """Orchestrator running all registered IPIIDetector instances."""

    def __init__(self, detectors: list[IPIIDetector]) -> None:
        """Initializes the orchestrator with active sub-detectors.

        Args:
            detectors: List of active IPIIDetector implementations.
        """
        self._detectors = detectors

    def run(self, doc: UnifiedDocument, config: AppSettings) -> list[PIIEntity]:
        """Executes detectors hierarchically (Fast L1/L2 first, then GLiNER selectively on unresolved blocks)."""
        logger = get_logger()
        logger.info("PII Detection Orchestrator executing Hierarchical Detection (L1-L3)")
        
        # 1. Classify fast detectors (Regex, Presidio) vs. heavy GLiNER
        fast_detectors = []
        gliner_detector = None
        other_detectors = []
        
        for d in self._detectors:
            class_name = d.__class__.__name__.lower()
            if "gliner" in class_name:
                gliner_detector = d
            elif "regex" in class_name or "presidio" in class_name:
                fast_detectors.append(d)
            else:
                other_detectors.append(d)
                
        all_candidates = []
        import concurrent.futures
        import re
        
        # 2. Run Layer 1 & Layer 2 fast detectors concurrently first (takes 1-3 seconds)
        if fast_detectors:
            logger.info("Running Layer 1 (Regex) & Layer 2 (Presidio/SpaCy) detectors concurrently")
            with concurrent.futures.ThreadPoolExecutor(max_workers=len(fast_detectors)) as executor:
                futures = {
                    executor.submit(d.detect, doc, config): d.__class__.__name__
                    for d in fast_detectors
                }
                for future in concurrent.futures.as_completed(futures):
                    engine_name = futures[future]
                    try:
                        candidates = future.result()
                        all_candidates.extend(candidates)
                        logger.debug("Fast engine %s resolved %d candidates", engine_name, len(candidates))
                    except Exception as e:
                        logger.error("Fast detector %s failed: %s", engine_name, e)

        # 3. Calculate blocks already confidently resolved by Layer 1 & 2
        # Group candidates by page_index and block_index
        resolved_by_block = {}
        for cand in all_candidates:
            if cand.confidence >= config.resolution_threshold:
                key = (cand.page_index, cand.block_index)
                if key not in resolved_by_block:
                    resolved_by_block[key] = []
                resolved_by_block[key].append(cand)
                
        # 4. Formulate blocks_to_scan filter for GLiNER (Layer 3)
        blocks_to_scan = {}
        total_blocks = 0
        skipped_blocks = 0
        
        for p_idx, page in enumerate(doc.pages):
            for b_idx, block in enumerate(page.blocks):
                total_blocks += 1
                text = block.text
                if not text or len(text.strip()) < 3:
                    blocks_to_scan[(p_idx, b_idx)] = False
                    skipped_blocks += 1
                    continue
                    
                # Get L1/L2 resolved spans for this block
                block_cands = resolved_by_block.get((p_idx, b_idx), [])
                
                # Check for proper nouns, digits, or emails
                words = text.split()
                capitalized_indices = [i for i, w in enumerate(words) if w and w[0].isupper()]
                has_proper_nouns = any(idx > 0 for idx in capitalized_indices)
                has_digits = any(c.isdigit() for c in text)
                has_email = "@" in text
                
                if not (has_proper_nouns or has_digits or has_email):
                    blocks_to_scan[(p_idx, b_idx)] = []
                    skipped_blocks += 1
                    continue
                    
                # Build index mask of covered indices in the block text
                covered = [False] * len(text)
                for cand in block_cands:
                    for i in range(max(0, cand.start_offset), min(len(text), cand.end_offset)):
                        covered[i] = True

                # Generate uncovered slice chunks
                slices = []
                curr_slice = []
                slice_start = None
                
                for i, char in enumerate(text):
                    if not covered[i]:
                        if slice_start is None:
                            slice_start = i
                        curr_slice.append(char)
                    else:
                        if curr_slice:
                            slice_text = "".join(curr_slice)
                            if len(slice_text.strip()) >= 3:
                                slices.append((slice_text, slice_start))
                            curr_slice = []
                            slice_start = None
                if curr_slice:
                    slice_text = "".join(curr_slice)
                    if len(slice_text.strip()) >= 3:
                        slices.append((slice_text, slice_start))
                        
                # Filter slices: keep only slices containing unresolved proper nouns, digits, or emails
                valid_slices = []
                for slice_text, start_idx in slices:
                    slice_text_stripped = slice_text.strip()
                    if len(slice_text_stripped) < 3:
                        continue
                        
                    # Find proper nouns (capitalized words that are not the first word of the block)
                    words = slice_text_stripped.split()
                    has_proper_nouns = False
                    for idx, w in enumerate(words):
                        if w and w[0].isupper():
                            if not (start_idx == 0 and idx == 0):
                                has_proper_nouns = True
                                break
                                
                    has_digits = any(c.isdigit() for c in slice_text_stripped)
                    has_email = "@" in slice_text_stripped
                    
                    if has_proper_nouns or has_digits or has_email:
                        valid_slices.append((slice_text, start_idx))
                        
                blocks_to_scan[(p_idx, b_idx)] = valid_slices
                if not valid_slices:
                    skipped_blocks += 1

        logger.info("Selective Block Filtering: skipping GLiNER on %d of %d layout blocks (%.1f%% bypassed)", 
                    skipped_blocks, total_blocks, (skipped_blocks / total_blocks) * 100 if total_blocks > 0 else 0)

        # 5. Run GLiNER (Layer 3) selectively on unresolved blocks
        # And run any remaining other detectors (like ContextProximity) concurrently
        remaining_detectors = []
        if gliner_detector:
            remaining_detectors.append(gliner_detector)
        if other_detectors:
            remaining_detectors.extend(other_detectors)
            
        if remaining_detectors:
            logger.info("Executing Layer 3 (GLiNER) & Context detectors concurrently on remaining layout blocks")
            with concurrent.futures.ThreadPoolExecutor(max_workers=len(remaining_detectors)) as executor:
                # Pass blocks_to_scan selectively to GLiNER
                futures = {}
                for d in remaining_detectors:
                    if d == gliner_detector:
                        f = executor.submit(d.detect, doc, config, blocks_to_scan=blocks_to_scan)
                    else:
                        f = executor.submit(d.detect, doc, config)
                    futures[f] = d.__class__.__name__
                    
                for future in concurrent.futures.as_completed(futures):
                    engine_name = futures[future]
                    try:
                        candidates = future.result()
                        all_candidates.extend(candidates)
                        logger.debug("Engine %s completed successfully (candidates: %d)", engine_name, len(candidates))
                    except Exception as e:
                        logger.error("Detector engine %s failed during run: %s", engine_name, e)

        logger.info("PII Detection Orchestrator complete. Total candidates detected: %d", len(all_candidates))
        return all_candidates
