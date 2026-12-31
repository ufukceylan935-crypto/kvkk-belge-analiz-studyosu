const API_BASE = "";
const dropZone = document.getElementById("dropZone");
const fileInput = document.getElementById("fileInput");
const browseBtn = document.getElementById("browseBtn");
const maskToggle = document.getElementById("maskToggle");
const fileList = document.getElementById("fileList");
const resultsSection = document.getElementById("results");
const resultGrid = document.getElementById("resultGrid");
const documentsSection = document.getElementById("documentsSection");
const documentsBody = document.getElementById("documentsBody");
const refreshBtn = document.getElementById("refreshBtn");
const previewFrame = document.getElementById("previewFrame");
const previewPlaceholder = document.getElementById("previewPlaceholder");
const previewSub = document.getElementById("previewSub");
const dynamicTabs = document.getElementById("dynamic-tabs");
const drawerBackdrop = document.getElementById("drawerBackdrop");
const historyDrawer = document.getElementById("historyDrawer");
const closeDrawer = document.getElementById("closeDrawer");
const historyBtn = document.getElementById("historyBtn");
const refreshDrawerBtn = document.getElementById("refreshDrawerBtn");
const drawerSearchInput = document.getElementById("drawerSearchInput");
const batchProgress = document.getElementById("batchProgress");
const progressBar = document.getElementById("progressBar");
const progressText = document.getElementById("progressText");
const themeToggle = document.getElementById("themeToggle");
const sampleDocBtn = document.getElementById("sampleDocBtn");

// Tema yönetimi
function applyTheme(theme) {
    if (theme === "dark") {
        document.body.classList.add("dark-mode");
        if (themeToggle) themeToggle.textContent = "☀️";
    } else {
        document.body.classList.remove("dark-mode");
        if (themeToggle) themeToggle.textContent = "🌙";
    }
}

const savedTheme = localStorage.getItem("theme") || "light";
applyTheme(savedTheme);

if (themeToggle) {
    if (themeToggle) themeToggle.addEventListener("click", () => {
        const isDark = document.body.classList.contains("dark-mode");
        const newTheme = isDark ? "light" : "dark";
        localStorage.setItem("theme", newTheme);
        applyTheme(newTheme);
    });
}

let selectedFiles = [];
let currentDocId = null;
let currentMimeType = "";
let isProcessing = false;

function maskParam() {
    return maskToggle.checked ? "1" : "0";
}

if (maskToggle) maskToggle.addEventListener("change", () => {
    refreshMaskedDocuments();
});

async function refreshMaskedDocuments() {
    const cards = document.querySelectorAll(".result-card:not(.error)");
    for (const card of cards) {
        const idMatch = card.querySelector('[id^="ocr-"]');
        if (!idMatch) continue;
        const id = idMatch.id.replace("ocr-", "");
        try {
            const res = await fetch(`${API_BASE}/api/document/${id}?mask=${maskParam()}`);
            const data = await res.json();
            if (!res.ok) continue;
            const textarea = card.querySelector("#ocr-textarea-" + id);
            if (textarea) textarea.value = data.ocr_text || "";
            card.querySelector("#clean-" + id).textContent = data.cleaned_text || "";
            card.querySelector("#summary-" + id).innerHTML =
                `<div class="summary-wrap"><div class="summary-text">${escapeHtml(data.summary || "")}</div>` +
                (data.extracted_fields ? renderFields(data.extracted_fields) : "") + `</div>`;
        } catch (err) {
            console.error(err);
        }
    }
    loadDocuments();
}

if (browseBtn) browseBtn.addEventListener("click", (e) => {
    e.stopPropagation();
    fileInput.value = "";
    fileInput.click();
});

if (fileInput) fileInput.addEventListener("change", (e) => {
    handleFiles(Array.from(e.target.files));
});

if (dropZone) dropZone.addEventListener("dragover", (e) => {
    e.preventDefault();
    dropZone.classList.add("dragover");
});

if (dropZone) dropZone.addEventListener("dragleave", () => {
    dropZone.classList.remove("dragover");
});

if (dropZone) dropZone.addEventListener("drop", (e) => {
    e.preventDefault();
    dropZone.classList.remove("dragover");
    handleFiles(Array.from(e.dataTransfer.files));
});

