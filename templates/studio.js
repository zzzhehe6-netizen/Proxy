const $ = (id) => document.getElementById(id);

function clientId() {
  let id = localStorage.getItem("kira_client_id");
  if (!id) {
    id = "web-" + Math.random().toString(36).slice(2, 10);
    localStorage.setItem("kira_client_id", id);
  }
  return id;
}

async function api(path, opts = {}) {
  const res = await fetch(path, {
    ...opts,
    headers: {
      "content-type": "application/json",
      "X-Client-Id": clientId(),
      ...(opts.headers || {}),
    },
  });
  const data = await res.json().catch(() => ({ ok: false, error: "phản hồi không hợp lệ" }));
  if (!res.ok) throw new Error(data.error || ("HTTP " + res.status));
  return data;
}

function esc(s) {
  return String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

function md(text) {
  const parts = String(text || "").split(/```/);
  let out = "";
  parts.forEach((p, i) => {
    if (i % 2 === 1) {
      const body = p.replace(/^[a-zA-Z0-9_+-]*\n/, "");
      out += "<pre><code>" + esc(body) + "</code></pre>";
    } else {
      out += esc(p)
        .replace(/`([^`]+)`/g, "<code>$1</code>")
        .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
        .replace(/\n/g, "<br>");
    }
  });
  return out;
}

/* ---------- tabs ---------- */
document.querySelectorAll(".tab").forEach((btn) => {
  btn.addEventListener("click", () => {
    document.querySelectorAll(".tab").forEach((b) => b.classList.remove("active"));
    document.querySelectorAll(".view").forEach((v) => v.classList.remove("active"));
    btn.classList.add("active");
    $("view-" + btn.dataset.view).classList.add("active");
    if (btn.dataset.view === "files") loadFiles();
    if (btn.dataset.view === "settings") { loadConfig(); loadStatus(); }
  });
});

/* ---------- chat ---------- */
function addMsg(role, html) {
  const el = document.createElement("div");
  el.className = "msg " + role;
  el.innerHTML = html;
  $("messages").appendChild(el);
  $("messages").scrollTop = $("messages").scrollHeight;
  return el;
}

async function sendChat(text) {
  addMsg("user", esc(text));
  const host = addMsg("assistant", "<span class='muted'>đang xử lý…</span>");
  $("send-btn").disabled = true;
  try {
    const r = await api("/api/chat", { method: "POST", body: JSON.stringify({ message: text }) });
    let html = md(r.text || "");
    if (r.steps && r.steps.length) {
      html += "<div class='steps'>" + r.steps.map((s) =>
        "<div><b>" + esc(s.tool) + "</b> " + esc(JSON.stringify(s.args)) +
        " → " + esc(String(s.result).slice(0, 200)) + "</div>").join("") + "</div>";
    }
    host.innerHTML = html;
  } catch (e) {
    host.innerHTML = "<span style='color:#fca5a5'>Lỗi: " + esc(e.message) + "</span>";
  } finally {
    $("send-btn").disabled = false;
    $("messages").scrollTop = $("messages").scrollHeight;
  }
}

$("chat-form").addEventListener("submit", (e) => {
  e.preventDefault();
  const text = $("chat-input").value.trim();
  if (!text) return;
  $("chat-input").value = "";
  sendChat(text);
});
$("chat-input").addEventListener("keydown", (e) => {
  if (e.key === "Enter" && !e.shiftKey) {
    e.preventDefault();
    $("chat-form").requestSubmit();
  }
});
$("reset-btn").addEventListener("click", () => {
  $("messages").innerHTML = "";
  addMsg("system", "Đã reset giao diện (lịch sử chat vẫn lưu theo client).");
});

/* ---------- terminal ---------- */
$("py-run").addEventListener("click", async () => {
  const code = $("py-code").value;
  if (!code.trim()) return;
  $("py-out").textContent = "đang chạy…";
  try {
    const r = await api("/api/run", {
      method: "POST",
      body: JSON.stringify({ code, timeout: parseInt($("py-timeout").value || "10", 10) }),
    });
    $("py-out").textContent = (r.out || r.error || "(trống)") + "\n\n[" + (r.ms || 0) + " ms, exit " + r.exit + "]";
  } catch (e) {
    $("py-out").textContent = "Lỗi: " + e.message;
  }
});

/* ---------- files ---------- */
async function loadFiles() {
  try {
    const r = await api("/api/files");
    const ul = $("file-list");
    ul.innerHTML = "";
    (r.files || []).forEach((f) => {
      const li = document.createElement("li");
      li.textContent = f.path + " (" + f.size + "B)";
      li.addEventListener("click", () => openFile(f.path));
      ul.appendChild(li);
    });
    if (!((r.files || []).length)) ul.innerHTML = "<li class='muted'>workspace trống</li>";
  } catch (e) {
    $("file-list").innerHTML = "<li class='muted'>" + esc(e.message) + "</li>";
  }
}
async function openFile(path) {
  try {
    const r = await api("/api/files/read?path=" + encodeURIComponent(path));
    if (!r.ok) { $("file-status").textContent = r.error; return; }
    $("file-path").value = path;
    $("file-content").value = r.content || "";
    $("file-status").textContent = "";
  } catch (e) { $("file-status").textContent = e.message; }
}
$("files-refresh").addEventListener("click", loadFiles);
$("file-new").addEventListener("click", () => {
  $("file-path").value = ""; $("file-content").value = ""; $("file-status").textContent = "";
});
$("file-save").addEventListener("click", async () => {
  const path = $("file-path").value.trim();
  if (!path) { $("file-status").textContent = "thiếu đường dẫn"; return; }
  try {
    const r = await api("/api/files/write", {
      method: "POST",
      body: JSON.stringify({ path, content: $("file-content").value }),
    });
    $("file-status").textContent = r.ok ? ("đã lưu " + r.bytes + "B") : (r.error || "lỗi");
    loadFiles();
  } catch (e) { $("file-status").textContent = e.message; }
});
$("file-delete").addEventListener("click", async () => {
  const path = $("file-path").value.trim();
  if (!path) return;
  try {
    await api("/api/files/delete", { method: "POST", body: JSON.stringify({ path }) });
    $("file-path").value = ""; $("file-content").value = "";
    $("file-status").textContent = "đã xoá";
    loadFiles();
  } catch (e) { $("file-status").textContent = e.message; }
});

