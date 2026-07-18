document.addEventListener("DOMContentLoaded", () => {
    const dropZone = document.getElementById("drop-zone");
    const fileInput = document.getElementById("file-input");
    const processingOverlay = document.getElementById("processing-overlay");
    const progressStatus = document.getElementById("progress-status");
    const resultsDashboard = document.getElementById("results-dashboard");
    const redactedFileDetails = document.getElementById("redacted-file-details");
    const btnDownload = document.getElementById("btn-download");
    const piiTotalCount = document.getElementById("pii-total-count");
    const piiTableBody = document.getElementById("pii-table-body");
    const validationStatusBadge = document.getElementById("validation-status-badge");
    
    const precisionValue = document.getElementById("precision-value");
    const recallValue = document.getElementById("recall-value");
    const f1Value = document.getElementById("f1-value");
    
    const auditConsistencyStatus = document.getElementById("audit-consistency-status");
    const auditMemoryFootprint = document.getElementById("audit-memory-footprint");
    const latencyBarsContainer = document.getElementById("latency-bars-container");
    const markdownRenderedView = document.getElementById("markdown-rendered-view");
    const btnCopyReport = document.getElementById("btn-copy-report");

    let currentFile = null;
    let rawReportMd = "";

    // Event listeners for drop-zone click
    dropZone.addEventListener("click", () => fileInput.click());

    // File selection change
    fileInput.addEventListener("change", (e) => {
        if (e.target.files.length > 0) {
            handleFileSelect(e.target.files[0]);
        }
    });

    // Drag-and-drop listener boundaries
    ["dragenter", "dragover"].forEach(eventName => {
        dropZone.addEventListener(eventName, (e) => {
            e.preventDefault();
            e.stopPropagation();
            dropZone.classList.add("dragover");
        }, false);
    });

    ["dragleave", "drop"].forEach(eventName => {
        dropZone.addEventListener(eventName, (e) => {
            e.preventDefault();
            e.stopPropagation();
            dropZone.classList.remove("dragover");
        }, false);
    });

    dropZone.addEventListener("drop", (e) => {
        const dt = e.dataTransfer;
        const files = dt.files;
        if (files.length > 0) {
            handleFileSelect(files[0]);
        }
    });

    function handleFileSelect(file) {
        currentFile = file;
        // Verify supported formats
        const allowedExts = [".pdf", ".docx", ".png", ".jpg", ".jpeg"];
        const fileExt = file.name.substring(file.name.lastIndexOf(".")).toLowerCase();
        
        if (!allowedExts.includes(fileExt)) {
            alert(`File format ${fileExt} is not supported. Please upload one of: ${allowedExts.join(", ")}`);
            return;
        }

        uploadAndRedactFile(file);
    }

    // Pipeline Step Progress Simulation
    let progressInterval = null;
    function startProgressSimulation() {
        const steps = [
            { id: "step-load", text: "Ingesting document stream and verifying MIME type..." },
            { id: "step-parse", text: "Parsing logical reading layout structure via Docling..." },
            { id: "step-detect", text: "Scanning document text blocks with Regex, Presidio, and GLiNER..." },
            { id: "step-resolve", text: "Resolving overlapping coordinates and querying OpenAI LLM Resolver..." },
            { id: "step-redact", text: "Generating fake alternative PII replacements and masking UDM tokens..." },
            { id: "step-eval", text: "Calculating evaluation accuracy against baseline benchmarks..." }
        ];

        let index = 0;
        
        // Reset all steps UI
        document.querySelectorAll(".step-badge").forEach(el => {
            el.className = "step-badge";
        });

        // Set first step active
        document.getElementById(steps[0].id).classList.add("active");
        progressStatus.innerText = steps[0].text;

        progressInterval = setInterval(() => {
            if (index < steps.length - 1) {
                // Complete previous step
                document.getElementById(steps[index].id).classList.remove("active");
                document.getElementById(steps[index].id).classList.add("complete");
                
                // Advance
                index++;
                document.getElementById(steps[index].id).classList.add("active");
                progressStatus.innerText = steps[index].text;
            }
        }, 3200); // Step every 3.2 seconds
    }

    function stopProgressSimulation() {
        if (progressInterval) {
            clearInterval(progressInterval);
            progressInterval = null;
        }
        // Mark all steps complete
        document.querySelectorAll(".step-badge").forEach(el => {
            el.className = "step-badge complete";
        });
    }

    function uploadAndRedactFile(file) {
        // Toggle view visibility
        resultsDashboard.classList.add("hidden");
        processingOverlay.classList.remove("hidden");
        
        startProgressSimulation();

        const formData = new FormData();
        formData.append("file", file);

        fetch("/api/redact", {
            method: "POST",
            body: formData
        })
        .then(response => {
            if (!response.ok) {
                return response.json().then(err => {
                    throw new Error(err.error || "Failed to process the document.");
                });
            }
            return response.json();
        })
        .then(data => {
            stopProgressSimulation();
            setTimeout(() => {
                processingOverlay.classList.add("hidden");
                renderDashboard(data);
            }, 600);
        })
        .catch(err => {
            stopProgressSimulation();
            processingOverlay.classList.add("hidden");
            alert(`Error: ${err.message}`);
        });
    }

    function renderDashboard(data) {
        resultsDashboard.classList.remove("hidden");

        // 1. Setup download action button
        redactedFileDetails.innerText = `${data.redacted_filename} (${formatBytes(currentFile.size)})`;
        btnDownload.href = `/api/download?filename=${encodeURIComponent(data.redacted_filename)}`;
        btnDownload.download = data.redacted_filename;
        btnDownload.target = "_blank";

        // 2. Load Identified PII Mappings (Top 50)
        piiTotalCount.innerText = `${data.mappings.length} Entities`;
        piiTableBody.innerHTML = "";
        
        if (data.mappings.length === 0) {
            piiTableBody.innerHTML = `<tr><td colspan="4" style="text-align: center; color: var(--text-muted);">No sensitive PII entities identified.</td></tr>`;
        } else {
            data.mappings.forEach(m => {
                const badgeClass = m.entity_type.toLowerCase();
                const confidencePct = (m.confidence * 100).toFixed(0) + "%";
                
                const row = document.createElement("tr");
                row.innerHTML = `
                    <td><span class="pii-badge ${badgeClass}">${m.entity_type}</span></td>
                    <td class="original-cell">${escapeHtml(m.original_text)}</td>
                    <td class="fake-cell">${escapeHtml(m.fake_text)}</td>
                    <td class="confidence-cell">${confidencePct}</td>
                `;
                piiTableBody.appendChild(row);
            });
        }

        // 3. Load accuracy and evaluation dials
        const metrics = data.metrics.overall_metrics || {};
        
        // Show N/A or actual metrics
        // If precision or recall are 0 and it's not the prospectus, it means N/A
        if (metrics.precision !== undefined && metrics.precision !== null) {
            precisionValue.innerText = `${metrics.precision.toFixed(1)}%`;
            recallValue.innerText = `${metrics.recall.toFixed(1)}%`;
            f1Value.innerText = `${metrics.f1_score.toFixed(1)}%`;
        } else {
            precisionValue.innerText = "N/A";
            recallValue.innerText = "N/A";
            f1Value.innerText = "N/A";
        }

        // Validation status
        const isPassed = (metrics.validation_status || "").toUpperCase() === "PASS";
        validationStatusBadge.className = isPassed ? "validation-badge pass" : "validation-badge fail";
        validationStatusBadge.innerText = `Safety: ${metrics.validation_status || "UNKNOWN"}`;

        // Consistency audit & memory footprint
        auditConsistencyStatus.innerText = metrics.consistency_errors === 0 ? "PASS" : `${metrics.consistency_errors} ERR`;
        auditConsistencyStatus.className = metrics.consistency_errors === 0 ? "audit-val success" : "audit-val danger";
        
        const memoryUsage = data.metrics.peak_memory_mb || {};
        const maxMem = Object.values(memoryUsage).reduce((max, val) => val > max ? val : max, 0);
        auditMemoryFootprint.innerText = maxMem > 0 ? `${maxMem.toFixed(1)} MB` : "N/A";

        // 4. Latency breakdown profile bars
        latencyBarsContainer.innerHTML = "";
        const executionTimes = data.metrics.execution_times_seconds || {};
        const timeEntries = Object.entries(executionTimes);
        
        if (timeEntries.length === 0) {
            latencyBarsContainer.innerHTML = `<p style="color: var(--text-muted); font-size: 0.8rem;">No latency metrics recorded.</p>`;
        } else {
            const maxDuration = Math.max(...Object.values(executionTimes), 0.1);
            timeEntries.forEach(([step, val]) => {
                const widthPct = (val / maxDuration) * 100;
                const row = document.createElement("div");
                row.className = "latency-bar-row";
                row.innerHTML = `
                    <div class="latency-info">
                        <span class="latency-name">Step '${step}'</span>
                        <span class="latency-time">${val.toFixed(4)}s</span>
                    </div>
                    <div class="bar-track">
                        <div class="bar-fill" style="width: 0%"></div>
                    </div>
                `;
                latencyBarsContainer.appendChild(row);
                
                // Animate fill bar width
                setTimeout(() => {
                    row.querySelector(".bar-fill").style.width = `${widthPct}%`;
                }, 100);
            });
        }

        // 5. Render raw report Markdown in view
        rawReportMd = data.evaluation_report_md || "No evaluation report generated.";
        
        // Apply markdown to HTML conversion
        markdownRenderedView.innerHTML = renderMarkdownToHtml(rawReportMd);
    }

    // Basic markdown conversion utility
    function renderMarkdownToHtml(md) {
        if (!md) return "";
        let html = "";
        const lines = md.split("\n");
        let inTable = false;
        let tableHeaders = [];
        let tableRows = [];

        for (let line of lines) {
            const trimmed = line.trim();
            
            // Handle headers
            if (trimmed.startsWith("### ")) {
                if (inTable) { html += buildHtmlTable(tableHeaders, tableRows); inTable = false; tableHeaders = []; tableRows = []; }
                html += `<h4>${trimmed.substring(4)}</h4>`;
                continue;
            }
            if (trimmed.startsWith("## ")) {
                if (inTable) { html += buildHtmlTable(tableHeaders, tableRows); inTable = false; tableHeaders = []; tableRows = []; }
                html += `<h3>${trimmed.substring(3)}</h3>`;
                continue;
            }
            if (trimmed.startsWith("# ")) {
                if (inTable) { html += buildHtmlTable(tableHeaders, tableRows); inTable = false; tableHeaders = []; tableRows = []; }
                html += `<h2>${trimmed.substring(2)}</h2>`;
                continue;
            }

            // Handle tables
            if (trimmed.startsWith("|")) {
                if (trimmed.includes("---") || trimmed.includes("===")) {
                    continue;
                }
                const cells = line.split("|").map(c => c.trim()).filter((c, idx, arr) => idx > 0 && idx < arr.length - 1);
                if (!inTable) {
                    inTable = true;
                    tableHeaders = cells;
                } else {
                    tableRows.push(cells);
                }
                continue;
            }

            // Close table on non-table lines
            if (inTable && !trimmed.startsWith("|")) {
                html += buildHtmlTable(tableHeaders, tableRows);
                inTable = false;
                tableHeaders = [];
                tableRows = [];
            }

            // Handle bullets
            if (trimmed.startsWith("- ") || trimmed.startsWith("* ")) {
                html += `<li>${parseInlineMarkdown(trimmed.substring(2))}</li>`;
                continue;
            }

            // Standard line paragraphs
            if (trimmed) {
                html += `<p>${parseInlineMarkdown(trimmed)}</p>`;
            }
        }

        if (inTable) {
            html += buildHtmlTable(tableHeaders, tableRows);
        }

        return html;
    }

    function buildHtmlTable(headers, rows) {
        let tableHtml = "<table><thead><tr>";
        headers.forEach(h => {
            tableHtml += `<th>${escapeHtml(h)}</th>`;
        });
        tableHtml += "</tr></thead><tbody>";
        rows.forEach(r => {
            tableHtml += "<tr>";
            r.forEach(cell => {
                tableHtml += `<td>${escapeHtml(cell)}</td>`;
            });
            tableHtml += "</tr>";
        });
        tableHtml += "</tbody></table>";
        return tableHtml;
    }

    function parseInlineMarkdown(text) {
        // Simple inline elements parsing
        let result = escapeHtml(text);
        // Replace **bold**
        result = result.replace(/\*\*(.*?)\*\*/g, '<strong>$1</strong>');
        // Replace *italic*
        result = result.replace(/\*(.*?)\*/g, '<em>$1</em>');
        // Replace `code`
        result = result.replace(/`(.*?)`/g, '<code>$1</code>');
        return result;
    }

    // Helper functions
    function formatBytes(bytes, decimals = 2) {
        if (bytes === 0) return "0 Bytes";
        const k = 1024;
        const dm = decimals < 0 ? 0 : decimals;
        const sizes = ["Bytes", "KB", "MB", "GB"];
        const i = Math.floor(Math.log(bytes) / Math.log(k));
        return parseFloat((bytes / Math.pow(k, i)).toFixed(dm)) + " " + sizes[i];
    }

    function escapeHtml(text) {
        const map = {
            '&': '&amp;',
            '<': '&lt;',
            '>': '&gt;',
            '"': '&quot;',
            "'": '&#039;'
        };
        return text.replace(/[&<>"']/g, function(m) { return map[m]; });
    }

    // Copy to clipboard
    btnCopyReport.addEventListener("click", () => {
        navigator.clipboard.writeText(rawReportMd)
            .then(() => {
                const origText = btnCopyReport.innerText;
                btnCopyReport.innerText = "Copied!";
                setTimeout(() => btnCopyReport.innerText = origText, 2000);
            })
            .catch(err => {
                alert("Failed to copy report: " + err);
            });
    });
});