if (sampleDocBtn) {
    if (sampleDocBtn) sampleDocBtn.addEventListener("click", async () => {
        sampleDocBtn.disabled = true;
        sampleDocBtn.textContent = "⏳ İşleniyor...";
        try {
            const res = await fetch(`${API_BASE}/api/sample-document`, { method: "POST" });
            const data = await res.json();
            if (!res.ok) throw new Error(data.error || "Örnek belge işlenemedi");
            renderResult(data);
            loadIntoSplitView(data);
            documentsSection.hidden = false;
            loadDocuments();
            // Rehberi gizle
            const guide = document.getElementById("emptyStateGuide");
            if (guide) guide.style.display = "none";
        } catch (err) {
            alert(err.message);
        } finally {
            sampleDocBtn.disabled = false;
            sampleDocBtn.textContent = "✨ Örnek Belge ile Dene";
        }
    });
}

function handleFiles(files) {
const valid = files.filter(f => {
    const ext = f.name.split(".").pop().toLowerCase();
    return ["png", "jpg", "jpeg", "pdf", "webp"].includes(ext);
});
    const invalid = files.filter(f => !valid.includes(f));
    if (invalid.length) {
        invalid.forEach(f => alert(`${f.name} desteklenmeyen bir türdür.`));
    }
    selectedFiles = [...selectedFiles, ...valid];
    renderFileList();
    processAll();
}

function renderFileList() {
    fileList.innerHTML = "";
    selectedFiles.forEach((f, idx) => {
        const div = document.createElement("div");
        div.className = "file-item";
        div.innerHTML = `
            <span>${escapeHtml(f.name)} (${formatSize(f.size)})</span>
            <button type="button" class="remove" onclick="removeFile(${idx})">&times;</button>
        `;
        fileList.appendChild(div);
    });
}

window.removeFile = (idx) => {
    selectedFiles.splice(idx, 1);
    renderFileList();
};

function setBatchProgress(completed, total, message) {
    if (batchProgress) batchProgress.hidden = false;
    const percent = total > 0 ? Math.round((completed / total) * 100) : 0;
    if (progressBar) progressBar.style.width = `${percent}%`;
    if (progressText) progressText.textContent = message;
}

async function processAll() {
    if (isProcessing) return;
    isProcessing = true;

    resultsSection.hidden = false;
    resultGrid.innerHTML = "";
    const guide = document.getElementById("emptyStateGuide");
    if (guide) guide.style.display = "none";

    const total = selectedFiles.length;
    let completed = 0;
    let successCount = 0;
    let lastSuccess = null;

    setBatchProgress(0, total, `0 / ${total} belge işlendi...`);

    for (const file of selectedFiles) {
        const data = await processFile(file);
        completed += 1;
        if (data && !data.error) {
            successCount += 1;
            lastSuccess = data;
        }
        setBatchProgress(completed, total, `${completed} / ${total} belge işlendi...`);
    }

    setBatchProgress(
        total,
        total,
        successCount === total
            ? `İşlem tamamlandı: ${successCount} belge başarıyla işlendi.`
            : `İşlem tamamlandı: ${successCount} başarılı, ${total - successCount} hata.`
    );

    documentsSection.hidden = false;
    loadDocuments();

    if (lastSuccess) {
        loadIntoSplitView(lastSuccess);
    }

    isProcessing = false;
}

async function processFile(file) {
    const formData = new FormData();
    formData.append("file", file);
    formData.append("mask", maskParam());

    try {
        const res = await fetch(`${API_BASE}/api/upload`, { method: "POST", body: formData });
        const data = await res.json();
        if (!res.ok) throw new Error(data.error || "Yükleme hatası");
        renderResult(data);
        return data;
    } catch (err) {
        renderResult({ file, error: err.message });
        return null;
    }
}

