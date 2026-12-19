// The Agent page: pick the brain (provider + model) and connect plugins.
//
// Secrets typed here go straight to the server, which keeps them in the
// system vault; the server never sends them back, it only says whether a
// secret is set. Everything a plugin server says (tool names, descriptions)
// is shown with textContent, never as HTML.

(() => {
  "use strict";

  const $ = (id) => document.getElementById(id);
  const fmt = (n) => Number(n || 0).toLocaleString();

  // Build an element: h("div", {class: "x", onclick: fn}, child, "text").
  function h(tag, attrs = {}, ...children) {
    const el = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs)) {
      if (v === undefined || v === null || v === false) continue;
      if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
      else if (k === "class") el.className = v;
      else el.setAttribute(k, v === true ? "" : v);
    }
    for (const c of children.flat()) {
      if (c === null || c === undefined || c === false) continue;
      el.append(c instanceof Node ? c : document.createTextNode(String(c)));
    }
    return el;
  }

  function svg(path) {
    const s = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    s.setAttribute("viewBox", "0 0 24 24");
    s.setAttribute("aria-hidden", "true");
    s.innerHTML = path; // constant icons only
    return s;
  }
  const ICONS = {
    "claude-code": '<path d="M12 3l2.2 6.3L21 12l-6.8 2.7L12 21l-2.2-6.3L3 12l6.8-2.7z"/>',
    anthropic: '<path d="M4 7h16M4 12h10M4 17h7"/><circle cx="18" cy="16" r="3"/>',
    ollama: '<rect x="4" y="5" width="16" height="11" rx="2"/><path d="M9 20h6M12 16v4"/>',
    openai: '<path d="M8 12a4 4 0 1 1 8 0 4 4 0 1 1-8 0z"/><path d="M12 2v4M12 18v4M2 12h4M18 12h4"/>',
    lock: '<rect x="5" y="11" width="14" height="9" rx="2"/><path d="M8 11V8a4 4 0 0 1 8 0v3"/>',
    open: '<rect x="5" y="11" width="14" height="9" rx="2"/><path d="M8 11V8a4 4 0 0 1 7.5-2"/>',
    eye: '<path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/>',
    chevron: '<path d="M6 9l6 6 6-6"/>',
    check: '<path d="M5 12.5l4.5 4.5L19 7.5"/>',
  };
  const COSTS = {
    "claude-code": "Included in your Claude plan",
    anthropic: "Billed per request",
    ollama: "Free · on this computer · offline",
    openai: "Depends on the server",
  };

  let brain = null; // /api/agent/brain
  let pluginData = null; // /api/plugins
  const open = new Set(); // plugins shown expanded
  const pulling = new Map(); // model -> progress 0..1

  async function api(method, url, body) {
    const res = await fetch(url, {
      method,
      headers: body ? { "Content-Type": "application/json" } : {},
      body: body ? JSON.stringify(body) : undefined,
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(typeof data.detail === "string" ? data.detail : `Error ${res.status}`);
    return data;
  }

  function banner(text) {
    const b = $("banner");
    b.textContent = text || "";
    b.hidden = !text;
    if (text) setTimeout(() => { if (b.textContent === text) b.hidden = true; }, 7000);
  }
  const fail = (e) => banner(e.message || String(e));

  // ------------------------------------------------------------ core
  function renderCore() {
    if (!brain) return;
    const active = (brain.providers || []).find((p) => p.id === brain.provider);
    $("core-brain").textContent = active ? active.label.replace(/\s*\(.*\)$/, "") : brain.provider;
    const model = brain.selected_model || brain.model || "default model";
    $("core-model").textContent = `${model}${brain.provider === "ollama" ? ` · ${fmt(brain.ollama.num_ctx)} tokens of context` : ""}`;
    $("stat-brain").textContent = brain.ready ? "Online" : "Needs setup";
    $("stat-brain-dot").className = `dot ${brain.ready ? "ok" : "warn"}`;
    document.querySelector(".core").dataset.ready = String(!!brain.ready);
    if (pluginData) {
      const live = pluginData.plugins.filter((p) => p.status === "ready");
      $("stat-plugins").textContent = live.length;
      const tools = live.reduce((n, p) => n + p.tools.filter((t) => t.enabled).length, 0);
      $("stat-tools").textContent = tools;
      $("stat-tokens").textContent = `≈ ${fmt(pluginData.tool_tokens)}`;
    }
    $("cc-note").hidden = brain.provider !== "claude-code";
    renderBudget();
  }

  // How much of a local model's memory the tool definitions take.
  function renderBudget() {
    const box = $("budget");
    if (!brain || !pluginData || brain.provider !== "ollama" || !pluginData.tool_tokens) {
      box.hidden = true;
      return;
    }
    const ctx = brain.ollama.num_ctx;
    const share = pluginData.tool_tokens / ctx;
    box.hidden = false;
    box.dataset.level = share > 0.5 ? "warn" : "ok";
    $("budget-label").textContent = share > 0.5
      ? "Plugin tools fill much of the model's memory: turn some tools off or raise the context."
      : "Plugin tools sent with each question";
    $("budget-value").textContent = `≈ ${fmt(pluginData.tool_tokens)} / ${fmt(ctx)} tokens`;
    $("budget-bar").style.width = `${Math.min(100, Math.round(share * 100))}%`;
  }

  // ------------------------------------------------------------ brain
  function renderProviders() {
    const box = $("providers");
    box.replaceChildren(
      ...(brain.providers || []).map((p) => {
        const on = p.id === brain.provider;
        return h(
          "button",
          { class: "tile provider", role: "radio", "aria-checked": String(on), type: "button", onclick: () => pickProvider(p.id) },
          h("span", { class: "p-top" }, h("span", { class: "p-icon" }, svg(ICONS[p.id] || ICONS.openai)), h("b", {}, p.label.replace(/\s*\(.*\)$/, ""))),
          h("span", { class: "p-cost" }, COSTS[p.id] || ""),
          h("span", { class: "p-state" }, h("span", { class: `dot ${p.ready ? "ok" : "warn"}` }), p.ready ? "Ready" : "Not ready"),
          !p.ready && p.hint ? h("span", { class: "p-hint" }, p.hint) : null,
        );
      }),
    );
  }

  function renderModels() {
    const box = $("models");
    const isOllama = brain.provider === "ollama";
    $("get-models").hidden = !isOllama;
    $("ctx").hidden = !isOllama;
    const selected = brain.selected_model || "";
    let cards;
    if (isOllama) {
      const models = brain.ollama.models || [];
      cards = [
        modelTile("", "Default", ["best installed model with tools"], [], selected === ""),
        ...models.map((m) =>
          modelTile(
            m.id,
            m.id,
            [m.parameters, m.quantization, m.size ? `${(m.size / 1e9).toFixed(1)} GB` : ""].filter(Boolean),
            [
              m.tools ? ["Tools", "good"] : ["No tools", "warn"],
              m.thinking ? ["Thinking", ""] : null,
              m.vision ? ["Vision", ""] : null,
            ].filter(Boolean),
            selected === m.id,
          ),
        ),
      ];
      if (!models.length) cards.push(h("p", { class: "empty" }, brain.ollama.hint || "No model installed yet: download one below."));
      renderContext();
      renderRecommended();
    } else {
      cards = (brain.models || []).map((m) => modelTile(m.id, m.label, [m.id ? m.id : "the provider's choice"], [], selected === m.id));
    }
    box.replaceChildren(...cards);
  }

  function modelTile(id, label, meta, badges, on) {
    return h(
      "button",
      { class: "tile model", role: "radio", "aria-checked": String(on), type: "button", onclick: () => pickModel(id) },
      h("b", {}, label),
      meta.length ? h("span", { class: "meta" }, meta.join(" · ")) : null,
      badges.length ? h("span", { class: "badges" }, badges.map(([t, c]) => h("span", { class: `badge ${c}` }, t))) : null,
    );
  }

  function renderContext() {
    const box = $("ctx-choices");
    box.replaceChildren(
      ...brain.ollama.context_choices.map((n) =>
        h(
          "button",
          { type: "button", role: "radio", "aria-checked": String(n === brain.ollama.num_ctx), onclick: () => pickContext(n) },
          `${n / 1024}k`,
        ),
      ),
    );
  }

  function renderRecommended() {
    const installed = new Set((brain.ollama.models || []).map((m) => m.id));
    $("recommended").replaceChildren(
      ...brain.ollama.recommended.map((r) => {
        const has = installed.has(r.id) || installed.has(`${r.id}:latest`);
        const progress = pulling.get(r.id);
        return h(
          "div",
          { class: "tile rec" },
          h("b", {}, r.label),
          h("small", {}, `${r.note} · ${r.size}`),
          h("small", {}, h("code", {}, r.id)),
          has
            ? h("span", { class: "badges" }, h("span", { class: "badge good" }, "Installed"))
            : progress !== undefined
              ? h("div", { class: "progress", role: "progressbar", "aria-valuenow": Math.round(progress * 100) }, h("i", { style: `width:${Math.round(progress * 100)}%` }))
              : h("button", { class: "btn small", type: "button", onclick: () => pull(r.id) }, "Download"),
        );
      }),
    );
  }

  async function pickProvider(id) {
    if (id === brain.provider) return;
    try {
      await api("POST", "/api/provider", { provider: id });
      await loadBrain();
    } catch (e) { fail(e); }
  }

  async function pickModel(id) {
    try {
      await api("POST", "/api/model", { model: id });
      localStorage.setItem("rubai.model", id);
      await loadBrain();
    } catch (e) { fail(e); }
  }

  async function pickContext(n) {
    try {
      await api("POST", "/api/ollama/context", { num_ctx: n });
      await loadBrain();
    } catch (e) { fail(e); }
  }

  // Download a model, showing Ollama's progress.
  async function pull(model) {
    if (pulling.has(model)) return;
    pulling.set(model, 0);
    renderModels();
    try {
      const res = await fetch("/api/ollama/pull", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ model }),
      });
      if (!res.ok) throw new Error((await res.json().catch(() => ({}))).detail || `Error ${res.status}`);
      const reader = res.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";
      for (;;) {
        const { value, done } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        let cut;
        while ((cut = buffer.indexOf("\n\n")) >= 0) {
          const line = buffer.slice(0, cut).replace(/^data: /, "");
          buffer = buffer.slice(cut + 2);
          const event = JSON.parse(line);
          if (event.error) throw new Error(event.error);
          if (event.total) {
            pulling.set(model, event.completed / event.total);
            renderRecommended();
          }
        }
      }
    } catch (e) {
      fail(e);
    } finally {
      pulling.delete(model);
      await loadBrain().catch(fail);
    }
  }

  $("pull-form").addEventListener("submit", (e) => {
    e.preventDefault();
    const name = $("pull-name").value.trim();
    if (!name) return;
    $("pull-name").value = "";
    if (!brain.ollama.recommended.some((r) => r.id === name)) {
      brain.ollama.recommended.push({ id: name, label: name, size: "?", note: "Your pick" });
    }
    pull(name);
  });

  async function loadBrain() {
    brain = await api("GET", "/api/agent/brain");
    renderProviders();
    renderModels();
    renderCore();
  }

  // ------------------------------------------------------------ plugins
  const STATUS = { ready: "Connected", connecting: "Starting…", error: "Error", off: "Off" };

  function renderPlugins() {
    $("vault-where").textContent = pluginData.secrets_where;
    const box = $("plugins");
    if (!pluginData.plugins.length) {
      box.replaceChildren(h("p", { class: "empty" }, "No plugin yet. Add Notion, Gmail or the servers you already use with Claude Code."));
    } else {
      box.replaceChildren(...pluginData.plugins.map(pluginCard));
    }
    renderCatalog();
    renderCore();
  }

  function pluginCard(p) {
    const enabled = p.tools.filter((t) => t.enabled).length;
    const card = h(
      "article",
      { class: "tile plugin", "data-status": p.status, "data-open": String(open.has(p.id)) },
      h(
        "div",
        { class: "plugin-row" },
        h("span", { class: "glyph", "aria-hidden": "true" }, p.glyph),
        h(
          "div",
          {},
          h("div", { class: "plugin-name" }, h("b", {}, p.name), h("span", { class: "plugin-state" }, h("span", { class: "dot" }), STATUS[p.status] || p.status)),
          h("code", { class: "plugin-cmd", title: p.command }, p.command),
        ),
        h("span", { class: "plugin-count" }, p.status === "ready" ? [h("b", {}, enabled), ` / ${p.tools.length} tools`] : ""),
        h(
          "span",
          { style: "display:flex;align-items:center;gap:6px" },
          h(
            "label",
            { class: "toggle", title: p.enabled ? "Turn off" : "Turn on" },
            h("input", { type: "checkbox", checked: p.enabled, "aria-label": `${p.name} on`, onchange: (e) => changePlugin(p.id, { enabled: e.target.checked }) }),
            h("span", {}),
          ),
          h(
            "button",
            {
              class: "expand", type: "button", "aria-expanded": String(open.has(p.id)), title: "Details",
              onclick: () => { open.has(p.id) ? open.delete(p.id) : open.add(p.id); renderPlugins(); },
            },
            svg(ICONS.chevron),
          ),
        ),
      ),
      p.status === "error" && p.error ? h("p", { class: "plugin-error" }, p.error) : null,
      h("div", { class: "plugin-body" }, pluginBody(p)),
    );
    return card;
  }

  function pluginBody(p) {
    const parts = [];
    if (p.secrets.length) {
      parts.push(
        h("div", {}, h("h4", {}, "Secrets"),
          ...p.secrets.map((s) => {
            const input = h("input", { type: "password", placeholder: s.set ? "Replace…" : "Paste it here", autocomplete: "off", "aria-label": s.label });
            return h(
              "form",
              {
                class: "secret",
                onsubmit: (e) => { e.preventDefault(); if (input.value.trim()) saveSecret(p.id, s.name, input.value); },
              },
              h("label", {}, s.label),
              h("span", { class: `set ${s.set ? "" : "missing"}` }, s.set ? [svg(ICONS.check), "Saved in the vault"] : "Missing"),
              input,
              h("button", { class: "btn small", type: "submit" }, "Save"),
              s.set ? h("button", { class: "btn small danger", type: "button", onclick: () => saveSecret(p.id, s.name, "") }, "Remove") : null,
            );
          }),
        ),
      );
    }
    if (p.tools.length) {
      parts.push(
        h("div", {}, h("h4", {}, `Tools · ${p.tools.filter((t) => t.enabled).length} given to the model`),
          h("div", { class: "tools" },
            [...p.tools].sort((a, b) => b.enabled - a.enabled).map((t) =>
              h(
                "div",
                { class: "tool", "data-enabled": String(t.enabled) },
                h("input", {
                  type: "checkbox", checked: t.enabled, "aria-label": `Give ${t.name} to the model`,
                  onchange: (e) => toggleTool(p, t.name, "disabled_tools", !e.target.checked),
                }),
                h("div", {}, h("code", {}, t.name), h("small", {}, `${t.description} · ≈ ${t.tokens} tok`)),
                t.writes
                  ? h(
                      "button",
                      {
                        class: "lock", type: "button", "data-asks": String(t.asks),
                        title: t.asks ? "Changes your data: asks for your yes first. Click to trust it." : "Trusted: runs without asking. Click to ask first again.",
                        onclick: () => toggleTool(p, t.name, "free_tools", t.asks),
                      },
                      svg(t.asks ? ICONS.lock : ICONS.open),
                      t.asks ? "Asks first" : "Trusted",
                    )
                  : h("span", { class: "lock read", title: "Only reads" }, svg(ICONS.eye), "Reads"),
              ),
            ),
          ),
        ),
      );
    } else if (p.status === "ready") {
      parts.push(h("p", { class: "empty" }, "This server offers no tools."));
    }
    parts.push(
      h("div", { class: "plugin-actions" },
        h("button", { class: "btn ghost small", type: "button", onclick: () => reconnect(p.id) }, "Restart"),
        h("button", { class: "btn danger small", type: "button", onclick: () => removePlugin(p) }, "Remove"),
      ),
    );
    return parts;
  }

  function current(p, key, tool) {
    // Lists the server keeps: rebuilt from the tools shown.
    if (key === "disabled_tools") return p.tools.filter((t) => !t.enabled && t.name !== tool).map((t) => t.name);
    return p.tools.filter((t) => t.writes && !t.asks && t.name !== tool).map((t) => t.name);
  }

  async function toggleTool(p, name, key, add) {
    const list = current(p, key, name);
    if (add) list.push(name);
    await changePlugin(p.id, { [key]: list });
  }

  async function changePlugin(id, changes) {
    try {
      await api("PATCH", `/api/plugins/${encodeURIComponent(id)}`, changes);
      await loadPlugins();
    } catch (e) { fail(e); }
  }

  async function saveSecret(id, name, value) {
    try {
      await api("PUT", `/api/plugins/${encodeURIComponent(id)}/secrets`, { values: { [name]: value } });
      await loadPlugins();
    } catch (e) { fail(e); }
  }

  async function reconnect(id) {
    try {
      await api("POST", `/api/plugins/${encodeURIComponent(id)}/reconnect`);
      await loadPlugins();
    } catch (e) { fail(e); }
  }

  async function removePlugin(p) {
    if (!confirm(`Remove ${p.name} and forget its secrets?`)) return;
    try {
      await api("DELETE", `/api/plugins/${encodeURIComponent(p.id)}`);
      open.delete(p.id);
      await loadPlugins();
    } catch (e) { fail(e); }
  }

  // ------------------------------------------------------------ catalog
  function renderCatalog() {
    const taken = new Set(pluginData.plugins.map((p) => p.id));
    const tiles = pluginData.presets.map((preset) =>
      h(
        "button",
        { class: "tile add-tile", type: "button", disabled: taken.has(preset.id), onclick: () => (preset.transport === "import" ? openImport(preset) : openPreset(preset)) },
        h("span", { class: "glyph", "aria-hidden": "true" }, preset.glyph),
        h("span", {}, h("b", {}, preset.name), h("small", {}, taken.has(preset.id) ? "Added" : preset.tagline)),
      ),
    );
    tiles.push(
      h("button", { class: "tile add-tile plain", type: "button", onclick: () => openImport(null) },
        h("span", { class: "glyph", "aria-hidden": "true" }, "⇣"),
        h("span", {}, h("b", {}, "From Claude Code"), h("small", {}, "Import the MCP servers you added to Claude Code."))),
      h("button", { class: "tile add-tile plain", type: "button", onclick: openCustom },
        h("span", { class: "glyph", "aria-hidden": "true" }, "+"),
        h("span", {}, h("b", {}, "Custom server"), h("small", {}, "Any MCP server: a command or a URL."))),
    );
    $("catalog").replaceChildren(...tiles);
  }

  // One dialog, filled for each kind of plugin. submit() returns a promise.
  let submitDialog = null;
  function showDialog({ glyph, title, tagline, body, action = "Connect", submit }) {
    $("add-glyph").textContent = glyph;
    $("add-title").textContent = title;
    $("add-tagline").textContent = tagline || "";
    $("add-body").replaceChildren(...body);
    $("add-submit").textContent = action;
    $("add-submit").disabled = false;
    $("add-error").hidden = true;
    submitDialog = submit;
    $("add-dialog").showModal();
    const first = $("add-body").querySelector("input");
    if (first) first.focus();
  }

  $("add-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    if (!submitDialog) return;
    $("add-submit").disabled = true;
    try {
      await submitDialog();
      $("add-dialog").close();
      await loadPlugins();
    } catch (err) {
      $("add-error").textContent = err.message;
      $("add-error").hidden = false;
      $("add-submit").disabled = false;
    }
  });
  document.querySelector("[data-cancel]").addEventListener("click", () => $("add-dialog").close());

  function openPreset(preset) {
    const inputs = {};
    const body = preset.secrets.map((s) => {
      inputs[s.name] = h("input", { type: "password", placeholder: s.placeholder || "", autocomplete: "off" });
      return h(
        "label", {}, s.label, inputs[s.name],
        h("small", {}, s.help || "", " ", s.link ? h("a", { href: s.link, target: "_blank", rel: "noopener" }, "Open") : null,
          s.fallback_env ? h("span", {}, ` Empty = the Notion secret of the Brain page (${s.fallback_env[0]}), if set.`) : null),
      );
    });
    if (preset.setup) body.push(h("p", { class: "help" }, "First: ", preset.setup));
    if (preset.needs) body.push(h("p", { class: "help" }, "Needs: ", preset.needs, "."));
    if (preset.warning) body.push(h("p", { class: "warn-line" }, preset.warning));
    body.push(h("p", { class: "help" }, "Runs: ", h("code", {}, [preset.command, ...preset.args].join(" "))));
    showDialog({
      glyph: preset.glyph,
      title: preset.name,
      tagline: preset.tagline,
      body,
      submit: () => {
        const secrets = {};
        for (const [k, el] of Object.entries(inputs)) if (el.value.trim()) secrets[k] = el.value.trim();
        open.add(preset.id);
        return api("POST", "/api/plugins", { preset: preset.id, secrets });
      },
    });
  }

  async function openImport(preset) {
    let servers = [];
    try {
      servers = (await api("GET", "/api/plugins/claude-code")).servers;
    } catch (e) { return fail(e); }
    const boxes = [];
    const list = servers.length
      ? h("div", { class: "import-list" },
          servers.map((s) => {
            const box = h("input", {
              type: "checkbox", value: s.name, disabled: s.imported,
              checked: !s.imported && (!preset || s.name.toLowerCase().includes(preset.id)),
            });
            boxes.push(box);
            return h("label", { class: "import-item" }, box,
              h("span", {}, h("b", {}, s.name, s.imported ? " · already added" : ""),
                h("code", {}, s.command),
                s.secrets.length ? h("small", {}, `${s.secrets.length} secret(s) moved to the vault: ${s.secrets.join(", ")}`) : null));
          }))
      : h("p", { class: "empty" }, "No MCP server found in Claude Code (~/.claude.json). Add one with claude mcp add --scope user, or use a custom server.");
    showDialog({
      glyph: preset ? preset.glyph : "⇣",
      title: preset ? `${preset.name} from Claude Code` : "Import from Claude Code",
      tagline: "The servers you added with claude mcp add --scope user. The connectors of your Claude account (claude.ai) stay with Claude.",
      body: [list],
      action: "Import",
      submit: () => {
        const names = boxes.filter((b) => b.checked && !b.disabled).map((b) => b.value);
        if (!names.length) return Promise.reject(new Error("Tick at least one server."));
        return api("POST", "/api/plugins/claude-code", { names });
      },
    });
  }

  function openCustom() {
    const name = h("input", { type: "text", placeholder: "OneNote", maxlength: 40 });
    const id = h("input", { type: "text", placeholder: "onenote", maxlength: 24, pattern: "[a-z0-9][a-z0-9-]*" });
    const stdio = h("input", { type: "radio", name: "transport", value: "stdio", checked: true });
    const http = h("input", { type: "radio", name: "transport", value: "http" });
    const command = h("input", { type: "text", placeholder: "npx -y some-mcp-server --flag" });
    const url = h("input", { type: "url", placeholder: "https://example.com/mcp" });
    const secretName = h("input", { type: "text", placeholder: "API_KEY (optional)", pattern: "[A-Za-z_][A-Za-z0-9_]*" });
    const secretValue = h("input", { type: "password", placeholder: "Its value", autocomplete: "off" });
    const cmdRow = h("label", {}, "Command", command, h("small", {}, "Started on this computer. Use quotes for arguments with spaces."));
    const urlRow = h("label", {}, "Address", url, h("small", {}, "A Streamable HTTP MCP server. The secret is sent as a Bearer token."));
    const secretLabel = h("label", {}, "Secret", h("span", { class: "transport" }, secretName, secretValue),
      h("small", {}, "Given to the server as an environment variable."));
    const sync = () => {
      cmdRow.hidden = !stdio.checked;
      urlRow.hidden = stdio.checked;
      secretName.hidden = !stdio.checked;
      secretLabel.querySelector("small").textContent = stdio.checked ? "Given to the server as an environment variable." : "Optional token.";
    };
    stdio.addEventListener("change", sync);
    http.addEventListener("change", sync);
    name.addEventListener("input", () => { id.value = name.value.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 24); });
    sync();
    showDialog({
      glyph: "+",
      title: "Custom server",
      tagline: "Any MCP server. Only add servers you trust: they run with your rights.",
      body: [
        h("div", { class: "transport" }, h("label", {}, "Name", name), h("label", {}, "Id", id)),
        h("div", { class: "transport" }, h("label", { class: "import-item" }, stdio, "Command (stdio)"), h("label", { class: "import-item" }, http, "URL (HTTP)")),
        cmdRow, urlRow, secretLabel,
      ],
      submit: () => {
        const body = { id: id.value.trim(), name: name.value.trim(), transport: stdio.checked ? "stdio" : "http", secrets: {} };
        if (stdio.checked) {
          const parts = splitCommand(command.value);
          if (!parts.length) return Promise.reject(new Error("Give the command that starts the server."));
          body.command = parts[0];
          body.args = parts.slice(1);
          const sname = secretName.value.trim();
          if (sname) {
            body.secret_names = [sname];
            if (secretValue.value.trim()) body.secrets[sname] = secretValue.value.trim();
          }
        } else {
          body.url = url.value.trim();
          if (secretValue.value.trim()) {
            body.token = true;
            body.secrets.TOKEN = secretValue.value.trim();
          }
        }
        open.add(body.id);
        return api("POST", "/api/plugins", body);
      },
    });
  }

  // "npx -y pkg --name 'a b'" -> ["npx", "-y", "pkg", "--name", "a b"]
  function splitCommand(text) {
    const out = [];
    const re = /"([^"]*)"|'([^']*)'|(\S+)/g;
    let m;
    while ((m = re.exec(text))) out.push(m[1] ?? m[2] ?? m[3]);
    return out;
  }

  let pollTimer = null;
  async function loadPlugins() {
    pluginData = await api("GET", "/api/plugins");
    renderPlugins();
    clearTimeout(pollTimer);
    // While a server starts, look again shortly.
    if (pluginData.plugins.some((p) => p.status === "connecting")) {
      pollTimer = setTimeout(() => loadPlugins().catch(fail), 1200);
    }
  }

  Promise.all([loadBrain(), loadPlugins()]).catch(fail);
})();
