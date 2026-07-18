import unittest
from pathlib import Path
import json
import tempfile
from docx import Document as DocxDocument

from src.redactor import (
    validate_verhoeff,
    detect_dob,
    get_seeded_fake,
    PII_Redactor_Pipeline,
    calculate_fuzzy_metrics
)

class TestPIIRedactionSystem(unittest.TestCase):

    def test_verhoeff_checksum(self):
        # Generate and validate dynamically generated Aadhaar
        valid_aadhaar = get_seeded_fake("IN_AADHAAR", "test_aadhaar")
        self.assertTrue(validate_verhoeff(valid_aadhaar))
        
        # Invalid Aadhaar numbers
        self.assertFalse(validate_verhoeff("361093314329"))
        self.assertFalse(validate_verhoeff("123456789012"))
        self.assertFalse(validate_verhoeff("abc"))

    def test_dob_detection(self):
        # DOB pattern with context label
        text_with_dob = "Details: Name: John, Date of Birth: 12-05-1994, Occupation: Doctor"
        spans = detect_dob(text_with_dob)
        self.assertEqual(len(spans), 1)
        start, end, score = spans[0]
        self.assertEqual(text_with_dob[start:end], "12-05-1994")

        # DOB pattern with DOB label
        text_with_dob_lbl = "Client DOB: January 25, 1980"
        spans_lbl = detect_dob(text_with_dob_lbl)
        self.assertEqual(len(spans_lbl), 1)
        start_lbl, end_lbl, _ = spans_lbl[0]
        self.assertEqual(text_with_dob_lbl[start_lbl:end_lbl], "January 25, 1980")

        # Bare date without label should NOT trigger DOB recognizer
        text_bare_date = "The agreement was signed on 12-05-1994."
        self.assertEqual(len(detect_dob(text_bare_date)), 0)

    def test_seeded_faker_determinism(self):
        # Same text must yield the same fake value
        fake1 = get_seeded_fake("PERSON", "Gaurav Yadav")
        fake2 = get_seeded_fake("PERSON", "Gaurav Yadav")
        self.assertEqual(fake1, fake2)

        # Different text yields different value
        fake3 = get_seeded_fake("PERSON", "Kushal Hegde")
        self.assertNotEqual(fake1, fake3)

    def test_calculate_fuzzy_metrics(self):
        # Precision, Recall, F1 calculations
        predictions = {
            "Gaurav Yadav": "PERSON",
            "Nuvama": "ORGANIZATION"
        }
        ground_truth = [
            {"entity_type": "PERSON", "original_text": "Gaurav Yadav"},
            {"entity_type": "ORGANIZATION", "original_text": "Nuvama Wealth Management"}
        ]
        
        metrics = calculate_fuzzy_metrics(predictions, ground_truth)
        self.assertAlmostEqual(metrics["precision"], 100.0)
        self.assertAlmostEqual(metrics["recall"], 100.0)
        self.assertAlmostEqual(metrics["f1_score"], 100.0)

    def test_pipeline_run_on_dummy_docx(self):
        # Create a tiny temporary docx file
        with tempfile.TemporaryDirectory() as tmpdir:
            input_path = Path(tmpdir) / "test_input.docx"
            output_path = Path(tmpdir) / "test_output.docx"
            log_path = Path(tmpdir) / "pipeline_log.jsonl"
            
            # Setup docx content
            doc = DocxDocument()
            doc.add_paragraph("This document belongs to Gaurav Yadav, resident of Mumbai.")
            doc.add_paragraph("For enquiries, email gauravyadavbennett01@gmail.com or call +91-8787236301.")
            doc.add_paragraph("Company info: Nuvama Wealth, DOB: 14-03-1991.")
            doc.save(input_path)
            
            pipeline = PII_Redactor_Pipeline(log_path=log_path)
            profile = pipeline.run(input_path, output_path, llm_enabled=False)
            
            # Verify outputs
            self.assertTrue(output_path.exists())
            self.assertTrue(log_path.exists())
            
            # Check verification details
            validation_details = profile["overall_metrics"]["validation_details"]
            if not validation_details["replacement_verification"]:
                print("\n=== PIPELINE LOG ON FAILURE ===")
                print(log_path.read_text(encoding="utf-8"))
                print("===============================\n")
            self.assertTrue(validation_details["replacement_verification"])
            self.assertTrue(validation_details["leak_verification"])
            self.assertTrue(validation_details["structural_verification"])

            # Check that log contains PII entries
            log_content = log_path.read_text(encoding="utf-8")
            self.assertIn("redactor_replace", log_content)
            self.assertIn("gauravyadavbennett01@gmail.com", pipeline.mapping_table)

if __name__ == "__main__":
    unittest.main()