function loadIntoSplitView(data) {
    const guide = document.getElementById("emptyStateGuide");
    if (guide) guide.style.display = "none";
    currentDocId = data.id;
    previewPlaceholder.style.display = "none";
    previewFrame.style.display = "block";

    // Veritabanından taze hesaplanan summary ve fields verilerini al
    fetch(`${API_BASE}/api/document/${data.id}?mask=${maskParam()}`)
        .then(res => res.json())
        .then(freshData => {
            if (freshData.error) return;
            const mimeType = freshData.mime_type || data.mime_type || "";
            currentMimeType = mimeType;
            const redactedBtn = document.getElementById("redactedPdfBtn");
            if (redactedBtn) redactedBtn.style.display = ["application/pdf","image/png","image/jpeg","image/jpg","image/webp"].includes(mimeType) ? "inline-flex" : "none";
            const previewUrl = `${API_BASE}/api/document/${freshData.id}/preview`;

            if (mimeType === "application/pdf") {
                previewFrame.innerHTML = `<iframe src="${previewUrl}#toolbar=0&view=FitH" style="width:100%;height:100%;border:none;background:#fff" loading="lazy"></iframe><div style="margin-top:4px;text-align:center;"><a href="${previewUrl}" target="_blank" rel="noopener" style="font-size:0.8rem;color:#2563eb;">Yeni Sekmede Aç</a></div>`;
                previewSub.textContent = "PDF Belge";
            } else if (mimeType.startsWith("image/")) {
                previewFrame.innerHTML = `<img src="${previewUrl}" style="width:100%;height:100%;object-fit:contain;background:#fff" alt="Önizleme">`;
                previewSub.textContent = "Görsel Dosya";
            } else {
                previewFrame.innerHTML = `<div style="width:100%;height:100%;display:flex;align-items:center;justify-content:center;color:#94a3b8;font-size:0.875rem;">Önizleme desteklenmiyor.</div>`;
                previewSub.textContent = "Diğer Dosya";
            }

            const ocrEscaped = escapeHtml(freshData.ocr_text || "");
            const cleanEscaped = escapeHtml(freshData.cleaned_text || "");
            const summaryEscaped = escapeHtml(freshData.summary || "");
            const fieldsHtml = renderFieldsGrid(freshData.extracted_fields || {});

            dynamicTabs.innerHTML = `
                <div class="tab-pane active" id="summary-pane-${freshData.id}">
                    <div class="copy-strip">
                        <button class="btn-copy" onclick="copyTextDiv('summary-content-${freshData.id}', this)">Metni Kopyala</button>
                        <span class="copy-toast" id="copy-toast-summary-${freshData.id}"></span>
                    </div>
                    <div class="summary-body" id="summary-content-${freshData.id}">${summaryEscaped}</div>
                    ${fieldsHtml}
                </div>
                <div class="tab-pane" id="clean-pane-${freshData.id}">
                    <div class="copy-strip">
                        <button class="btn-copy" onclick="copyTextDiv('clean-content-${freshData.id}', this)">Metni Kopyala</button>
                        <span class="copy-toast" id="copy-toast-clean-${freshData.id}"></span>
                    </div>
                    <div class="clean-body" id="clean-content-${freshData.id}">${cleanEscaped}</div>
                </div>
                <div class="tab-pane" id="ocr-pane-${freshData.id}">
                    <div class="copy-strip">
                        <button class="btn-copy" onclick="copyText('ocr-textarea-${freshData.id}', this)">Metni Kopyala</button>
                        <span class="copy-toast" id="copy-toast-ocr-${freshData.id}"></span>
                    </div>
                    <textarea class="ocr-area" id="ocr-textarea-${freshData.id}" spellcheck="false">${ocrEscaped}</textarea>
                    <div class="ocr-footer">
                        <button class="btn btn-small save-ocr" onclick="saveText(${freshData.id})">Kaydet ve Özeti Güncelle</button>
                        <span class="save-msg" id="save-msg-${freshData.id}"></span>
                    </div>
                </div>
            `;

            document.querySelectorAll(".seg").forEach(btn => {
                btn.onclick = (e) => {
                    e.stopPropagation();
                    const name = btn.getAttribute("data-tab");
                    document.querySelectorAll(".seg").forEach(b => b.classList.remove("active"));
                    document.querySelectorAll(".tab-pane").forEach(p => p.classList.remove("active"));
                    btn.classList.add("active");
                    document.getElementById(`${name}-pane-${freshData.id}`)?.classList.add("active");
                };
            });
        })
        .catch(err => {
            console.error("Taze veri alınamadı:", err);
        });
}