/* ---------- build ---------- */
function showBuild(el, r) {
  if (!r.ok) { el.textContent = "Lỗi: " + (r.error || "không rõ") + "\n" + (r.log || ""); return; }
  el.innerHTML = "";
  const info = document.createElement("div");
  info.textContent = "OK · " + (r.rel || r.artifact) + " · " + (r.size || 0) + "B" +
    (r.abi ? " · " + r.abi : "") + (r.verified !== undefined ? (" · verify=" + r.verified) : "");
  el.appendChild(info);
  if (r.rel) {
    const a = document.createElement("a");
    a.className = "dl";
    a.href = "/artifacts/" + encodeURIComponent(r.rel);
    a.textContent = "\nTải " + r.artifact;
    el.appendChild(a);
  }
  if (r.log) {
    const pre = document.createElement("pre");
    pre.style.whiteSpace = "pre-wrap";
    pre.textContent = "\n" + r.log;
    el.appendChild(pre);
  }
  if (r.steps) {
    const pre = document.createElement("pre");
    pre.style.whiteSpace = "pre-wrap";
    pre.textContent = "\n" + r.steps.map((s) => s.cmd + " exit=" + s.exit).join("\n");
    el.appendChild(pre);
  }
}

$("so-build").addEventListener("click", async () => {
  $("so-out").textContent = "đang build…";
  try {
    const r = await api("/api/build/so", {
      method: "POST",
      body: JSON.stringify({
        code: $("so-code").value, name: $("so-name").value, abi: $("so-abi").value,
      }),
    });
    showBuild($("so-out"), r);
  } catch (e) { $("so-out").textContent = "Lỗi: " + e.message; }
});

$("apk-build").addEventListener("click", async () => {
  $("apk-out").textContent = "đang build APK…";
  try {
    const r = await api("/api/build/apk", {
      method: "POST",
      body: JSON.stringify({
        pkg: $("apk-pkg").value.trim(), label: $("apk-label").value.trim(),
        java_src: $("apk-java").value.trim() || null,
        native_so: $("apk-so").value.trim() || null,
      }),
    });
    showBuild($("apk-out"), r);
  } catch (e) { $("apk-out").textContent = "Lỗi: " + e.message; }
});

$("apk-inspect").addEventListener("click", async () => {
  const path = $("apk-so").value.trim();
  if (!path) { $("apk-out").textContent = "nhập đường dẫn apk vào ô native_so"; return; }
  try {
    const r = await api("/api/apk/inspect", { method: "POST", body: JSON.stringify({ path }) });
    $("apk-out").textContent = JSON.stringify(r, null, 2);
  } catch (e) { $("apk-out").textContent = "Lỗi: " + e.message; }
});

/* ---------- settings ---------- */
async function loadConfig() {
  try {
    const c = await api("/api/config");
    $("cfg-model").value = c.model || "";
    $("cfg-key-mask").textContent = c.key_mask ? ("(đã lưu: " + c.key_mask + ")") : "(chưa có)";
    $("cfg-token-mask").textContent = c.token_mask ? ("(đã lưu: " + c.token_mask + ")") : "(chưa có)";
    $("cfg-prompt").value = c.system_prompt || "";
    $("cfg-prompt").placeholder = (c.default_prompt || "").slice(0, 200);
    $("cfg-daily").value = c.daily_limit ?? 60;
    $("cfg-py").value = c.py_daily_limit ?? 40;
    $("cfg-sandbox").checked = !!c.sandbox_enabled;
    $("model-badge").textContent = c.model || "—";
  } catch (e) { $("cfg-status").textContent = e.message; }
}

async function loadStatus() {
  try {
    const s = await api("/api/status");
    $("status-out").textContent = JSON.stringify(s, null, 2);
    const dot = $("dot");
    dot.className = "dot " + (s.sandbox ? "ok" : "bad");
    $("model-badge").textContent = (s.model || "—") + (s.configured ? "" : " (chưa cấu hình)");
  } catch (e) { $("status-out").textContent = e.message; }
}
$("status-refresh").addEventListener("click", loadStatus);

async function saveConfig(restart) {
  const body = {
    model: $("cfg-model").value.trim(),
    system_prompt: $("cfg-prompt").value,
    daily_limit: parseInt($("cfg-daily").value || "0", 10),
    py_daily_limit: parseInt($("cfg-py").value || "0", 10),
    sandbox_enabled: $("cfg-sandbox").checked,
    restart_bot: !!restart,
  };
  const key = $("cfg-key").value.trim();
  const tok = $("cfg-token").value.trim();
  if (key) body.kira_api_key = key;
  if (tok) body.bot_token = tok;
  try {
    const r = await api("/api/config", { method: "POST", body: JSON.stringify(body) });
    $("cfg-key").value = ""; $("cfg-token").value = "";
    $("cfg-status").textContent = "đã lưu · model " + (r.model || "");
    $("model-badge").textContent = r.model || "—";
    loadConfig();
  } catch (e) { $("cfg-status").textContent = e.message; }
}
$("cfg-save").addEventListener("click", () => saveConfig(false));
$("cfg-restart").addEventListener("click", () => saveConfig(true));

loadStatus();
