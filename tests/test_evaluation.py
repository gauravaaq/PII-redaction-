"""
Unit tests for the evaluation metrics module.
"""

from src.core.models import PIIEntity, Bbox
from src.evaluation.metrics import Evaluator


def test_evaluator_scores() -> None:
    """Verifies that precision, recall, and F1 averages are computed accurately."""
    evaluator = Evaluator()
    
    # Define Ground Truth spans
    gt1 = PIIEntity("PERSON", "Kushal Hegde", 0, 12, 1.0, "gt", page_index=0, block_index=0)
    gt2 = PIIEntity("EMAIL", "test@nuvama.com", 20, 35, 1.0, "gt", page_index=0, block_index=0)
    
    # Define Platform predictions
    # pred1: True Positive (overlaps gt1)
    pred1 = PIIEntity("PERSON", "Kushal", 0, 6, 0.90, "regex", page_index=0, block_index=0)
    # pred2: False Positive (no matching gt)
    pred2 = PIIEntity("PERSON", "Pune", 50, 54, 0.85, "regex", page_index=0, block_index=0)
    
    # Ground Truth gt2 is not predicted (False Negative)
    
    report = evaluator.evaluate([pred1, pred2], [gt1, gt2])
    
    # Verify overall calculations
    # TP = 1 (PERSON), FP = 1 (PERSON), FN = 1 (EMAIL)
    assert report.overall_micro.true_positives == 1
    assert report.overall_micro.false_positives == 1
    assert report.overall_micro.false_negatives == 1
    
    # Micro Precision = 1 / (1 + 1) = 0.50
    assert report.overall_micro.precision == 0.50
    # Micro Recall = 1 / (1 + 1) = 0.50
    assert report.overall_micro.recall == 0.50
    # Micro F1 = 0.50
    assert report.overall_micro.f1 == 0.50


def test_report_generation() -> None:
    """Verifies that the evaluator exports formatted markdown tables."""
    evaluator = Evaluator()
    gt = PIIEntity("PERSON", "Kushal Hegde", 0, 12, 1.0, "gt", page_index=0, block_index=0)
    pred = PIIEntity("PERSON", "Kushal", 0, 6, 0.90, "regex", page_index=0, block_index=0)
    
    report = evaluator.evaluate([pred], [gt])
    md_output = evaluator.generate_markdown_report(report)
    
    assert "# PII Redaction Platform — Evaluation Metrics Report" in md_output
    assert "overall_micro" not in md_output  # Uses user-friendly label
    assert "PERSON" in md_output