function renderResult(data) {
    const card = document.createElement("div");
    card.className = "result-card" + (data.error ? " error" : "");

    if (data.error) {
        card.innerHTML = `
            <div class="result-meta"><strong>${escapeHtml(data.file ? data.file.name : "")}</strong></div>
            <div class="result-error">Hata: ${escapeHtml(data.error)}</div>
        `;
    } else {
        const ocrEscaped = escapeHtml(data.ocr_text || "");
        const cleanEscaped = escapeHtml(data.cleaned_text || "");
        const summaryEscaped = escapeHtml(data.summary || "");
        const fieldsHtml = renderFields(data.extracted_fields || {});
        const previewHtml = renderPreview(data.id, data.mime_type);

        card.innerHTML = `
            <div class="result-meta">
                <strong>${escapeHtml(data.filename)}</strong>
                <span class="meta">• ${data.file_size} byte • ${data.mime_type}</span>
            </div>
            <div class="result-actions">
                <button class="btn btn-small reprocess" onclick="reprocessDoc(${data.id})" title="OCR'yi yeniden çalıştır">Çevrim-içi İşle</button>
            </div>
            <div class="result-tabs">
                <button class="tab active" onclick="showTab(this, 'ocr', ${data.id})">OCR Metni</button>
                <button class="tab" onclick="showTab(this, 'clean', ${data.id})">Temizlenmiş</button>
                <button class="tab" onclick="showTab(this, 'summary', ${data.id})">Özet</button>
            </div>
            <div class="tab-content active" id="ocr-${data.id}">
                <textarea class="ocr-textarea" id="ocr-textarea-${data.id}" spellcheck="false">${ocrEscaped}</textarea>
                <div class="ocr-controls">
                    <button class="btn btn-small save-ocr" onclick="saveText(${data.id})">Kaydet ve Özeti Güncelle</button>
                    <span class="save-status" id="save-status-${data.id}"></span>
                </div>
            </div>
            <div class="tab-content" id="clean-${data.id}">
                <div class="copy-bar">
                    <button class="btn-copy" onclick="copyTextDiv('clean-${data.id}', this)">Metni Kopyala</button>
                    <span class="copy-status" id="copy-status-clean-${data.id}"></span>
                </div>
                <div class="clean-text">${cleanEscaped}</div>
            </div>
            <div class="tab-content" id="summary-${data.id}">
                <div class="copy-bar">
                    <button class="btn-copy" onclick="copyTextDiv('summary-${data.id}', this)">Metni Kopyala</button>
                    <span class="copy-status" id="copy-status-summary-${data.id}"></span>
                </div>
                <div class="summary-wrap">
                    <div class="summary-text">${summaryEscaped}</div>
                    ${fieldsHtml}
                </div>
            </div>
            <div class="result-exports">
                <button class="btn btn-small export" onclick="exportDoc(${data.id}, 'csv')">CSV</button>
                <button class="btn btn-small export" onclick="exportDoc(${data.id}, 'json')">JSON</button>
                <button class="btn btn-small export" onclick="exportDoc(${data.id}, 'md')">MD</button>
                <button class="btn btn-small export" onclick="exportDoc(${data.id}, 'pdf')">A4 PDF</button>
            </div>
        `;
    }
    resultGrid.appendChild(card);
}

function renderPreview(id, mimeType) {
    mimeType = mimeType || "";
    const previewUrl = `${API_BASE}/api/document/${id}/preview`;
    if (mimeType === "application/pdf") {
        return `<iframe src="${previewUrl}#toolbar=0&view=FitH" class="pdf-preview" style="width:100%;height:200px;border:none"></iframe><div style="text-align:center;margin-top:4px;"><a href="${previewUrl}" target="_blank" rel="noopener" style="font-size:0.75rem;color:#2563eb;">Yeni Sekmede Aç</a></div>`;
    }
    if (mimeType.startsWith("image/")) {
        return `<img src="${previewUrl}" class="img-preview" style="width:100%;height:200px;object-fit:contain" alt="Önizleme">`;
    }
    return `<div style="width:100%;height:200px;display:flex;align-items:center;justify-content:center;color:#94a3b8;border:1px dashed #cbd5e1;border-radius:6px;">Önizleme desteklenmiyor.</div>`;
}

function renderFieldsGrid(fields) {
    if (!fields || Object.keys(fields).length === 0) return "";
    const title = `<div class="fields-title">Çıkarılan Alanlar</div>`;
    const rows = Object.entries(fields).map(([k, v]) =>
        `<div class="field-card"><div class="field-label">${escapeHtml(k)}</div><div class="field-value">${escapeHtml(v)}</div></div>`
    ).join("");
    return title + `<div class="field-grid">${rows}</div>`;
}

function renderFields(fields) {
    if (!fields || Object.keys(fields).length === 0) return "";
    const rows = Object.entries(fields).map(([k, v]) =>
        `<div class="field-row"><span class="field-key">${escapeHtml(k)}:</span> <span class="field-val">${escapeHtml(v)}</span></div>`
    ).join("");
    return `<div class="fields"><strong>Çıkarılan Alanlar</strong>${rows}</div>`;
}

window.showTab = (btn, name, id) => {
    const container = btn.closest(".result-card");
    container.querySelectorAll(".tab").forEach(t => t.classList.remove("active"));
    container.querySelectorAll(".tab-content").forEach(c => c.classList.remove("active"));
    btn.classList.add("active");
    document.getElementById(`${name}-${id}`)?.classList.add("active");
};

