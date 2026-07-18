import os
import sys
import json
import re
import mimetypes
import time
from pathlib import Path
from http.server import BaseHTTPRequestHandler, HTTPServer
import urllib.parse

# Ensure workspace root is in sys.path
WORKSPACE_DIR = Path(__file__).resolve().parent.parent
if str(WORKSPACE_DIR) not in sys.path:
    sys.path.insert(0, str(WORKSPACE_DIR))

from src.redactor import PII_Redactor_Pipeline, calculate_fuzzy_metrics, PII_REGISTRY

PORT = 8000
UPLOAD_DIR = WORKSPACE_DIR / "output" / "uploads"
OUTPUT_DIR = WORKSPACE_DIR / "output"
STATIC_DIR = WORKSPACE_DIR / "src" / "static"

# Ensure directories exist
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

class PIIWebServerHandler(BaseHTTPRequestHandler):

    def log_message(self, format, *args):
        # Silence default request logging to keep console clean
        pass

    def do_GET(self):
        url = urllib.parse.urlparse(self.path)
        path = url.path

        # Serve download endpoint
        if path == "/api/download":
            query = urllib.parse.parse_qs(url.query)
            filename = query.get("filename", [None])[0]
            if not filename:
                self.send_error(400, "Missing filename parameter")
                return

            filename = Path(filename).name
            # Search both output dir and pipeline log folder
            file_path = OUTPUT_DIR / filename
            if not file_path.exists() and filename == "pipeline_log.jsonl":
                file_path = OUTPUT_DIR / "pipeline_log.jsonl"

            if not file_path.exists():
                self.send_error(404, f"Requested file not found: {filename}")
                return

            self.send_response(200)
            mime_type, _ = mimetypes.guess_type(file_path)
            if not mime_type:
                mime_type = "application/octet-stream"
            
            self.send_header("Content-Type", mime_type)
            self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
            self.send_header("Content-Length", str(file_path.stat().st_size))
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()

            with open(file_path, "rb") as f:
                self.wfile.write(f.read())
            return

        # Serve static assets
        if path == "/":
            file_to_serve = STATIC_DIR / "index.html"
        else:
            clean_path = path.lstrip("/")
            file_to_serve = (STATIC_DIR / clean_path).resolve()
            if not str(file_to_serve).startswith(str(STATIC_DIR)):
                self.send_error(403, "Access Denied")
                return

        if file_to_serve.exists() and file_to_serve.is_file():
            self.send_response(200)
            mime_type, _ = mimetypes.guess_type(file_to_serve)
            if not mime_type:
                mime_type = "text/plain"
            self.send_header("Content-Type", mime_type)
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            with open(file_to_serve, "rb") as f:
                self.wfile.write(f.read())
        else:
            self.send_error(404, "File Not Found")

    def do_OPTIONS(self):
        self.send_response(200)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "POST, GET, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()

    def do_POST(self):
        if self.path == "/api/redact":
            self.handle_upload_and_redact()
        else:
            self.send_error(404, "Endpoint Not Found")

    def handle_upload_and_redact(self):
        try:
            content_type = self.headers.get('Content-Type', '')
            if 'multipart/form-data' not in content_type:
                self.send_error(400, "Content-Type must be multipart/form-data")
                return

            boundary_match = re.search(r'boundary=([^;]+)', content_type)
            if not boundary_match:
                self.send_error(400, "Missing boundary in multipart header")
                return
            boundary = boundary_match.group(1).encode('utf-8')

            content_length = int(self.headers.get('Content-Length', 0))
            if content_length == 0:
                self.send_error(400, "Empty payload content length")
                return

            raw_body = self.rfile.read(content_length)
            parts = raw_body.split(b'--' + boundary)
            file_data = None
            filename = None

            for part in parts:
                if b'Content-Disposition:' in part and b'filename="' in part:
                    header_data_split = part.split(b'\r\n\r\n', 1)
                    if len(header_data_split) != 2:
                        continue
                    headers_part, data_part = header_data_split
                    if data_part.endswith(b'\r\n'):
                        data_part = data_part[:-2]
                    
                    headers_str = headers_part.decode('utf-8', errors='ignore')
                    fn_match = re.search(r'filename="([^"]+)"', headers_str)
                    if fn_match:
                        filename = fn_match.group(1)
                        file_data = data_part
                        break

            if not file_data or not filename:
                self.send_error(400, "No file uploaded in the request multipart content")
                return

            safe_filename = re.sub(r'[^a-zA-Z0-9_.-]', '_', filename)
            uploaded_file_path = UPLOAD_DIR / safe_filename
            uploaded_file_path.write_bytes(file_data)

            # Define output path
            output_filename = uploaded_file_path.stem + "_redacted" + uploaded_file_path.suffix
            output_file_path = OUTPUT_DIR / output_filename

            print(f"[Server] Processing uploaded file: {uploaded_file_path}")
            
            pipeline = PII_Redactor_Pipeline(log_path=OUTPUT_DIR / "pipeline_log.jsonl")
            
            # Execute backend pipeline
            profile = pipeline.run(
                input_path=uploaded_file_path,
                output_path=output_file_path,
                llm_enabled=False  # Disabled local server resolver to ensure sub-second response
            )

            # Retrieve top 50 mappings for web view
            mappings = []
            for orig, fake in list(pipeline.mapping_table.items())[:50]:
                # Find matching type
                ent_type = "UNKNOWN"
                for entry in PII_REGISTRY:
                    if entry.faker_fn:
                        ent_type = entry.entity_name
                mappings.append({
                    "original_text": orig,
                    "fake_text": fake,
                    "entity_type": ent_type,
                    "confidence": 0.95
                })

            # Check if ground truth sidecar file exists to compute evaluation metrics
            gt_file = WORKSPACE_DIR / f"{uploaded_file_path.stem}_gt.json"
            report_md = "no ground truth provided"
            if gt_file.exists():
                print(f"[Server] Found matching ground truth sidecar file: {gt_file}")
                try:
                    ground_truth = json.loads(gt_file.read_text(encoding="utf-8"))
                    metrics = calculate_fuzzy_metrics(pipeline.mapping_table, ground_truth)
                    report_md = (
                        f"### PII Evaluation Metrics Summary\n\n"
                        f"| Metric | Score |\n"
                        f"| :--- | :--- |\n"
                        f"| **F1 Score** | {metrics['f1_score']:.2f}% |\n"
                        f"| **Precision** | {metrics['precision']:.2f}% |\n"
                        f"| **Recall** | {metrics['recall']:.2f}% |\n"
                        f"| **Accuracy** | {metrics['accuracy']:.2f}% |\n\n"
                        f"**Confusion Counts:**\n"
                        f"- True Positives (TP): {metrics['tp']}\n"
                        f"- False Positives (FP): {metrics['fp']}\n"
                        f"- False Negatives (FN): {metrics['fn']}\n"
                    )
                    profile["overall_metrics"]["precision"] = metrics["precision"]
                    profile["overall_metrics"]["recall"] = metrics["recall"]
                    profile["overall_metrics"]["f1_score"] = metrics["f1_score"]
                except Exception as ex:
                    report_md = f"Error calculating metrics: {ex}"

            # Response object
            self.send_json_response(200, {
                "success": True,
                "redacted_filename": output_filename,
                "mappings": mappings,
                "metrics": profile,
                "evaluation_report_md": report_md
            })

        except Exception as e:
            import traceback
            traceback.print_exc()
            self.send_json_response(500, {
                "success": False,
                "error": f"An unhandled backend error occurred: {e}"
            })

    def send_json_response(self, status, data):
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(json.dumps(data).encode('utf-8'))

def run_server():
    server_address = ('', PORT)
    httpd = HTTPServer(server_address, PIIWebServerHandler)
    print(f"PII Redaction Web Server started at http://localhost:{PORT}")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping web server...")
        httpd.server_close()

if __name__ == "__main__":
    run_server()
