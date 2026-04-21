/* ══════════════════════════════════════════════════════════════════════════
   NetShield LAN Dashboard Logic
   Handles real-time SocketIO updates, streaming charts, and interactions.
══════════════════════════════════════════════════════════════════════════ */

// ── Clock ──────────────────────────────────────────────────────────────────
function updateClock() {
    const now = new Date();
    const options = { weekday: 'short', year: 'numeric', month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit', second: '2-digit' };
    document.getElementById("clock").textContent = now.toLocaleDateString('en-US', options).toUpperCase();
}
setInterval(updateClock, 1000);
updateClock();

// ── Chart Defaults ────────────────────────────────────────────────────────
Chart.defaults.color = 'hsl(210, 10%, 65%)';
Chart.defaults.font.family = "'Inter', sans-serif";

// ── Network Speed Chart ────────────────────────────────────────────────────
const netCtx = document.getElementById("netChart").getContext("2d");
const netChart = new Chart(netCtx, {
    type: "line",
    data: {
        labels: Array(60).fill(""),
        datasets: [
            {
                label: "UPLINK (MB/s)",
                data: Array(60).fill(0),
                borderColor: "hsl(180, 100%, 50%)",
                backgroundColor: "hsla(180, 100%, 50%, 0.1)",
                fill: true, tension: 0.4, borderWidth: 2, pointRadius: 0
            },
            {
                label: "DOWNLINK (MB/s)",
                data: Array(60).fill(0),
                borderColor: "hsl(270, 70%, 60%)",
                backgroundColor: "hsla(270, 70%, 60%, 0.1)",
                fill: true, tension: 0.4, borderWidth: 2, pointRadius: 0
            }
        ]
    },
    options: {
        responsive: true,
        maintainAspectRatio: false,
        animation: { duration: 800, easing: 'easeOutQuart' },
        scales: {
            x: { display: false },
            y: { 
                beginAtZero: true,
                grid: { color: "hsla(230, 40%, 40%, 0.1)" },
                ticks: { font: { size: 10, weight: 'bold' } }
            }
        },
        plugins: {
            legend: { position: 'top', align: 'end', labels: { boxWidth: 12, usePointStyle: true, font: { size: 11 } } }
        }
    }
});

// ── Network Health Chart ──────────────────────────────────────────────────
const healthCtx = document.getElementById("healthChart").getContext("2d");
const healthChart = new Chart(healthCtx, {
    type: "line",
    data: {
        labels: Array(60).fill(""),
        datasets: [{
            label: "HEALTH SCORE %",
            data: Array(60).fill(80),
            borderColor: "hsl(150, 100%, 50%)",
            backgroundColor: "hsla(150, 100%, 50%, 0.1)",
            fill: true, tension: 0.5, borderWidth: 3, pointRadius: 0
        }]
    },
    options: {
        responsive: true,
        maintainAspectRatio: false,
        animation: { duration: 1000 },
        scales: {
            x: { display: false },
            y: { 
                min: 0, max: 100,
                grid: { color: "hsla(230, 40%, 40%, 0.05)" },
                ticks: { display: false }
            }
        },
        plugins: { legend: { display: false } }
    }
});

// ── SocketIO Integration ──────────────────────────────────────────────────
const socket = io();
const ACTIVE_TOASTS = {};
const DISMISSED_TOASTS = new Set();
const DISMISSED_TRANSFERS = new Set();
let LAST_DEVICES = [];

function createToast(t) {
    const container = document.getElementById("toast-container");
    const toast = document.createElement("div");
    toast.className = "netshield-toast";
    toast.id = `toast-${t.id}`;
    
    const isOut = t.direction.includes("OUT");
    const title = isOut ? "OUTGOING DISPATCH" : "INCOMING DISPATCH";
    const icon = isOut 
        ? `<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="var(--purple)" stroke-width="3"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"></path><polyline points="17 8 12 3 7 8"></polyline><line x1="12" y1="3" x2="12" y2="15"></line></svg>`
        : `<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="var(--green)" stroke-width="3"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"></path><polyline points="7 10 12 15 17 10"></polyline><line x1="12" y1="15" x2="12" y2="3"></line></svg>`;
    const color = isOut ? "var(--purple)" : "var(--green)";

    toast.innerHTML = `
        <div class="toast-header">
            <div class="toast-title" style="color: ${color}">
                ${icon} ${title}
            </div>
            <div class="toast-percent" style="font-size: 0.8rem; font-weight: 800; color: ${color};">${t.progress}%</div>
        </div>
        <div style="font-size: 0.85rem; font-weight: 700; color: var(--text); margin-bottom: 4px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap;">${t.filename}</div>
        <div class="toast-meta">${isOut ? 'Target' : 'Source'}: ${t.addr || t.ip || 'Unknown'}</div>
        <div class="toast-progress-wrap">
            <div class="toast-progress-bar" style="width: ${t.progress}%; background: ${color}"></div>
        </div>
        <div class="toast-actions" id="actions-${t.id}" style="display: none; margin-top: 10px;">
            <button onclick="openDownloads()" style="width: 100%; padding: 8px; border-radius: 8px; background: hsla(210, 100%, 50%, 0.2); border: 1px solid var(--cyan); color: var(--cyan); font-size: 0.75rem; font-weight: 700; cursor: pointer;">OPEN FOLDER</button>
        </div>
    `;
    container.appendChild(toast);
    ACTIVE_TOASTS[t.id] = { el: toast, lastProgress: t.progress };
}

function updateToast(t) {
    const toast = document.getElementById(`toast-${t.id}`);
    if (!toast) return;
    const bar = toast.querySelector(".toast-progress-bar");
    const percent = toast.querySelector(".toast-percent");
    bar.style.width = `${t.progress}%`;
    percent.textContent = `${t.progress}%`;
    ACTIVE_TOASTS[t.id].lastProgress = t.progress;

    if (t.progress >= 100) {
        toast.querySelector(".toast-title").innerHTML = `<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="var(--cyan)" stroke-width="3"><polyline points="20 6 9 17 4 12"></polyline></svg> SUCCESS`;
        toast.querySelector(".toast-title").style.color = "var(--cyan)";
        const actions = document.getElementById(`actions-${t.id}`);
        if (actions) actions.style.display = "block";
        setTimeout(() => removeToast(t.id), 10000); // Give user more time to click open folder
    }
}

function removeToast(id) {
    const toast = document.getElementById(`toast-${id}`);
    if (toast && !toast.classList.contains("closing")) {
        toast.classList.add("closing");
        DISMISSED_TOASTS.add(id);
        setTimeout(() => {
            toast.remove();
            delete ACTIVE_TOASTS[id];
        }, 500);
    }
}

let CURRENT_LAN_IP = "localhost";
let CURRENT_PORT   = 5050;

socket.on("update", (data) => {
    if (data.lan_ip) CURRENT_LAN_IP = data.lan_ip;
    // 0. Transfer Notifications - REMOVED per user request
    /*
    if (data.transfers) {
        data.transfers.forEach(t => {
            if (DISMISSED_TOASTS.has(t.id) || DISMISSED_TRANSFERS.has(t.id)) return;
            // ... throttling logic ...
        });
    }
    */

    // 1. Simple Clock (Date & Time)
    const clock = document.getElementById("clock");
    const now = new Date();
    const timeStr = now.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' });
    const dateStr = now.toLocaleDateString([], { weekday: 'short', month: 'short', day: '2-digit', year: 'numeric' }).toUpperCase();
    clock.textContent = `${dateStr}, ${timeStr}`;

    // 2. KPI Updates
    if (data.upload !== undefined) {
        document.getElementById("kpi-upload").textContent   = (data.upload || 0).toFixed(2) + " MB/S";
        netChart.data.datasets[0].data.push(data.upload);
        netChart.data.datasets[0].data.shift();
    }
    if (data.download !== undefined) {
        document.getElementById("kpi-download").textContent = (data.download || 0).toFixed(2) + " MB/S";
        netChart.data.datasets[1].data.push(data.download);
        netChart.data.datasets[1].data.shift();
    }
    
    document.getElementById("kpi-devices").textContent  = data.device_count || 0;
    document.getElementById("kpi-cpu").textContent      = `${Math.round(data.cpu || 0)}% / ${Math.round(data.ram || 0)}%`;
    
    netChart.update('none'); // Update without full re-animation for performance

    // 3. Security Status
    const badge = document.getElementById("sec-badge");
    badge.textContent = `SYSTEM: ${(data.security || 'Nominal').toUpperCase()}`;
    if (data.security && data.security.includes("Secure")) {
        badge.style.borderColor = "hsla(150, 100%, 50%, 0.4)";
        badge.style.color = "var(--green)";
    } else if (data.security && data.security.includes("Caution")) {
        badge.style.borderColor = "hsla(45, 100%, 50%, 0.4)";
        badge.style.color = "var(--yellow)";
    } else {
        badge.style.borderColor = "hsla(0, 100%, 60%, 0.5)";
        badge.style.color = "var(--red)";
    }

    // 4. Device Discovery List
    const deviceList = document.getElementById("device-list");
    if (data.devices && data.devices.length > 0) {
        deviceList.innerHTML = data.devices.map((dev, idx) => `
            <li style="animation-delay: ${idx * 0.1}s">
                <div class="device-icon-wrap" style="color: ${dev.status.includes("P2P") ? 'var(--cyan)' : 'var(--text-dim)'}; font-size: 1.5rem;">
                    ${dev.icon || '📡'}
                </div>
                <div class="device-info">
                    <span class="device-name">${dev.type}</span>
                    <span class="dev-ip">${dev.ip}</span>
                </div>
            </li>
        `).join("");
    } else {
        deviceList.innerHTML = `<div style="text-align: center; color: var(--text-dim); padding-top: 2rem; font-size: 0.9rem; opacity: 0.6;">
            🔍 Scanning local nodes...<br>
            <span style="font-size: 0.7rem;">(No other NetShield nodes found yet)</span>
        </div>`;
    }

    // 5. AI Alert Feed
    const alertFeed = document.getElementById("alert-feed");
    alertFeed.innerHTML = data.alerts.map(a => `
        <div class="alert-item">
            <strong>[${a.time}]</strong> ${a.msg}
        </div>
    `).join("") || `<div style="color:var(--text-dim); font-size: 0.8rem; text-align: center; padding: 20px;">NOMINAL SYSTEM ACTIVITY</div>`;

    // 6. Network Health
    if (data.network_health) {
        const nh = data.network_health;
        const statusEl = document.getElementById("health-status");
        statusEl.textContent = `STATUS: ${nh.status.toUpperCase()}`;
        statusEl.className = `health-status mode-${nh.status.toLowerCase()}`;

        document.getElementById("health-score").textContent = Math.round(nh.score) + "%";
        document.getElementById("network-load").textContent = Math.round(nh.load) + "%";
        document.getElementById("transfer-delay").textContent = (nh.avg_rtt_ms || 0).toFixed(2) + " ms";

        document.getElementById("health-score-bar").style.width = nh.score + "%";
        document.getElementById("network-load-bar").style.width = nh.load + "%";

        const history = nh.history && nh.history.length ? nh.history : Array(60).fill(nh.score);
        healthChart.data.datasets[0].data = history.slice(-60);
        healthChart.data.labels = Array(healthChart.data.datasets[0].data.length).fill("");

        if (nh.status === "Critical") {
            healthChart.data.datasets[0].borderColor = "var(--red)";
            healthChart.data.datasets[0].backgroundColor = "hsla(0, 100%, 60%, 0.1)";
        } else if (nh.status === "Busy") {
            healthChart.data.datasets[0].borderColor = "var(--yellow)";
            healthChart.data.datasets[0].backgroundColor = "hsla(45, 100%, 50%, 0.1)";
        } else {
            healthChart.data.datasets[0].borderColor = "var(--green)";
            healthChart.data.datasets[0].backgroundColor = "hsla(150, 100%, 50%, 0.1)";
        }
        healthChart.update('none');
    }

    // 7. File Transfers
    const transferList = document.getElementById("transfer-list");
    if (data.transfers && data.transfers.length) {
        const visibleTransfers = data.transfers.filter(t => !DISMISSED_TRANSFERS.has(t.id));
        
        if (visibleTransfers.length === 0) {
            transferList.innerHTML = `<div class="transfer-card empty-telemetry-card" style="grid-column: 1/-1; border-radius: 18px; border: 1px dashed var(--border); background: transparent; min-height: 120px; display: flex; align-items: center; justify-content: center; color: var(--text-dim); font-size: 0.8rem;">CLEARED ACTIVE SESSIONS</div>`;
        } else {
            transferList.innerHTML = visibleTransfers.map(t => `
                <div class="glass transfer-card-wrapper" data-tid="${t.id}" style="padding: 1.25rem; border-radius: 18px; background: hsla(0,0%,100%,0.03); position: relative; border: 1px solid var(--border); transition: all 0.4s ease;">
                    <button class="dismiss-btn" onclick="dismissTransfer('${t.id}')">&times;</button>
                    <div style="font-weight: 800; font-size: 0.9rem; color: var(--text); margin-bottom: 4px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap;">${t.filename}</div>
                    <div style="font-size: 0.65rem; color: var(--text-dim); text-transform: uppercase; letter-spacing: 1px; margin-bottom: 12px;">
                        ${t.direction} · ${t.addr || t.ip || 'LAN'} · ${t.mode.toUpperCase()} · ${(t.size/1024/1024).toFixed(1)} MB
                    </div>
                    
                    <div class="progress-track" style="height: 12px; margin-bottom: 12px; background: hsla(0,0%,0%,0.3); border-radius: 6px; overflow: hidden; border: 1px solid var(--border);">
                        <div class="progress-fill" style="width: ${t.progress}%; height: 100%; box-shadow: 0 0 15px var(--cyan-glow); background: linear-gradient(90deg, var(--cyan), var(--purple)); transition: width 0.5s ease;"></div>
                    </div>

                    <div style="display: grid; grid-template-columns: 1fr 1fr; gap: 10px; font-size: 0.75rem; color: var(--text-dim);">
                        <div>Speed: <span style="color:var(--cyan); font-weight: 700;">${(t.throughput_mbps || 0).toFixed(2)} MB/s</span></div>
                        <div>RTT: <span style="color:var(--text);">${(t.avg_rtt_ms || 0).toFixed(1)} ms</span></div>
                        <div>Progress: <span style="color:var(--text); font-weight: 800;">${t.progress}%</span></div>
                        <div>Status: <span style="color: ${t.status.startsWith('❌') ? 'var(--red)' : 'var(--green)'}; font-weight:700; font-size: 0.65rem;">${t.status.toUpperCase()}</span></div>
                    </div>

                    ${t.progress >= 100 ? `<button class="card-action-btn" onclick="openDownloads()" style="margin-top: 12px; height: 32px; font-size: 0.7rem;"><svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="3"><path d="M22 19a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h5l2 3h9a2 2 0 0 1 2 2z"></path></svg> SHOW IN FOLDER</button>` : ''}
                </div>
            `).join("");
        }
    } else {
        transferList.innerHTML = `
            <div class="transfer-card empty-telemetry-card" style="grid-column: 1/-1; border-radius: 18px; border: 1px dashed var(--border); background: transparent; min-height: 120px; display: flex; align-items: center; justify-content: center; color: var(--text-dim); font-size: 0.8rem;">
                NO ACTIVE DISPATCH SESSIONS
            </div>
        `;
    }

    const summaryNormal = document.getElementById("summary-normal");
    const summaryParallel = document.getElementById("summary-parallel");
    if (data.transfer_summary) {
        const renderSummary = (item, label) => {
            if (!item || !item.count) {
                const hint = (label === "normal")
                    ? "Complete one sequential transfer to populate the baseline."
                    : "Complete one parallel transfer to populate the performance view.";
                return `
                    <div class="summary-state" style="padding: 10px; border: 1px dashed var(--border); border-radius: 8px; text-align: center;">
                        <div class="summary-value" style="font-size: 0.75rem; font-weight: 800; color: var(--text-dim); margin-bottom: 4px;">NO DATA</div>
                        <div class="dim" style="font-size: 0.6rem; opacity: 0.6;">${hint}</div>
                    </div>
                `;
            }
            return `
                <div style="font-size:0.8rem; color:var(--text-dim); display:grid; gap:8px;">
                    <div style="display:flex; justify-content:space-between;"><span>Runs</span> <span style="color:var(--text); font-weight:800;">${item.count}</span></div>
                    <div style="display:flex; justify-content:space-between;"><span>Avg Speed</span> <span style="color:var(--cyan); font-weight:800;">${item.avg_throughput_mbps.toFixed(2)} MB/s</span></div>
                    <div style="display:flex; justify-content:space-between;"><span>Avg Duration</span> <span style="color:var(--text);">${item.avg_duration_sec.toFixed(2)} s</span></div>
                </div>
            `;
        };

        if (summaryNormal) summaryNormal.innerHTML = renderSummary(data.transfer_summary.normal, "normal");
        if (summaryParallel) summaryParallel.innerHTML = renderSummary(data.transfer_summary.parallel, "parallel");
    }
});

socket.on("staged_asset", (data) => {
    // This allows every connected device to see when a file is ready to be shared
    const statusEl = document.getElementById("file-ready-status");
    const nameEl   = document.getElementById("ready-filename");
    const feedback = document.getElementById("ft-feedback");
    
    STAGED_FILE_PATH = data.url; 
    document.getElementById("ft-path").value = data.filename; 
    
    statusEl.style.display = "flex";
    statusEl.className = "dim";
    
    const fallbackUrl = data.url;
    nameEl.innerHTML = `
        Asset Staged from <strong>${data.source}</strong>: <strong>${data.filename}</strong><br>
        <div style="margin-top: 8px; display: flex; align-items: start; gap: 12px; background: hsla(0,0%,0%,0.2); padding: 10px; border-radius: 8px; border: 1px solid var(--border);">
            <img src="https://api.qrserver.com/v1/create-qr-code/?size=80x80&data=${encodeURIComponent(fallbackUrl)}" style="border-radius: 4px; background: white; padding: 2px;">
            <div>
                <div style="font-size: 0.65rem; color: var(--cyan); margin-bottom: 4px;">SCAN TO DOWNLOAD</div>
                <a href="${fallbackUrl}" target="_blank" style="color: white; text-decoration: underline; word-break: break-all;">${fallbackUrl}</a>
            </div>
        </div>
    `;
    feedback.textContent = `New asset from ${data.source} is ready for network distribution.`;
});

// ── Chat Interaction ───────────────────────────────────────────────────────
async function sendChat() {
    const input = document.getElementById("chat-in");
    const log = document.getElementById("chat-log");
    const query = input.value.trim();
    if (!query) return;

    input.value = "";
    
    // User message
    const userMsg = document.createElement("div");
    userMsg.className = "msg user-msg";
    userMsg.textContent = query;
    log.appendChild(userMsg);
    log.scrollTop = log.scrollHeight;

    try {
        const response = await fetch("/api/chat", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ query })
        });
        const data = await response.json();
        
        // Bot message
        const botMsg = document.createElement("div");
        botMsg.className = "msg bot-msg";
        botMsg.style.whiteSpace = "pre-wrap"; // Support multi-line
        botMsg.textContent = data.reply;
        log.appendChild(botMsg);
        log.scrollTop = log.scrollHeight;
    } catch (e) {
        console.error("Chat Error:", e);
    }
}