window.copyText = async (textareaId, btn) => {
    const el = document.getElementById(textareaId);
    const status = document.getElementById("copy-status-" + textareaId);
    if (!el) return;
    try {
        await navigator.clipboard.writeText(el.value);
        showCopyStatus(btn, status);
    } catch (err) {
        console.error(err);
    }
};

window.copyTextDiv = async (divId, btn) => {
    const el = document.getElementById(divId);
    const status = document.getElementById("copy-toast-" + divId);
    if (!el) return;
    try {
        await navigator.clipboard.writeText(el.textContent);
        showCopyStatusDiv(btn, status);
    } catch (err) {
        console.error(err);
    }
};

function showCopyStatus(btn, status) {
    const orig = btn.textContent;
    btn.textContent = "Kopyalandı ✓";
    if (status) status.textContent = "";
    setTimeout(() => { btn.textContent = orig; }, 2000);
}

function showCopyStatusDiv(btn, status) {
    const orig = btn.textContent;
    btn.textContent = "Kopyalandı ✓";
    if (status) status.textContent = "✓";
    setTimeout(() => {
        btn.textContent = orig;
        if (status) status.textContent = "";
    }, 2000);
}

window.reprocessDoc = async (id) => {
    const btn = document.querySelector(`button[onclick="reprocessDoc(${id})"]`);
    const orig = btn ? btn.textContent : "";
    if (btn) btn.textContent = "İşleniyor...";
    try {
        const formData = new FormData();
        formData.append("mask", maskParam());
        const res = await fetch(`${API_BASE}/api/document/${id}/reprocess`, { method: "POST", body: formData });
        const data = await res.json();
        if (!res.ok) throw new Error(data.error || "Yeniden işleme başarısız");
        const card = document.getElementById(`ocr-${id}`).closest(".result-card");
        card.querySelector("#ocr-textarea-" + id).value = data.ocr_text || "";
        card.querySelector("#clean-" + id).textContent = data.cleaned_text || "";
        card.querySelector("#summary-" + id).innerHTML =
            `<div class="summary-wrap"><div class="summary-text">${escapeHtml(data.summary || "")}</div>` +
            (data.extracted_fields ? renderFields(data.extracted_fields) : "") + `</div>`;
        if (btn) btn.textContent = orig;
    } catch (err) {
        alert(err.message);
        if (btn) btn.textContent = orig;
    }
};

window.saveText = async (id) => {
    const textarea = document.getElementById(`ocr-textarea-${id}`);
    const status = document.getElementById(`save-status-${id}`);
    const saveMsg = document.getElementById(`save-msg-${id}`);
    const text = textarea.value;
    try {
        const res = await fetch(`${API_BASE}/api/document/${id}/text`, {
            method: "PUT",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ ocr_text: text }),
        });
        const data = await res.json();
        if (!res.ok) throw new Error(data.error || "Kaydedilemedi");
        if (status) {
            status.textContent = "Kaydedildi ve özet güncellendi.";
            status.style.color = "#15803d";
            setTimeout(() => { status.textContent = ""; }, 2500);
        }
        if (saveMsg) {
            saveMsg.textContent = "Kaydedildi.";
            saveMsg.style.color = "#15803d";
            setTimeout(() => { saveMsg.textContent = ""; }, 2500);
        }
        card = document.getElementById(`ocr-${id}`).closest(".result-card");
        if (card) {
            card.querySelector("#clean-" + id).textContent = data.cleaned_text || "";
            card.querySelector("#summary-" + id).innerHTML =
                `<div class="summary-wrap"><div class="summary-text">${escapeHtml(data.summary || "")}</div>` +
                (data.extracted_fields ? renderFields(data.extracted_fields) : "") + `</div>`;
        }
        // Split view'i de güncelle
        if (currentDocId === id) {
            loadIntoSplitView(data);
        }
    } catch (err) {
        if (status) {
            status.textContent = "Hata: " + err.message;
            status.style.color = "#dc2626";
        }
        if (saveMsg) {
            saveMsg.textContent = "Hata: " + err.message;
            saveMsg.style.color = "#dc2626";
        }
    }
};

