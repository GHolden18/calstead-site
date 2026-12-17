// Calstead client portal: Gabe's admin page. Add clients, people, AI employees,
// counts by hand, notes, monthly reports, invoices and vendor costs.
(function () {
  const P = window.Portal, D = P.dates, esc = P.esc;
  const api = P.make("admin");
  const $ = (id) => document.getElementById(id);
  let clients = [], clientId = null, data = null, tab = "agents", editing = null;

  if (api.demo) {
    $("demoline").hidden = false;
    $("viewas").href = "/portal/?demo";
  }

  const RUNS = ["Runs on your own cloud computer", "Runs in your Microsoft Copilot Studio", "Runs in your own account"];
  const agentOpts = () => data.agents.map((a) => [a.id, a.name]);
  const list = (v) => String(v || "").split(",").map((s) => s.trim()).filter(Boolean);
  const pairs = (v) => Object.fromEntries(list(v).map((p) => { const i = p.lastIndexOf("="); return [p.slice(0, i).trim(), parseInt(p.slice(i + 1), 10) || 0]; }).filter((p) => p[0]));
  // Settings spec <-> lines "key | Label | on" or "key | Label | A / B / C".
  const specToText = (v) => (v || []).map((x) => [x.key, x.label, x.type === "bool" ? (x.default ? "on" : "off") : (x.options || []).map((o) => (o === x.default && o !== x.options[0] ? o + "*" : o)).join(" / ")].join(" | ")).join("\n");
  const textToSpec = (t) => String(t || "").split("\n").map((l) => l.trim()).filter(Boolean).map((l) => {
    const [key, label, rest] = l.split("|").map((x) => (x || "").trim());
    if (!/^[a-z0-9_]+$/.test(key || "") || !label || !rest) throw new Error(`Setting line not understood: "${l}". Use key | Label | on`);
    if (/^(on|off)$/i.test(rest)) return { key, label, type: "bool", default: /^on$/i.test(rest) };
    const raw = rest.split("/").map((x) => x.trim()).filter(Boolean), options = raw.map((o) => o.replace(/\*$/, "").trim());
    if (options.length < 2) throw new Error(`"${label}" needs on, off, or at least two choices split by /`);
    const star = raw.findIndex((o) => o.endsWith("*"));
    return { key, label, type: "choice", options, default: options[star >= 0 ? star : 0] };
  });
  const agentName = (id) => (data.agents.find((a) => a.id === id) || {}).name || "";

  // Each tab: table, title, form fields, list columns, and how rows come from `data`.
  const SPECS = {
    clients: {
      table: "clients", title: "Clients", rows: () => clients,
      fields: [["name", "Business name", "text", { req: 1 }], ["hourly_value", "Value of an hour ($)", "number", { def: 50 }], ["stripe_customer_id", "Stripe customer id (cus_…)", "text"]],
      cols: [["name", "Name"], ["hourly_value", "$/hour"], ["stripe_customer_id", "Stripe customer"]],
    },
    members: {
      table: "members", title: "People who can sign in", rows: () => data.members,
      fields: [["email", "Email", "email", { req: 1 }], ["name", "Name", "text"], ["title", "Title", "text"], ["can_pay", "Can pay invoices", "bool"]],
      cols: [["email", "Email"], ["name", "Name"], ["title", "Title"], ["can_pay", "Can pay", (v) => (v ? "Yes" : "No")], ["user_id", "Signed in yet", (v) => (v ? "Yes" : "Not yet")]],
    },
    agents: {
      table: "agents", title: "AI employees", rows: () => data.agents,
      fields: [["name", "Name", "text", { req: 1, ph: "The quote prepper" }], ["status", "Status", "select", { opts: [["training", "In training"], ["working", "Working"], ["paused", "Paused"]] }],
        ["runs_on", "Where it runs", "select", { opts: RUNS.map((r) => [r, r]) }], ["unit", "What it counts", "text", { def: "tasks", ph: "quotes" }],
        ["minutes_per_task", "Minutes saved per task", "number", { def: 5 }], ["started_on", "Started", "date", { def: () => D.today() }], ["sort", "Order", "number", { def: 0 }],
        ["job", "What it does (one sentence)", "textarea", { wide: 1 }],
        ["catch_types", "Catch types, comma separated (the only labels it may report)", "list", { wide: 1, ph: "Missing hole dimensions, Finish not specified" }],
        ["settings_spec", "Settings the client can change, one per line: key | Label | on (or off) for a switch, or key | Label | Choice A / Choice B for a pick list (first is the default, or mark one with *)", "spec", { wide: 1, ph: "label_newsletters | Label newsletters | on" }]],
      cols: [["name", "Name"], ["status", "Status"], ["unit", "Counts"], ["minutes_per_task", "Min/task"], ["catch_types", "Catch types", (v) => (v || []).join(", ")],
        ["last_seen_at", "Last check-in", (v) => (v ? new Date(v).toLocaleString("en-US", { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" }) : "Never")]],
      extra: (r) => `<button type="button" class="ghost" data-key="${esc(r.id)}">Make key</button>`,
    },
    counts: {
      table: "daily_summaries", title: "Counts by hand (for agents that can't send their own)", keyless: 1,
      rows: () => data.summaries.slice().sort((p, q) => (q.day > p.day ? 1 : -1)).slice(0, 40),
      fields: [["agent_id", "AI employee", "select", { opts: agentOpts, req: 1 }], ["day", "Day", "date", { def: () => D.today(), req: 1 }], ["done", "Done", "number", { def: 0 }],
        ["caught", "Caught", "number", { def: 0 }], ["caught_by_type", "Caught by type (type=count, comma separated)", "pairs", { wide: 1 }]],
      cols: [["day", "Day"], ["agent_id", "AI employee", agentName], ["done", "Done"], ["caught", "Caught"], ["source", "From"]],
      before: (r) => ({ ...r, source: "manual" }),
    },
    notes: {
      table: "agent_notes", title: "Notes (shown in Recent activity and reports)", rows: () => data.notes.slice().sort((p, q) => (q.day > p.day ? 1 : -1)),
      fields: [["agent_id", "AI employee", "select", { opts: agentOpts, req: 1 }], ["day", "Day", "date", { def: () => D.today() }], ["note", "Note", "textarea", { wide: 1, req: 1 }]],
      cols: [["day", "Day"], ["agent_id", "AI employee", agentName], ["note", "Note"]],
    },
    reports: {
      table: "reports", title: "Monthly reports", rows: () => data.reports,
      fields: [["month", "Month", "month", { def: () => D.addMonths(D.monthOf(D.today()), -1), req: 1 }], ["published", "Published (client can see it)", "bool"],
        ["headline", "Headline", "text", { wide: 1 }], ["notes", "Notes from Gabe (one per line)", "textarea", { wide: 1 }]],
      cols: [["month", "Month", (v) => P.monthName(v)], ["headline", "Headline"], ["published", "Published", (v) => (v ? "Yes" : "Draft")]],
      extra: (r) => `<a class="btn ghost" style="padding:6px 12px;min-height:36px;font-size:.88rem" href="${api.demo ? "/portal/?demo" : "/portal/"}#report-${esc(r.month.slice(0, 7))}">Preview</a>`,
    },
    invoices: {
      table: "invoices", title: "Invoices (Stripe fills these in once it's connected; add by hand until then)", rows: () => data.invoices,
      fields: [["number", "Number", "text", { req: 1, ph: "CS-0001" }], ["period", "Period", "text", { ph: "January 2027" }], ["amount_cents", "Amount ($)", "money", { req: 1 }],
        ["status", "Status", "select", { opts: [["open", "Open"], ["paid", "Paid"], ["void", "Void"]] }], ["due_date", "Due", "date"],
        ["description", "Description", "text", { def: "Managed AI employees" }], ["hosted_url", "Pay link (Stripe invoice page)", "text", { wide: 1 }], ["pdf_url", "Receipt or PDF link", "text", { wide: 1 }]],
      cols: [["number", "Number"], ["period", "Period"], ["amount_cents", "Amount", P.money], ["status", "Status"], ["due_date", "Due"]],
    },
    vendors: {
      table: "vendor_costs", title: "Costs the client pays vendors directly", rows: () => data.vendors,
      fields: [["vendor", "Vendor", "text", { req: 1, ph: "Orgo cloud computer" }], ["amount", "Amount", "text", { req: 1, ph: "$29 a month" }], ["billed_by", "Billed by", "text", { ph: "Billed by Orgo" }], ["sort", "Order", "number", { def: 0 }]],
      cols: [["vendor", "Vendor"], ["amount", "Amount"], ["billed_by", "Billed by"]],
    },
    requests: {
      table: "change_requests", title: "Change requests from the client", rows: () => data.requests, noform: 1,
      fields: [], cols: [["created_at", "Sent", (v) => new Date(v).toLocaleDateString("en-US")], ["agent_id", "AI employee", (v) => agentName(v) || "General"], ["body", "Request"], ["done", "Done", (v) => (v ? "Yes" : "Open")]],
      extra: (r) => r.done ? "" : `<button type="button" class="ghost" data-done="${esc(r.id)}">Mark done</button>`,
    },
  };
  const TABS = [["agents", "AI employees"], ["members", "People"], ["counts", "Counts"], ["notes", "Notes"], ["reports", "Reports"], ["invoices", "Invoices"], ["vendors", "Vendor costs"], ["requests", "Requests"], ["clients", "Clients"]];

  // ---------- sign in ----------
  function showOnly(id) { ["login", "denied", "admin"].forEach((x) => ($(x).hidden = x !== id)); }
  $("signin").addEventListener("submit", async (e) => {
    e.preventDefault(); $("loginerr").hidden = true;
    try { const r = await api.signIn($("email").value.trim(), location.origin + "/portal/admin/"); if (r.instant) return start(); $("sent").hidden = false; }
    catch (err) { $("loginerr").textContent = err.message; $("loginerr").hidden = false; }
  });
  document.addEventListener("click", async (e) => {
    if (e.target.closest("[data-signout]")) { await api.signOut(); location.reload(); }
    if (e.target.closest("[data-close]")) e.target.closest("dialog").close();
  });

  async function start() {
    const user = await api.session();
    if (!user) { showOnly("login"); return; }
    if (!(await api.isAdmin())) { showOnly("denied"); return; }
    showOnly("admin");
    await loadClients();
  }

  async function loadClients(pick) {
    clients = await api.clients();
    if (!clients.length) { clientId = null; tab = "clients"; data = { agents: [], members: [], summaries: [], notes: [], reports: [], invoices: [], vendors: [], requests: [] }; drawClientPicker(); draw(); return; }
    clientId = pick || (clients.find((c) => c.id === clientId) || clients[0]).id;
    drawClientPicker();
    await loadData();
  }
  function drawClientPicker() {
    $("client").innerHTML = clients.length ? clients.map((c) => `<option value="${esc(c.id)}">${esc(c.name)}</option>`).join("") : `<option value="">Add your first client below</option>`;
    $("client").value = clientId || "";
  }
  $("client").addEventListener("change", async (e) => { clientId = e.target.value; editing = null; await loadData(); });
  async function loadData() { data = await api.load(clientId); draw(); }

  // ---------- form ----------
  function fieldHtml([k, label, type, o = {}]) {
    const id = "f-" + k, req = o.req ? " required" : "", ph = o.ph ? ` placeholder="${esc(o.ph)}"` : "", wide = o.wide ? ' class="wide"' : "";
    let input;
    if (type === "select") { const opts = typeof o.opts === "function" ? o.opts() : o.opts; input = `<select id="${id}"${req}>${opts.map(([v, t]) => `<option value="${esc(v)}">${esc(t)}</option>`).join("")}</select>`; }
    else if (type === "textarea" || type === "spec") input = `<textarea id="${id}"${req}${ph}></textarea>`;
    else if (type === "bool") return `<div${wide}><label class="check" for="${id}"><input type="checkbox" id="${id}"> ${esc(label)}</label></div>`;
    else { const t = { number: "number", money: "number", date: "date", month: "month", email: "email" }[type] || "text"; input = `<input id="${id}" type="${t}"${type === "money" ? ' step="0.01" min="0"' : type === "number" ? ' step="any"' : ""}${req}${ph}>`; }
    return `<div${wide}><label for="${id}">${esc(label)}</label>${input}</div>`;
  }
  function setForm(row) {
    const s = SPECS[tab];
    s.fields.forEach(([k, , type, o = {}]) => {
      const el = $("f-" + k); let v = row ? row[k] : typeof o.def === "function" ? o.def() : o.def;
      if (type === "bool") { el.checked = !!v; return; }
      if (type === "list") v = (v || []).join(", ");
      if (type === "spec") v = specToText(v);
      if (type === "pairs") v = Object.entries(v || {}).map(([a, b]) => `${a}=${b}`).join(", ");
      if (type === "money") v = v == null ? "" : (v / 100).toFixed(2);
      if (type === "month") v = v ? String(v).slice(0, 7) : "";
      if (type === "date") v = v ? String(v).slice(0, 10) : "";
      if (type === "select" && v == null) { el.selectedIndex = 0; return; }
      el.value = v ?? "";
    });
    editing = row || null;
    $("savebtn").textContent = row ? "Save changes" : "Add";
    $("formtitle").textContent = (row ? "Edit · " : "Add · ") + TABS.find((t) => t[0] === tab)[1];
  }
  function readForm() {
    const s = SPECS[tab], row = {};
    const NULLABLE = new Set(["stripe_customer_id", "name", "title", "hosted_url", "pdf_url", "due_date"]);
    s.fields.forEach(([k, , type]) => {
      const el = $("f-" + k); let v = type === "bool" ? el.checked : el.value.trim();
      if (v === "" && NULLABLE.has(k) && !(tab === "agents" || tab === "clients")) { row[k] = null; return; }
      if (v === "" && k === "stripe_customer_id") { row[k] = null; return; }
      if (v === "" && ["number", "date", "month"].includes(type)) return; // let the database default apply
      if (type === "number") v = Number(v);
      if (type === "money") v = Math.round(Number(v || 0) * 100);
      if (type === "list") v = list(v);
      if (type === "spec") v = textToSpec(v);
      if (type === "pairs") v = pairs(v);
      if (type === "month") v = v + "-01";
      row[k] = v;
    });
    if (tab !== "clients") row.client_id = clientId;
    if (editing && editing.id) row.id = editing.id;
    return s.before ? s.before(row) : row;
  }
  $("form").addEventListener("submit", async (e) => {
    e.preventDefault(); $("formerr").hidden = $("formok").hidden = true;
    try {
      const row = readForm();
      if (tab === "counts" && row.caught_by_type) {
        const a = data.agents.find((x) => x.id === row.agent_id), bad = Object.keys(row.caught_by_type).filter((k) => !(a.catch_types || []).includes(k));
        if (bad.length) throw new Error("Not on this AI employee's catch list: " + bad.join(", "));
      }
      const saved = await api.save(SPECS[tab].table, row);
      const msg = editing ? "Saved." : "Added.";
      if (tab === "clients") await loadClients(saved.id); else await loadData();
      $("formok").textContent = msg; $("formok").hidden = false;
    } catch (err) { $("formerr").textContent = err.message; $("formerr").hidden = false; }
  });
  $("clearbtn").addEventListener("click", () => setForm(null));

  // ---------- list ----------
  function draw() {
    $("formerr").hidden = $("formok").hidden = true;
    $("tabs").innerHTML = TABS.map(([k, t]) => `<button type="button" data-tab="${k}" class="${k === tab ? "cur" : ""}">${t}${k === "requests" && data.requests.some((r) => !r.done) ? " ●" : ""}</button>`).join("");
    const s = SPECS[tab];
    const needClient = tab !== "clients" && !clientId;
    $("form").innerHTML = needClient ? `<p class="empty wide">Add a client first, on the Clients tab.</p>` : s.fields.map(fieldHtml).join("");
    $("form").closest(".panel").hidden = !!s.noform;
    $("savebtn").hidden = $("clearbtn").hidden = needClient;
    if (!needClient && !s.noform) setForm(null);
    $("viewas").hidden = !clientId;
    $("listtitle").textContent = s.title;
    const rows = needClient ? [] : s.rows();
    $("list").innerHTML = rows.length ? `<table class="rows stack"><thead><tr>${s.cols.map((c) => `<th>${esc(c[1])}</th>`).join("")}<th></th></tr></thead><tbody>${rows.map((r, i) => `<tr>${s.cols.map(([k, l, f]) => `<td data-l="${esc(l)}">${esc(f ? f(r[k]) : r[k] ?? "")}</td>`).join("")}
      <td class="btns">${s.noform ? "" : `<button type="button" class="ghost" data-edit="${i}">Edit</button> `}${s.extra ? s.extra(r) : ""}${s.keyless ? "" : ` <button type="button" class="ghost" data-del="${i}">Delete</button>`}</td></tr>`).join("")}</tbody></table>`
      : `<p class="empty">Nothing here yet.</p>`;
  }
  document.addEventListener("click", async (e) => {
    const t = e.target.closest("[data-tab]"); if (t) { tab = t.dataset.tab; editing = null; draw(); return; }
    const s = SPECS[tab];
    const ed = e.target.closest("[data-edit]"); if (ed) { setForm(s.rows()[+ed.dataset.edit]); $("form").scrollIntoView({ behavior: "smooth", block: "center" }); return; }
    const del = e.target.closest("[data-del]");
    if (del) {
      const r = s.rows()[+del.dataset.del];
      if (del.dataset.sure !== "1") { del.dataset.sure = "1"; del.textContent = "Sure? Delete"; return; }
      try { await api.remove(s.table, r.id); if (tab === "clients") await loadClients(); else await loadData(); }
      catch (err) { $("formerr").textContent = err.message; $("formerr").hidden = false; }
      return;
    }
    const dn = e.target.closest("[data-done]");
    if (dn) { await api.save("change_requests", { id: dn.dataset.done, done: true }); await loadData(); return; }
    const k = e.target.closest("[data-key]");
    if (k) {
      try {
        const key = await api.newAgentKey(k.dataset.key);
        $("keytext").textContent = `PORTAL_URL=${api.config.url}\nPORTAL_PUBLISHABLE_KEY=${api.config.key}\nPORTAL_AGENT_KEY=${key}`;
        $("keydlg").showModal();
      } catch (err) { $("formerr").textContent = err.message; $("formerr").hidden = false; }
    }
  });
  $("copykey").addEventListener("click", async () => { try { await navigator.clipboard.writeText($("keytext").textContent); $("copykey").textContent = "Copied"; } catch (_) { $("copykey").textContent = "Select and copy"; } });

  start().catch((err) => { showOnly("login"); $("loginerr").textContent = err.message; $("loginerr").hidden = false; });
})();