document.getElementById("chat-in").addEventListener("keypress", (e) => {
    if (e.key === "Enter") sendChat();
});

// ── File Transfer Action ───────────────────────────────────────────────────
let STAGED_FILE_PATH = "";

async function handleFileSelect(input) {
    const file = input.files[0];
    if (!file) return;

    const statusEl = document.getElementById("file-ready-status");
    const nameEl = document.getElementById("ready-filename");
    const dispatchBtn = document.getElementById("dispatch-btn");
    const feedback = document.getElementById("ft-feedback");

    statusEl.style.display = "flex";
    statusEl.className = "dim status-blink";
    nameEl.textContent = `Uploading ${file.name}...`;
    dispatchBtn.disabled = true;

    const formData = new FormData();
    formData.append("file", file);

    try {
        const res = await fetch("/api/upload", {
            method: "POST",
            body: formData
        });
        const data = await res.json();
        
        if (data.ok) {
            STAGED_FILE_PATH = data.path;
            const fileId = data.file_id;
            const fallbackUrl = `http://${CURRENT_LAN_IP}:${CURRENT_PORT}/api/serve/${fileId}`;
            
            document.getElementById("ft-path").value = data.path;
            statusEl.className = "dim"; // stop blinking
            nameEl.innerHTML = `
                Asset Ready: <strong>${data.filename}</strong><br>
                <div style="margin-top: 8px; display: flex; align-items: start; gap: 12px; background: hsla(0,0%,0%,0.2); padding: 10px; border-radius: 8px; border: 1px solid var(--border);">
                    <img src="https://api.qrserver.com/v1/create-qr-code/?size=80x80&data=${encodeURIComponent(fallbackUrl)}" style="border-radius: 4px; background: white; padding: 2px;">
                    <div>
                        <div style="font-size: 0.65rem; color: var(--cyan); margin-bottom: 4px;">WEB FALLBACK BRIDGE</div>
                        <a href="${fallbackUrl}" target="_blank" style="color: white; text-decoration: underline; word-break: break-all;">${fallbackUrl}</a>
                    </div>
                </div>
            `;
            feedback.textContent = "Asset staged. Browser bridge generated.";
        } else {
            throw new Error(data.msg || "Upload failed");
        }
    } catch (e) {
        console.error("Upload Error:", e);
        statusEl.className = "dim";
        nameEl.textContent = "Upload Failed.";
        nameEl.style.color = "var(--red)";
        alert("Failed to stage asset for dispatch.");
    } finally {
        dispatchBtn.disabled = false;
    }
}