window.exportDoc = async (id, format) => {
    try {
        if (format === "pdf") {
            const res = await fetch(`${API_BASE}/api/export/${id}?format=pdf&mask=${maskParam()}`);
            if (!res.ok) throw new Error("PDF dışa aktarma başarısız");
            const blob = await res.blob();
            downloadBlob(blob, `belge_${id}.pdf`);
            return;
        }
        const res = await fetch(`${API_BASE}/api/export/${id}?format=${format}&mask=${maskParam()}`);
        if (!res.ok) throw new Error(`${format.toUpperCase()} dışa aktarma başarısız`);
        const blob = await res.blob();
        downloadBlob(blob, `belge_${id}.${format}`);
    } catch (err) {
        alert(err.message);
    }
};

window.downloadRedactedPdf = async (docId = null) => {
    const targetId = docId || currentDocId;
    if (!targetId) return;
    const btn = document.getElementById("redactedPdfBtn");
    const extraInput = document.getElementById("extraTermsInput");
    const extra = extraInput ? extraInput.value.trim() : "";
    if (btn && !docId) {
        btn.disabled = true;
        btn.style.opacity = "0.7";
        btn.style.cursor = "wait";
        btn.textContent = "⏳ Sansürlü PDF Hazırlanıyor...";
    }
    try {
        const qs = extra ? `?extra_terms=${encodeURIComponent(extra)}` : "";
        const res = await fetch(`${API_BASE}/api/document/${targetId}/redacted-pdf${qs}`);
        if (!res.ok) throw new Error("Sansürlü PDF indirilemedi");
        const blob = await res.blob();
        const url = URL.createObjectURL(blob);
        const a = document.createElement("a");
        a.href = url;
        a.download = `sansurlu_${targetId}.pdf`;
        document.body.appendChild(a);
        a.click();
        document.body.removeChild(a);
        URL.revokeObjectURL(url);
        if (btn && !docId) {
            btn.textContent = "✅ İndirildi";
            setTimeout(() => {
                btn.disabled = false;
                btn.style.opacity = "";
                btn.style.cursor = "";
                btn.textContent = "⬛ Sansürlü PDF İndir";
            }, 2000);
        }
    } catch (err) {
        alert(err.message);
        if (btn && !docId) {
            btn.disabled = false;
            btn.style.opacity = "";
            btn.style.cursor = "";
            btn.textContent = "⬛ Sansürlü PDF İndir";
        }
    }
};

window.downloadSingleExcel = async (docId) => {
    try {
        const qs = `?doc_id=${encodeURIComponent(docId)}&mask=${maskParam()}`;
        const res = await fetch(`${API_BASE}/api/export/excel${qs}`);
        if (!res.ok) throw new Error("Tekil Excel indirilemedi");
        const blob = await res.blob();
        const url = URL.createObjectURL(blob);
        const a = document.createElement("a");
        a.href = url;
        a.download = `belge_${docId}.xlsx`;
        document.body.appendChild(a);
        a.click();
        document.body.removeChild(a);
        URL.revokeObjectURL(url);
    } catch (err) {
        alert(err.message);
    }
};

const extraTermsInput = document.getElementById("extraTermsInput");
const applyExtraTermsBtn = document.getElementById("applyExtraTermsBtn");
const extraTerms = new Set();

function applyExtraTermsToText(text) {
    if (!text) return text;
    let result = text;
    extraTerms.forEach(term => {
        if (term.length < 4) return;
        const re = new RegExp(escapeRegExp(term), "gi");
        result = result.replace(re, "[OZEL GIZLENDI]");
    });
    return result;
}

window.applyExtraTerms = () => {
    if (!extraTermsInput) return;
    extraTerms.clear();
    extraTermsInput.value.split(",").forEach(t => {
        const term = t.trim();
        if (term.length >= 4) extraTerms.add(term);
    });
    if (!currentDocId) return;
    fetch(`${API_BASE}/api/document/${currentDocId}?mask=${maskParam()}`)
        .then(res => res.json())
        .then(doc => {
            if (doc.error) return;
            const summaryEl = document.getElementById(`summary-content-${doc.id}`);
            const cleanEl = document.getElementById(`clean-content-${doc.id}`);
            const ocrEl = document.getElementById(`ocr-textarea-${doc.id}`);
            if (summaryEl) summaryEl.innerHTML = escapeHtml(applyExtraTermsToText(doc.summary || ""));
            if (cleanEl) cleanEl.innerHTML = escapeHtml(applyExtraTermsToText(doc.cleaned_text || ""));
            if (ocrEl) ocrEl.value = applyExtraTermsToText(doc.ocr_text || "");
            renderExtraTermsInfo();
        });
};

