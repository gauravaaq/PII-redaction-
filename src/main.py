import sys
import argparse
import time
import json
from pathlib import Path
from src.redactor import PII_Redactor_Pipeline, calculate_fuzzy_metrics

def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Clean PII Redactor CLI")
    parser.add_argument("--input", "-i", required=True, type=Path, help="Path to input docx or pdf file")
    parser.add_argument("--output", "-o", required=True, type=Path, help="Directory to save output files")
    parser.add_argument("--llm-enabled", action="store_true", help="Enable optional LLM resolver")
    parser.add_argument("--ground-truth", "-gt", type=Path, help="Path to hand-labeled ground truth JSON file")
    return parser.parse_args()

def main() -> int:
    args = parse_args()
    
    if not args.input.exists():
        print(f"Error: Input file does not exist: {args.input}")
        return 1
        
    args.output.mkdir(parents=True, exist_ok=True)
    
    # Save path
    output_filename = args.input.stem + "_redacted" + args.input.suffix
    output_file_path = args.output / output_filename
    
    print("-----------------------------------------------------------")
    print(f"Starting Clean PII Redactor Pipeline")
    print(f"Input: {args.input}")
    print(f"Output Target: {output_file_path}")
    print("-----------------------------------------------------------")
    
    pipeline = PII_Redactor_Pipeline(log_path=args.output / "pipeline_log.jsonl")
    
    try:
        profile = pipeline.run(
            input_path=args.input,
            output_path=output_file_path,
            llm_enabled=args.llm_enabled
        )
        
        print("\nPipeline Stage Timing Breakdown:")
        for stage, duration in profile["execution_times_seconds"].items():
            print(f" - {stage}: {duration:.4f} seconds")
            
        print("\nVerification Validation Results:")
        for stage_name, passed in profile["overall_metrics"]["validation_details"].items():
            status = "PASS" if passed else "FAIL"
            print(f" - {stage_name}: {status}")
            
        print(f"\nTotal Entities Detected: {profile['overall_metrics']['detected']}")
        print(f"Total Entities Redacted: {profile['overall_metrics']['redacted']}")
        
        # Load ground truth if supplied and run evaluation metrics
        if args.ground_truth:
            if not args.ground_truth.exists():
                print(f"\nWarning: Ground truth file not found at: {args.ground_truth}")
            else:
                try:
                    ground_truth = json.loads(args.ground_truth.read_text(encoding="utf-8"))
                    metrics = calculate_fuzzy_metrics(pipeline.mapping_table, ground_truth)
                    
                    report_content = (
                        "# PII Redaction Platform — Evaluation Metrics Report\n\n"
                        "## Summary Scores\n"
                        "| Metric | Score |\n"
                        "| :--- | :--- |\n"
                        f"| **F1 Score** | {metrics['f1_score']:.2f}% |\n"
                        f"| **Precision** | {metrics['precision']:.2f}% |\n"
                        f"| **Recall** | {metrics['recall']:.2f}% |\n"
                        f"| **Accuracy** | {metrics['accuracy']:.2f}% |\n\n"
                        "## Confusion Counts\n"
                        f"- **True Positives (TP)**: {metrics['tp']}\n"
                        f"- **False Positives (FP)**: {metrics['fp']}\n"
                        f"- **False Negatives (FN)**: {metrics['fn']}\n"
                    )
                    
                    report_path = args.output / "evaluation_report.md"
                    report_path.write_text(report_content, encoding="utf-8")
                    
                    print("\n===========================================================")
                    print("EVALUATION METRICS SUMMARY (Hand-Labeled Ground Truth)")
                    print("===========================================================")
                    print(f"Precision: {metrics['precision']:.2f}%")
                    print(f"Recall: {metrics['recall']:.2f}%")
                    print(f"F1 Score: {metrics['f1_score']:.2f}%")
                    print(f"Accuracy: {metrics['accuracy']:.2f}%")
                    print(f"Report saved to: {report_path}")
                    print("===========================================================")
                except Exception as ex:
                    print(f"\nFailed to compute evaluation metrics: {ex}")
        else:
            print("\nEvaluation: No ground truth file provided. Skipping evaluation metrics calculations.")
            
        print("\nRedaction run completed successfully!")
        return 0
    except Exception as e:
        print(f"\nPipeline execution crashed: {e}")
        import traceback
        traceback.print_exc()
        return 1

if __name__ == "__main__":
    sys.exit(main())
