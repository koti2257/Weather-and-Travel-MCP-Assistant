(() => {
  const els = {
    healthPill: document.getElementById("health-pill"),
    healthText: document.getElementById("health-text"),
    geminiPill: document.getElementById("gemini-pill"),
    geminiText: document.getElementById("gemini-text"),
    refreshBtn: document.getElementById("refresh-btn"),
    serverCount: document.getElementById("server-count"),
    serverList: document.getElementById("server-list"),
    toolsCount: document.getElementById("tools-count"),
    resourcesCount: document.getElementById("resources-count"),
    promptsCount: document.getElementById("prompts-count"),
    tabTools: document.getElementById("tab-tools"),
    tabResources: document.getElementById("tab-resources"),
    tabPrompts: document.getElementById("tab-prompts"),
    chatMessages: document.getElementById("chat-messages"),
    welcomeState: document.getElementById("welcome-state"),
    chatForm: document.getElementById("chat-form"),
    chatInput: document.getElementById("chat-input"),
    maxIterations: document.getElementById("max-iterations"),
    sendBtn: document.getElementById("send-btn"),
    clearChatBtn: document.getElementById("clear-chat-btn"),
    modalBackdrop: document.getElementById("modal-backdrop"),
    modalKicker: document.getElementById("modal-kicker"),
    modalTitle: document.getElementById("modal-title"),
    modalBody: document.getElementById("modal-body"),
    modalClose: document.getElementById("modal-close"),
  };

  let state = { tools: [], resources: [], prompts: [] };

  function escapeHtml(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function renderMarkdownSafe(text) {
    const escaped = escapeHtml(text);
    const blocks = [];
    let working = escaped.replace(/```([\s\S]*?)```/g, (_, code) => {
      const idx = blocks.length;
      blocks.push(`<pre><code>${code.trim()}</code></pre>`);
      return `@@CODEBLOCK_${idx}@@`;
    });

    const lines = working.split(/\r?\n/);
    const out = [];
    let inList = false;

    for (const raw of lines) {
      const line = raw.trim();
      if (!line) {
        if (inList) { out.push("</ul>"); inList = false; }
        continue;
      }
      if (/^@@CODEBLOCK_\d+@@$/.test(line)) {
        if (inList) { out.push("</ul>"); inList = false; }
        out.push(line);
        continue;
      }
      if (/^###\s+/.test(line)) {
        if (inList) { out.push("</ul>"); inList = false; }
        out.push(`<h4>${inlineMd(line.replace(/^###\s+/, ""))}</h4>`);
      } else if (/^##?\s+/.test(line)) {
        if (inList) { out.push("</ul>"); inList = false; }
        out.push(`<h3>${inlineMd(line.replace(/^##?\s+/, ""))}</h3>`);
      } else if (/^[-*•]\s+/.test(line)) {
        if (!inList) { out.push("<ul>"); inList = true; }
        out.push(`<li>${inlineMd(line.replace(/^[-*•]\s+/, ""))}</li>`);
      } else if (/^\d+\.\s+/.test(line)) {
        if (!inList) { out.push("<ul>"); inList = true; }
        out.push(`<li>${inlineMd(line.replace(/^\d+\.\s+/, ""))}</li>`);
      } else {
        if (inList) { out.push("</ul>"); inList = false; }
        out.push(`<p>${inlineMd(line)}</p>`);
      }
    }
    if (inList) out.push("</ul>");

    return out
      .join("")
      .replace(/@@CODEBLOCK_(\d+)@@/g, (_, idx) => blocks[Number(idx)] || "");
  }

  function inlineMd(s) {
    return s
      .replace(/`([^`]+)`/g, "<code>$1</code>")
      .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
      .replace(/\*([^*]+)\*/g, "<em>$1</em>");
  }

  function setPill(el, textEl, variant, label) {
    el.className = `status-pill ${variant}`;
    textEl.textContent = label;
  }

  async function apiFetch(url, options = {}) {
    const res = await fetch(url, {
      headers: { "Content-Type": "application/json", ...(options.headers || {}) },
      ...options,
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      throw new Error(data.detail || `Request failed (${res.status})`);
    }
    return data;
  }

  async function loadDashboard() {
    try {
      const [health, tools, resources, prompts] = await Promise.all([
        apiFetch("/api/v1/health"),
        apiFetch("/api/v1/tools"),
        apiFetch("/api/v1/resources"),
        apiFetch("/api/v1/prompts"),
      ]);

      state = { tools, resources, prompts };
      renderHealth(health);
      renderTools(tools);
      renderResources(resources);
      renderPrompts(prompts);
    } catch (err) {
      setPill(els.healthPill, els.healthText, "err", "Backend offline");
      setPill(els.geminiPill, els.geminiText, "err", "Unavailable");
      els.serverList.innerHTML = `<div class="empty-inline">Failed to load: ${escapeHtml(err.message)}</div>`;
    }
  }

  function renderHealth(health) {
    const connectedCount = health.servers.filter((s) => s.connected).length;
    if (health.status === "ok") {
      setPill(els.healthPill, els.healthText, "ok", `${connectedCount}/${health.servers.length} MCP Servers`);
    } else {
      setPill(els.healthPill, els.healthText, "warn", `${connectedCount}/${health.servers.length} Degraded`);
    }
    setPill(
      els.geminiPill,
      els.geminiText,
      health.gemini_configured ? "ok" : "warn",
      health.gemini_configured ? "Gemini Ready" : "Missing API Key"
    );

    els.serverCount.textContent = String(health.servers.length);
    if (!health.servers.length) {
      els.serverList.innerHTML = `<div class="empty-inline">No MCP servers configured.</div>`;
      return;
    }

    els.serverList.innerHTML = health.servers
      .map(
        (s) => `
      <div class="server-card">
        <div class="server-info">
          <span class="server-dot ${s.connected ? "ok" : "err"}"></span>
          <div>
            <div class="server-name">${escapeHtml(s.name)}</div>
            <div class="server-meta">${escapeHtml(s.transport)} &bull; ${s.tool_count} tool${s.tool_count === 1 ? "" : "s"}</div>
            ${s.error ? `<div class="server-err">${escapeHtml(s.error)}</div>` : ""}
          </div>
        </div>
        <span class="badge ${s.connected ? "live" : "mock"}">${s.connected ? "Online" : "Offline"}</span>
      </div>`
      )
      .join("");
  }

  function renderTools(tools) {
    els.toolsCount.textContent = String(tools.length);
    if (!tools.length) {
      els.tabTools.innerHTML = `<div class="empty-inline">No tools discovered yet.</div>`;
      return;
    }
    els.tabTools.innerHTML = tools
      .map(
        (t, i) => `
      <div class="item-card">
        <div class="item-top">
          <span class="item-title">${escapeHtml(t.original_name)}</span>
          <span class="badge ${escapeHtml(t.server_name)}">${escapeHtml(t.server_name)}</span>
        </div>
        <p class="item-desc">${escapeHtml(t.description)}</p>
        <div class="item-actions">
          <button class="mini-btn" data-run-tool="${i}">Try Tool</button>
        </div>
      </div>`
      )
      .join("");

    els.tabTools.querySelectorAll("[data-run-tool]").forEach((btn) => {
      btn.addEventListener("click", () => openToolModal(state.tools[Number(btn.dataset.runTool)]));
    });
  }

  function renderResources(resources) {
    els.resourcesCount.textContent = String(resources.length);
    if (!resources.length) {
      els.tabResources.innerHTML = `<div class="empty-inline">No resources exposed.</div>`;
      return;
    }
    els.tabResources.innerHTML = resources
      .map(
        (r, i) => `
      <div class="item-card">
        <div class="item-top">
          <span class="item-title">${escapeHtml(r.uri)}</span>
          <span class="badge ${escapeHtml(r.server_name)}">${escapeHtml(r.server_name)}</span>
        </div>
        <p class="item-desc">${escapeHtml(r.description || r.name)}</p>
        <div class="item-actions">
          <button class="mini-btn" data-read-res="${i}">Read URI</button>
        </div>
      </div>`
      )
      .join("");

    els.tabResources.querySelectorAll("[data-read-res]").forEach((btn) => {
      btn.addEventListener("click", () => openResourceModal(state.resources[Number(btn.dataset.readRes)]));
    });
  }

  function renderPrompts(prompts) {
    els.promptsCount.textContent = String(prompts.length);
    if (!prompts.length) {
      els.tabPrompts.innerHTML = `<div class="empty-inline">No prompts exposed.</div>`;
      return;
    }
    els.tabPrompts.innerHTML = prompts
      .map(
        (p, i) => `
      <div class="item-card">
        <div class="item-top">
          <span class="item-title">${escapeHtml(p.name)}</span>
          <span class="badge ${escapeHtml(p.server_name)}">${escapeHtml(p.server_name)}</span>
        </div>
        <p class="item-desc">${escapeHtml(p.description || "Server prompt template")}</p>
        <div class="item-actions">
          <button class="mini-btn" data-use-prompt="${i}">Load Prompt</button>
        </div>
      </div>`
      )
      .join("");

    els.tabPrompts.querySelectorAll("[data-use-prompt]").forEach((btn) => {
      btn.addEventListener("click", () => openPromptModal(state.prompts[Number(btn.dataset.usePrompt)]));
    });
  }

  // Modal helpers
  function openModal(kicker, title, htmlContent) {
    els.modalKicker.textContent = kicker;
    els.modalTitle.textContent = title;
    els.modalBody.innerHTML = htmlContent;
    els.modalBackdrop.classList.remove("hidden");
  }

  function closeModal() {
    els.modalBackdrop.classList.add("hidden");
  }

  function openToolModal(tool) {
    const schema = tool.input_schema || {};
    const props = schema.properties || {};
    const required = new Set(schema.required || []);
    const keys = Object.keys(props);

    const fieldsHtml = keys.length
      ? keys
          .map((k) => {
            const p = props[k] || {};
            const reqMark = required.has(k) ? " *" : "";
            const defaultVal = p.default !== undefined ? String(p.default) : "";
            return `
          <div class="field-group">
            <label for="arg-${escapeHtml(k)}">${escapeHtml(k)}${reqMark} <span style="font-weight:400;color:#64748b">(${escapeHtml(p.type || "string")})</span></label>
            <input id="arg-${escapeHtml(k)}" data-arg-key="${escapeHtml(k)}" data-arg-type="${escapeHtml(p.type || "string")}" value="${escapeHtml(defaultVal)}" placeholder="${escapeHtml(p.description || `Enter ${k}`)}" />
          </div>`;
          })
          .join("")
      : `<p class="subtitle">This tool takes no arguments.</p>`;

    openModal(
      `Direct MCP Call • ${tool.server_name} server`,
      tool.namespaced_name,
      `
        <p style="font-size:0.84rem;color:#94a3b8">${escapeHtml(tool.description)}</p>
        <form id="tool-runner-form" style="display:flex;flex-direction:column;gap:10px">
          ${fieldsHtml}
          <button type="submit" class="send-btn" style="align-self:flex-start">Invoke Tool Directly</button>
        </form>
        <div id="tool-runner-output" class="code-output">Output will appear here (bypasses Gemini — zero LLM tokens used).</div>
      `
    );

    document.getElementById("tool-runner-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      const outEl = document.getElementById("tool-runner-output");
      const args = {};
      e.target.querySelectorAll("[data-arg-key]").forEach((input) => {
        const val = input.value.trim();
        if (!val) return;
        const t = input.dataset.argType;
        if (t === "integer") args[input.dataset.argKey] = parseInt(val, 10);
        else if (t === "number") args[input.dataset.argKey] = parseFloat(val);
        else args[input.dataset.argKey] = val;
      });
      outEl.textContent = "Calling MCP server...";
      try {
        const data = await apiFetch("/api/v1/tools/call", {
          method: "POST",
          body: JSON.stringify({ tool_name: tool.namespaced_name, arguments: args }),
        });
        outEl.textContent = JSON.stringify(data.result, null, 2);
      } catch (err) {
        outEl.textContent = `ERROR: ${err.message}`;
      }
    });
  }

  async function openResourceModal(res) {
    openModal(
      `MCP Resource • ${res.server_name}`,
      res.uri,
      `<div class="code-output">Reading resource from server...</div>`
    );
    try {
      const data = await apiFetch("/api/v1/resources/read", {
        method: "POST",
        body: JSON.stringify({ server_name: res.server_name, uri: res.uri }),
      });
      const text = (data.contents || []).join("\n\n");
      els.modalBody.innerHTML = `<pre class="code-output">${escapeHtml(text)}</pre>`;
    } catch (err) {
      els.modalBody.innerHTML = `<pre class="code-output">ERROR: ${escapeHtml(err.message)}</pre>`;
    }
  }

  function openPromptModal(prompt) {
    openModal(
      `MCP Prompt Template • ${prompt.server_name}`,
      prompt.name,
      `
        <p style="font-size:0.84rem;color:#94a3b8">${escapeHtml(prompt.description || "")}</p>
        <form id="prompt-form" style="display:flex;flex-direction:column;gap:10px">
          <div class="field-group">
            <label for="p-city">city</label>
            <input id="p-city" value="Hyderabad" required />
          </div>
          <div class="field-group">
            <label for="p-date">date</label>
            <input id="p-date" value="tomorrow" />
          </div>
          <button type="submit" class="send-btn" style="align-self:flex-start">Insert Into Chat</button>
        </form>
      `
    );

    document.getElementById("prompt-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      const city = document.getElementById("p-city").value.trim();
      const date = document.getElementById("p-date").value.trim() || "tomorrow";
      try {
        const data = await apiFetch("/api/v1/prompts/get", {
          method: "POST",
          body: JSON.stringify({
            server_name: prompt.server_name,
            prompt_name: prompt.name,
            arguments: { city, date },
          }),
        });
        const text = (data.messages || []).map((m) => m.text).join("\n");
        els.chatInput.value = text;
        autoResizeInput();
        closeModal();
        els.chatInput.focus();
      } catch (err) {
        alert(`Failed to load prompt: ${err.message}`);
      }
    });
  }

  // Chat rendering
  function hideWelcome() {
    if (els.welcomeState) els.welcomeState.remove();
  }

  function appendUserMessage(text) {
    hideWelcome();
    const div = document.createElement("div");
    div.className = "msg user";
    div.innerHTML = `<span class="msg-role">You</span><div class="msg-bubble">${escapeHtml(text)}</div>`;
    els.chatMessages.appendChild(div);
    scrollChat();
  }

  function appendLoadingMessage() {
    const div = document.createElement("div");
    div.className = "msg assistant";
    div.innerHTML = `
      <span class="msg-role">Gemini Agent</span>
      <div class="msg-bubble">
        <span class="typing-indicator">
          <span class="pulse-dot"></span>
          <span class="pulse-dot"></span>
          <span class="pulse-dot"></span>
          <span>Reasoning &amp; calling MCP tools...</span>
        </span>
      </div>`;
    els.chatMessages.appendChild(div);
    scrollChat();
    return div;
  }

  function detectDataSources(trace) {
    const found = new Set();
    for (const step of trace || []) {
      const p = step.observation_preview || "";
      if (p.includes('"data_source": "live"') || p.includes("'data_source': 'live'")) found.add("live");
      if (p.includes('"data_source": "derived"') || p.includes("'data_source': 'derived'")) found.add("derived");
      if (p.includes('"data_source": "mock"') || p.includes("'data_source': 'mock'")) found.add("mock");
    }
    return Array.from(found);
  }

  function replaceWithAssistantResponse(container, data) {
    const uniqueTools = Array.from(new Set(data.tools_used || []));
    const sources = detectDataSources(data.trace);

    const toolBadges = uniqueTools
      .map((name) => {
        const cls = name.startsWith("weather") ? "weather" : name.startsWith("travel") ? "travel" : "";
        return `<span class="badge ${cls}">${escapeHtml(name)}</span>`;
      })
      .join("");

    const sourceBadges = sources
      .map((src) => `<span class="badge ${src}">source: ${escapeHtml(src)}</span>`)
      .join("");

    const traceStepsHtml = (data.trace || [])
      .map((step) => {
        const cls = step.is_error ? "error" : step.action;
        const argsBlock = step.tool_args ? `<pre>Args: ${escapeHtml(JSON.stringify(step.tool_args, null, 2))}</pre>` : "";
        const obsBlock = step.observation_preview
          ? `<pre>${escapeHtml(step.observation_preview)}</pre>`
          : "";
        return `
        <div class="trace-step ${cls}">
          <div class="trace-step-head">
            <span>Step #${step.iteration} &bull; ${escapeHtml(step.action)}</span>
            <span>${escapeHtml(step.tool_name || "")}</span>
          </div>
          ${argsBlock}
          ${obsBlock}
        </div>`;
      })
      .join("");

    container.innerHTML = `
      <span class="msg-role">Gemini Agent &bull; ${data.iterations} iteration${data.iterations === 1 ? "" : "s"}</span>
      <div class="msg-bubble md">${renderMarkdownSafe(data.answer)}</div>
      <div class="meta-row">
        ${toolBadges}
        ${sourceBadges}
      </div>
      ${
        (data.trace || []).length
          ? `<details class="trace-details">
              <summary>
                <span>Inspect ReAct Trace (${data.trace.length} step${data.trace.length === 1 ? "" : "s"})</span>
                <span>▾</span>
              </summary>
              <div class="trace-body">${traceStepsHtml}</div>
            </details>`
          : ""
      }
    `;
    scrollChat();
  }

  function replaceWithError(container, message) {
    container.classList.add("error");
    container.innerHTML = `
      <span class="msg-role">Error</span>
      <div class="msg-bubble">${escapeHtml(message)}</div>`;
    scrollChat();
  }

  function scrollChat() {
    els.chatMessages.scrollTop = els.chatMessages.scrollHeight;
  }

  function autoResizeInput() {
    els.chatInput.style.height = "auto";
    els.chatInput.style.height = Math.min(els.chatInput.scrollHeight, 140) + "px";
  }

  async function sendQuery(query) {
    const clean = query.trim();
    if (!clean) return;
    appendUserMessage(clean);
    els.chatInput.value = "";
    autoResizeInput();
    els.sendBtn.disabled = true;

    const loader = appendLoadingMessage();
    try {
      const data = await apiFetch("/api/v1/chat", {
        method: "POST",
        body: JSON.stringify({
          query: clean,
          max_iterations: Number(els.maxIterations.value) || 6,
        }),
      });
      replaceWithAssistantResponse(loader, data);
    } catch (err) {
      replaceWithError(loader, err.message);
    } finally {
      els.sendBtn.disabled = false;
      els.chatInput.focus();
    }
  }

  // Event listeners
  document.querySelectorAll(".tab").forEach((tab) => {
    tab.addEventListener("click", () => {
      document.querySelectorAll(".tab").forEach((t) => {
        t.classList.remove("active");
        t.setAttribute("aria-selected", "false");
      });
      document.querySelectorAll(".tab-panel").forEach((p) => p.classList.remove("active"));
      tab.classList.add("active");
      tab.setAttribute("aria-selected", "true");
      document.getElementById(`tab-${tab.dataset.tab}`).classList.add("active");
    });
  });

  document.querySelectorAll(".starter-card").forEach((btn) => {
    btn.addEventListener("click", () => sendQuery(btn.dataset.prompt));
  });

  els.chatForm.addEventListener("submit", (e) => {
    e.preventDefault();
    sendQuery(els.chatInput.value);
  });

  els.chatInput.addEventListener("input", autoResizeInput);
  els.chatInput.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      sendQuery(els.chatInput.value);
    }
  });

  els.clearChatBtn.addEventListener("click", () => {
    location.reload();
  });

  els.refreshBtn.addEventListener("click", loadDashboard);
  els.modalClose.addEventListener("click", closeModal);
  els.modalBackdrop.addEventListener("click", (e) => {
    if (e.target === els.modalBackdrop) closeModal();
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") closeModal();
  });

  loadDashboard();
})();