if (applyExtraTermsBtn) applyExtraTermsBtn.addEventListener("click", () => {
    window.applyExtraTerms();
    if (applyExtraTermsBtn) {
        const original = applyExtraTermsBtn.textContent;
        applyExtraTermsBtn.textContent = "✓ Uygulandı";
        applyExtraTermsBtn.style.background = "#10b981";
        setTimeout(() => {
            applyExtraTermsBtn.textContent = original;
            applyExtraTermsBtn.style.background = "";
        }, 2000);
    }
});
if (extraTermsInput) extraTermsInput.addEventListener("keydown", (e) => {
    if (e.key === "Enter") { e.preventDefault(); window.applyExtraTerms(); }
});
if (extraTermsInput) extraTermsInput.addEventListener("input", () => {
    if (extraTermsInput.value.trim() === "") {
        extraTerms.clear();
        renderExtraTermsInfo();
    }
});
const extraTermsInfo = document.getElementById("extraTermsInfo");
function renderExtraTermsInfo() {
    if (!extraTermsInfo) return;
    if (extraTerms.size === 0) {
        extraTermsInfo.innerHTML = '<span class="empty-info">Aktif özel sansürler: yok</span>';
        return;
    }
    const chips = Array.from(extraTerms).map(t =>
        `<span class="extra-terms-chip">${escapeHtml(t)}<button type="button" class="chip-clear" data-term="${escapeHtml(t)}">&times;</button></span>`
    ).join("");
    extraTermsInfo.innerHTML = chips;
    extraTermsInfo.querySelectorAll(".chip-clear").forEach(btn => {
        btn.addEventListener("click", () => {
            const term = btn.getAttribute("data-term");
            extraTerms.delete(term);
            renderExtraTermsInfo();
        });
    });
}

window.exportExcel = async () => {
    if (!exportExcelBtn) return;
    const originalText = exportExcelBtn.textContent;
    exportExcelBtn.disabled = true;
    exportExcelBtn.textContent = "İndiriliyor...";
    try {
        const res = await fetch(`${API_BASE}/api/export/excel?mask=${maskParam()}`);
        if (!res.ok) {
            const data = await res.json().catch(() => ({}));
            throw new Error(data.error || "Excel dışa aktarma başarısız");
        }
        const blob = await res.blob();
        downloadBlob(blob, "belgeler.xlsx");
    } catch (err) {
        alert(err.message);
    } finally {
        exportExcelBtn.disabled = false;
        exportExcelBtn.textContent = originalText;
    }
};

if (exportExcelBtn) {
    if (exportExcelBtn) exportExcelBtn.addEventListener("click", exportExcel);
}

function downloadBlob(blob, fileName) {
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = fileName;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    URL.revokeObjectURL(url);
}

window.deleteDocument = async (docId) => {
    if (!confirm("Bu belge kalıcı olarak silinsin mi?")) return;
    try {
        const res = await fetch(`${API_BASE}/api/document/${docId}`, { method: "DELETE" });
        if (!res.ok) {
            const data = await res.json().catch(() => ({}));
            throw new Error(data.error || "Silme başarısız");
        }
        // Satırı listeden kaldır
        const rows = documentsBody.querySelectorAll("tr");
        rows.forEach(tr => {
            const firstCell = tr.querySelector("td");
            if (firstCell && parseInt(firstCell.textContent, 10) === docId) {
                tr.remove();
            }
        });
        // Eğer o an açık olan belge silindiyse paneli sıfırla
        if (currentDocId === docId) {
            currentDocId = null;
            previewFrame.innerHTML = "";
            previewFrame.style.display = "none";
            previewPlaceholder.style.display = "flex";
            previewSub.textContent = "—";
            dynamicTabs.innerHTML = "";
        }
        loadDocuments();
    } catch (err) {
        alert(err.message);
    }
};