async function sendFile(targetOverride = null) {
    const ip = targetOverride || document.getElementById("ft-ip").value;
    const path = document.getElementById("ft-path").value || STAGED_FILE_PATH;
    // ... rest of sendFile logic ...
    const mode = document.getElementById("ft-mode").value;
    const parallelism = parseInt(document.getElementById("ft-parallelism").value || "1", 10);
    const chunkSizeKb = parseInt(document.getElementById("ft-chunk").value || "256", 10);
    const compression = document.getElementById("ft-compression").checked;
    const encryption = document.getElementById("ft-encryption").checked;
    const feedback = document.getElementById("ft-feedback");

    if (!ip || !path) return alert("System requires both Target IP and Source Asset.");

    feedback.className = "status-strip active status-blink";
    feedback.textContent = ip.includes(",") ? "Initializing Broadcast Dispatch to multiple nodes..." : "Negotiating target handshake and starting secure stream...";

    try {
        const res = await fetch("/api/sendfile", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
                target_ip: ip,
                file_path: path,
                mode,
                parallelism,
                chunk_size_kb: chunkSizeKb,
                compression,
                encryption
            })
        });
        const data = await res.json();
        
        if (data.ok) {
            feedback.className = "status-strip active";
            feedback.textContent = data.msg || "Dispatch successful.";
            STAGED_FILE_PATH = "";
        } else {
            feedback.className = "status-strip idle";
            feedback.style.color = "var(--red)";
            feedback.textContent = data.msg || "Dispatch aborted.";
        }
    } catch (e) {
        feedback.className = "status-strip idle";
        feedback.textContent = "Dispatch failed: target node unreachable or control error.";
        console.error("Dispatch Error:", e);
    }
}

async function broadcastFile() {
    if (!LAST_DEVICES.length) return alert("No devices discovered on network.");
    const ips = LAST_DEVICES.map(d => d.ip).join(", ");
    await sendFile(ips);
}

function dismissTransfer(id) {
    DISMISSED_TRANSFERS.add(id);
    // Instant UI feedback: Find all cards with this ID and fade them out immediately
    const cards = document.querySelectorAll('.transfer-card-wrapper');
    cards.forEach(card => {
        if (card.getAttribute('data-tid') === id) {
            card.classList.add('fade-out');
            setTimeout(() => card.remove(), 400);
        }
    });
}

async function openDownloads() {
    try {
        await fetch("/api/open-downloads", { method: "POST" });
    } catch (e) {
        console.error("Failed to open downloads:", e);
    }
}