async function loadDocuments(q = "") {
    try {
        documentsBody.innerHTML = `<tr><td colspan="6" style="text-align:center;color:#94a3b8;padding:1rem;">Yükleniyor...</td></tr>`;
        const qs = q ? `?q=${encodeURIComponent(q)}&mask=${maskParam()}` : `?mask=${maskParam()}`;
        const res = await fetch(`${API_BASE}/api/documents${qs}`);
        const data = await res.json();
        documentsBody.innerHTML = "";
        const docs = data.documents || [];
        if (docs.length === 0) {
            documentsBody.innerHTML = `<tr><td colspan="6" class="drawer-empty">Aramanızla eşleşen belge bulunamadı.</td></tr>`;
            return;
        }
        docs.forEach(doc => {
            const tr = document.createElement("tr");
            tr.innerHTML = `
                <td>${doc.id}</td>
                <td>${escapeHtml(doc.original_filename)}</td>
                <td>${formatSize(doc.file_size)}</td>
                <td>${escapeHtml(doc.doc_type || doc.mime_type || "Belge")}</td>
                <td>${formatDate(doc.created_at)}</td>
                <td>
                    <button class="btn btn-small detail" onclick="viewDocument(${doc.id})">Detay</button>
                    <button class="btn btn-small reprocess" onclick="reprocessDoc(${doc.id})">Çevrim-içi İşle</button>
                    <button class="btn btn-small excel" onclick="downloadSingleExcel(${doc.id})">📊 Excel</button>
                    <button class="btn btn-small redacted" onclick="downloadRedactedPdf(${doc.id})">⬛ Sansürlü</button>
                    <button class="btn btn-small delete" onclick="deleteDocument(${doc.id})">🗑️ Sil</button>
                </td>
            `;
            documentsBody.appendChild(tr);
        });
    } catch (err) {
        console.error(err);
        documentsBody.innerHTML = `<tr><td colspan="6" style="text-align:center;color:#ef4444;padding:1rem;">Yüklenemedi.</td></tr>`;
    }
}

window.viewDocument = async (id) => {
    try {
        const res = await fetch(`${API_BASE}/api/document/${id}?mask=${maskParam()}`);
        const doc = await res.json();
        if (!res.ok) throw new Error(doc.error || "Detay alınamadı");
        const fieldsHtml = renderFields(doc.extracted_fields || {});
        const win = window.open("", "_blank");
        win.document.write(`
            <html><head><meta charset="UTF-8"><title>Belge ${doc.id}</title>
            <style>body{font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif;padding:2rem;line-height:1.6}pre{white-space:pre-wrap;background:#f5f5f5;padding:1rem;border-radius:6px}label{display:block;margin-top:1rem;font-weight:600;color:#333}</style></head>
            <body>
            <h1>${escapeHtml(doc.original_filename)}</h1>
            <p><strong>ID:</strong> ${doc.id} &bull; <strong>Boyut:</strong> ${doc.file_size} byte &bull; <strong>Tür:</strong> ${escapeHtml(doc.mime_type)} &bull; <strong>Tarih:</strong> ${formatDate(doc.created_at)}</p>
            <label>Özet</label><pre>${escapeHtml(doc.summary || "")}</pre>
            ${fieldsHtml}
            <label>Temizlenmiş Metin</label><pre>${escapeHtml(doc.cleaned_text || "")}</pre>
            <label>OCR Metni</label><pre>${escapeHtml(doc.ocr_text || "")}</pre>
            </body></html>
        `);
        win.document.close();
    } catch (err) {
        alert(err.message);
    }
};

// Drawer controls
if (historyBtn) historyBtn.addEventListener("click", () => {
    drawerBackdrop.classList.add("active");
    historyDrawer.classList.add("active");
    loadDocuments();
});

if (closeDrawer) closeDrawer.addEventListener("click", () => {
    drawerBackdrop.classList.remove("active");
    historyDrawer.classList.remove("active");
});

if (drawerBackdrop) drawerBackdrop.addEventListener("click", () => {
    drawerBackdrop.classList.remove("active");
    historyDrawer.classList.remove("active");
});

if (refreshDrawerBtn) refreshDrawerBtn.addEventListener("click", () => {
    if (drawerSearchInput) drawerSearchInput.value = "";
    loadDocuments();
});

if (refreshBtn) refreshBtn.addEventListener("click", loadDocuments);

let drawerSearchTimer = null;
if (drawerSearchInput) {
    if (drawerSearchInput) drawerSearchInput.addEventListener("input", () => {
        clearTimeout(drawerSearchTimer);
        const q = drawerSearchInput.value.trim();
        drawerSearchTimer = setTimeout(() => loadDocuments(q), 300);
    });
}

function escapeRegExp(text) {
    return String(text).replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

function escapeHtml(text) {
    if (!text) return "";
    const div = document.createElement("div");
    div.textContent = text;
    return div.innerHTML;
}

function formatSize(bytes) {
    if (!bytes) return "0 B";
    const k = 1024;
    const sizes = ["B", "KB", "MB", "GB"];
    const i = Math.floor(Math.log(bytes) / Math.log(k));
    return parseFloat((bytes / Math.pow(k, i)).toFixed(2)) + " " + sizes[i];
}

function formatDate(iso) {
    if (!iso) return "";
    return new Date(iso).toLocaleString("tr-TR");
}
