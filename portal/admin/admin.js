// Calstead's own view of the portal: every client, every AI employee, requests and money.
// portal/app.js loads this file only for a Calstead admin. What keeps clients out is the
// database (row-level security): these pages would be empty for anyone else.
window.PortalAdmin = { make({ api, root, nav, open, clientsChanged }) {
  const P = window.Portal, D = P.dates, esc = P.esc;
  const $ = (id) => document.getElementById(id);
  // Demo portals (demo-mode.js) stay out of every client count and list, but what people ask for there still reaches Requests; the Clients page shows them on their own.
  let demos = [];
  const everyClient = () => [...all.clients, ...demos];
  async function loadAll() {
    const x = await api.loadAll(), isDemo = window.DemoPortal.is;
    demos = x.clients.filter(isDemo);
    const ids = new Set(demos.map((c) => c.id));
    x.clients = x.clients.filter((c) => !ids.has(c.id));
    ["members", "agents", "summaries", "invoices"].forEach((k) => (x[k] = x[k].filter((r) => !ids.has(r.client_id))));
    return x;
  }
  let all = null, clientId = null, data = null, tab = "agents", editing = null, page = "home";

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
      table: "clients", title: "Company details", rows: () => everyClient().filter((c) => c.id === clientId),
      fields: [["name", "Business name", "text", { req: 1 }], ["hourly_value", "Value of an hour ($)", "number", { def: 50 }], ["stripe_customer_id", "Stripe customer id (cus_…)", "text"]],
      cols: [["name", "Name"], ["hourly_value", "$/hour"], ["stripe_customer_id", "Stripe customer"]],
    },
    members: {
      table: "members", title: "People who can sign in", rows: () => data.members,
      fields: [["email", "Email", "email", { req: 1 }], ["name", "Name", "text"], ["title", "Title", "text"], ["role", "Role", "select", { opts: [["member", "Member"], ["admin", "Company admin (manages their team)"]] }], ["can_pay", "Can pay invoices", "bool"]],
      cols: [["email", "Email"], ["name", "Name"], ["title", "Title"], ["role", "Role", (v) => (v === "admin" ? "Admin" : "Member")], ["can_pay", "Can pay", (v) => (v ? "Yes" : "No")], ["user_id", "Signed in yet", (v) => (v ? "Yes" : "Not yet")]],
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
      extra: (r) => `<a class="btn ghost small" href="#" data-openclient="${esc(clientId)}" data-hash="#report-${esc(r.month.slice(0, 7))}">Preview</a>`,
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
  const TABS = [["agents", "AI employees"], ["members", "People"], ["counts", "Counts"], ["notes", "Notes"], ["reports", "Reports"], ["invoices", "Invoices"], ["vendors", "Vendor costs"], ["requests", "Requests"], ["clients", "Company"]];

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
    $("formtitle").textContent = tab === "clients" ? "Company details" : (row ? "Edit · " : "Add · ") + TABS.find((t) => t[0] === tab)[1];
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

  // ---------- numbers ----------
  const day = 864e5;
  const agoText = (t) => {
    const m = Math.round((Date.now() - new Date(t)) / 60000);
    return m < 2 ? "just now" : m < 60 ? m + " min ago" : m < 48 * 60 ? Math.round(m / 60) + " h ago" : Math.round(m / 1440) + " days ago";
  };
  const clientName = (id) => (everyClient().find((c) => c.id === id) || {}).name || "";
  const of = (t, id) => all[t].filter((r) => r.client_id === id);
  const openReqs = () => all.requests.filter((r) => !r.done);
  const openInv = () => all.invoices.filter((i) => i.status === "open");
  const overdue = (i) => i.due_date && i.due_date < D.today();
  const mark = (c, t) => `<span class="s ${c}">${esc(t)}</span>`;
  const cell = (k, v, sub) => `<div><span class="k">${k}</span><b>${v}</b><small>${esc(sub)}</small></div>`;

  // An agent that checks in every few minutes is judged by its last check-in; one that only
  // sends a daily count is judged by the day of its last report.
  function health(a) {
    const reports = all.summaries.filter((r) => r.agent_id === a.id).map((r) => r.day).sort(), last = reports[reports.length - 1];
    const seen = a.last_seen_at ? Date.now() - new Date(a.last_seen_at) : null;
    const lastText = a.last_seen_at ? agoText(a.last_seen_at) : last ? P.dayName(last) : "—";
    if (a.status === "paused") return { c: "mu", t: "Paused", last: lastText };
    if (seen != null) return seen < 60 * 60000 ? { c: "ok", t: "Online", last: lastText } : { c: "er", t: "Not checking in", last: lastText, bad: 1 };
    if (!last) return { c: a.status === "training" ? "mu" : "wa", t: a.status === "training" ? "In training" : "No reports", last: lastText, bad: a.status !== "training" };
    const quiet = (D.parse(D.today()) - D.parse(last)) / day;
    if (a.status === "training") return { c: "ru", t: "In training", last: lastText };
    return quiet > 3 ? { c: "wa", t: "Quiet " + Math.round(quiet) + " days", last: lastText, bad: 1 } : { c: "ok", t: "Reporting", last: lastText };
  }
  function needsYou() {
    const out = [];
    openReqs().forEach((r) => out.push({ w: 1, c: r.client_id, t: "Change request", d: r.body, go: "#admin/requests", b: "Open" }));
    openInv().filter(overdue).forEach((i) => out.push({ w: 0, c: i.client_id, t: "Invoice overdue", d: `${i.number} · ${P.money(i.amount_cents)} · was due ${P.dayName(i.due_date)}`, go: "#admin/billing", b: "Open" }));
    all.agents.forEach((a) => { const h = health(a); if (h.bad) out.push({ w: h.c === "er" ? 0 : 2, c: a.client_id, t: h.t, d: `${a.name} · last heard ${h.last}`, go: `#admin/client-${a.client_id}/agents`, b: "Open" }); });
    all.clients.forEach((c) => {
      const m = of("members", c.id);
      if (!m.length) out.push({ w: 3, c: c.id, t: "No people yet", d: "Nobody at this company can sign in.", go: `#admin/client-${c.id}/members`, b: "Add people" });
      else if (!m.some((x) => x.role === "admin")) out.push({ w: 3, c: c.id, t: "No company admin", d: "Nobody there can manage the team.", go: `#admin/client-${c.id}/members`, b: "Pick one" });
      const not = m.filter((x) => !x.user_id && x.created_at && Date.now() - new Date(x.created_at) > 3 * day);
      if (not.length) out.push({ w: 4, c: c.id, t: "Never signed in", d: not.map((x) => x.name || x.email).join(", "), go: `#admin/client-${c.id}/members`, b: "Open" });
    });
    return out.sort((p, q) => p.w - q.w);
  }

  // ---------- pages ----------
  function home() {
    const m = D.monthOf(D.today()), now = all.summaries.filter((r) => D.monthOf(r.day) === m), need = needsYou();
    const t = P.totals(now, all.agents, 0), due = openInv().reduce((n, i) => n + i.amount_cents, 0), late = openInv().filter(overdue).length;
    const bad = all.agents.filter((a) => health(a).bad).length;
    root.innerHTML = `<div class="crumb"><b>Overview</b><span>${esc(new Date().toLocaleDateString("en-US", { weekday: "long", month: "short", day: "numeric" }))}</span><span class="sp"><button type="button" data-newclient>Add client</button></span></div>
      <div class="pad">
        <div class="strip">${cell("Clients", all.clients.length, `${all.members.filter((x) => x.user_id).length} of ${all.members.length} people signed in`)}
          ${cell("AI employees", all.agents.length, bad ? bad + (bad === 1 ? " needs a look" : " need a look") : "none need a look")}
          ${cell("Open requests", openReqs().length, openReqs().length ? "waiting on you" : "all answered")}
          ${cell("Hours saved", P.fmt(t.hours), "all clients, this month")}
          ${cell("Unpaid invoices", P.money(due), late ? late + " overdue" : "none overdue")}</div>
        <div class="pn"><div class="ph">Needs you<span>${need.length ? need.length + " to look at" : "All clear"}</span></div>
          ${need.length ? `<div class="tblwrap"><table class="adm">${need.slice(0, 12).map((n) => `<tr class="go" data-go="${esc(n.go)}"><td><b>${esc(n.t)}</b><span class="sub">${esc(clientName(n.c))}</span></td><td class="wide">${esc(n.d)}</td><td class="r"><a class="btn ghost small" href="${esc(n.go)}">${esc(n.b)}</a></td></tr>`).join("")}</table></div>` : `<p class="empty">Nothing needs you right now.</p>`}</div>
        ${clientTable()}
      </div>`;
  }
  function clientTable() {
    const m = D.monthOf(D.today());
    return `<div class="pn"><div class="ph">Clients<span>${all.clients.length} in all</span></div>${all.clients.length ? `<div class="tblwrap"><table class="adm"><thead><tr><th>Client</th><th>People</th><th>AI employees</th><th class="r">Hours saved this month</th><th>Last heard</th><th class="r">Open requests</th><th class="r">Unpaid</th><th></th></tr></thead><tbody>
      ${all.clients.map((c) => {
        const ag = of("agents", c.id), ppl = of("members", c.id), hs = ag.map(health), bad = hs.filter((h) => h.bad).length;
        const x = P.totals(all.summaries.filter((r) => r.client_id === c.id && D.monthOf(r.day) === m), ag, 0);
        const seen = ag.map((a) => a.last_seen_at || (all.summaries.filter((r) => r.agent_id === a.id).map((r) => r.day).sort().pop() || "")).filter(Boolean).map((v) => (v.length === 10 ? +D.parse(v) : +new Date(v))).sort((p, q) => q - p)[0];
        const due = openInv().filter((i) => i.client_id === c.id).reduce((n, i) => n + i.amount_cents, 0), rq = openReqs().filter((r) => r.client_id === c.id).length;
        return `<tr class="go" data-go="#admin/client-${esc(c.id)}"><td><b>${esc(c.name)}</b></td><td>${ppl.filter((p) => p.user_id).length} of ${ppl.length} signed in</td><td>${ag.length ? (bad ? mark("wa", `${bad} of ${ag.length} to check`) : mark("ok", `${ag.length} fine`)) : '<span class="note">None yet</span>'}</td>
          <td class="num" data-l="Hours saved">${P.fmt(x.hours)}</td><td data-l="Last heard">${seen ? esc(agoText(seen)) : "—"}</td><td class="num" data-l="Open requests">${rq || "—"}</td><td class="num" data-l="Unpaid">${due ? P.money(due) : "—"}</td><td class="r"><button type="button" class="ghost small" data-openclient="${esc(c.id)}">Their portal</button></td></tr>`;
      }).join("")}</tbody></table></div>` : `<p class="empty">No clients yet. Add the first one.</p>`}</div>`;
  }
  const clientsPage = () => { root.innerHTML = `<div class="crumb"><b>Clients</b><span class="sp"><button type="button" data-newclient>Add client</button></span></div><div class="pad">${clientTable()}${demoTable()}</div>`; };
  const demoTable = () => (demos.length ? `<div class="pn"><div class="ph">Demo portals<span>Not clients, not counted anywhere</span></div><div class="tblwrap"><table class="adm">${demos.map((c) => `<tr><td><b>${esc(c.name)}</b></td><td class="r"><button type="button" class="ghost small" data-openclient="${esc(c.id)}">Open portal</button></td></tr>`).join("")}</table></div></div>` : "");
  function agentsPage() {
    const m = D.monthOf(D.today());
    root.innerHTML = `<div class="crumb"><b>AI employees</b><span>Every client</span></div><div class="pad"><div class="pn"><div class="tblwrap"><table class="adm"><thead><tr><th>AI employee</th><th>Client</th><th>Health</th><th>Last heard</th><th class="r">Done this month</th><th class="r">Waiting on the client</th></tr></thead><tbody>
      ${all.agents.map((a) => ({ a, h: health(a) })).sort((p, q) => (q.h.bad || 0) - (p.h.bad || 0)).map(({ a, h }) => `<tr class="go" data-go="#admin/client-${esc(a.client_id)}/agents"><td><b>${esc(a.name)}</b><span class="sub">${esc(a.runs_on)}</span></td><td>${esc(clientName(a.client_id))}</td><td>${mark(h.c, h.t)}</td><td data-l="Last heard">${esc(h.last)}</td><td class="num" data-l="This month">${P.fmt(all.summaries.filter((r) => r.agent_id === a.id && D.monthOf(r.day) === m).reduce((n, r) => n + r.done, 0))} ${esc(a.unit)}</td><td class="num" data-l="Waiting">${a.waiting_count || "—"}</td></tr>`).join("") || `<tr><td class="empty">No AI employees yet.</td></tr>`}</tbody></table></div></div></div>`;
  }
  function requestsPage() {
    const row = (r) => `<tr><td><b>${esc(clientName(r.client_id))}</b><span class="sub">${esc((all.agents.find((a) => a.id === r.agent_id) || {}).name || "General")}</span></td><td class="wide">${esc(r.body)}</td><td>${esc(new Date(r.created_at).toLocaleDateString("en-US", { month: "short", day: "numeric" }))}</td><td class="r">${r.done ? '<span class="note">Done</span>' : `<button type="button" class="small" data-done="${esc(r.id)}">Mark done</button>`}</td></tr>`;
    const o = openReqs(), d = all.requests.filter((r) => r.done).slice(0, 40);
    root.innerHTML = `<div class="crumb"><b>Requests</b></div><div class="pad">
      <div class="pn"><div class="ph">Open<span>${o.length}</span></div>${o.length ? `<div class="tblwrap"><table class="adm">${o.map(row).join("")}</table></div>` : `<p class="empty">Every request is answered.</p>`}</div>
      <div class="pn"><div class="ph">Done, and changes clients made themselves<span>Latest ${d.length}</span></div>${d.length ? `<div class="tblwrap"><table class="adm">${d.map(row).join("")}</table></div>` : `<p class="empty">Nothing yet.</p>`}</div></div>`;
  }
  function billingPage() {
    const tag = (i) => (i.status === "paid" ? mark("ok", "Paid") : i.status === "open" ? (overdue(i) ? mark("er", "Overdue") : mark("wa", "Open")) : mark("mu", i.status));
    root.innerHTML = `<div class="crumb"><b>Billing</b><span>Every client's invoices</span></div><div class="pad"><div class="pn">${all.invoices.length ? `<div class="tblwrap"><table class="adm"><thead><tr><th>Invoice</th><th>Client</th><th>Period</th><th class="r">Amount</th><th>Due</th><th>Status</th></tr></thead><tbody>
      ${all.invoices.slice().sort((p, q) => (p.status === "open" ? 0 : 1) - (q.status === "open" ? 0 : 1)).map((i) => `<tr class="go" data-go="#admin/client-${esc(i.client_id)}/invoices"><td><b>${esc(i.number)}</b></td><td>${esc(clientName(i.client_id))}</td><td>${esc(i.period)}</td><td class="num">${P.money(i.amount_cents)}</td><td data-l="Due">${esc(i.due_date ? P.dayName(i.due_date) : "—")}</td><td>${tag(i)}</td></tr>`).join("")}</tbody></table></div>` : `<p class="empty">No invoices yet. Add one from a client's Invoices tab.</p>`}</div></div>`;
  }

  // ---------- one client ----------
  async function clientPage(id, t) {
    const isNew = id === "new";
    clientId = isNew ? null : id; tab = isNew ? "clients" : SPECS[t] ? t : "agents"; editing = null;
    if (!isNew && !(data && data.client && data.client.id === id)) { root.innerHTML = `<p class="empty">Loading…</p>`; data = await api.load(id); }
    if (page !== "client" || clientId !== (isNew ? null : id)) return;   // moved on while it loaded
    root.innerHTML = `<div class="crumb"><a href="#admin/clients">Clients</a><i class="slash">/</i><b>${esc(isNew ? "New client" : data.client.name)}</b><span class="sp">${isNew ? "" : `<button type="button" class="ghost" data-openclient="${esc(id)}">Open their portal</button>`}</span></div>
      ${isNew ? "" : `<div role="tablist" class="atabs" aria-label="${esc(data.client.name)}">${TABS.map(([k, x]) => `<button type="button" role="tab" data-tab="${k}" aria-selected="${k === tab}">${x}${k === "requests" && data.requests.some((q) => !q.done) ? `<em>${data.requests.filter((q) => !q.done).length}</em>` : ""}</button>`).join("")}</div>`}
      <div class="panel" id="listpanel"${isNew || tab === "clients" ? " hidden" : ""}><h2 id="listtitle"></h2><div id="list"></div></div>
      <div class="panel" id="formpanel"><h2 id="formtitle"></h2><form class="form" id="form"></form>
        <div class="acts"><button type="submit" form="form" id="savebtn">Save</button><button type="button" class="ghost" id="clearbtn">Clear</button></div></div>
      <p class="err" id="formerr" role="alert" hidden></p><p class="ok" id="formok" role="status" hidden></p>`;
    draw();
  }
  function draw() {
    const s = SPECS[tab];
    $("form").innerHTML = s.fields.map(fieldHtml).join("");
    $("formpanel").hidden = !!s.noform;
    if (!s.noform) setForm(tab === "clients" && clientId ? s.rows()[0] : null);
    if (tab === "clients") { $("clearbtn").hidden = true; return; }
    $("listtitle").textContent = s.title;
    const rows = s.rows();
    $("list").innerHTML = rows.length ? `<div class="tblwrap"><table class="adm"><thead><tr>${s.cols.map((c) => `<th>${esc(c[1])}</th>`).join("")}<th></th></tr></thead><tbody>${rows.map((r, i) => `<tr>${s.cols.map(([k, l, f]) => `<td data-l="${esc(l)}">${esc(f ? f(r[k]) : r[k] ?? "")}</td>`).join("")}
      <td class="btns">${s.noform ? "" : `<button type="button" class="ghost small" data-edit="${i}">Edit</button> `}${s.extra ? s.extra(r) : ""}${s.keyless || s.noform ? "" : ` <button type="button" class="ghost small" data-del="${i}">Delete</button>`}</td></tr>`).join("")}</tbody></table></div>`
      : `<p class="empty">Nothing here yet.</p>`;
  }
  const say = (id, t) => { const e = $(id); if (e) { e.textContent = t; e.hidden = false; } };
  async function refresh() {
    all = await loadAll(); clientsChanged(everyClient()); drawNav();
    if (clientId) data = await api.load(clientId);
  }
  root.addEventListener("submit", async (e) => {
    if (e.target.id !== "form") return;
    e.preventDefault(); $("formerr").hidden = $("formok").hidden = true;
    const was = editing, btn = $("savebtn"); btn.disabled = true;
    try {
      const row = readForm();
      if (tab === "counts" && row.caught_by_type) {
        const a = data.agents.find((x) => x.id === row.agent_id), bad = Object.keys(row.caught_by_type).filter((k) => !(a.catch_types || []).includes(k));
        if (bad.length) throw new Error("Not on this AI employee's catch list: " + bad.join(", "));
      }
      const fresh = tab === "clients" && !clientId, saved = await api.save(SPECS[tab].table, row);
      await refresh();
      if (fresh) { data = null; location.hash = `#admin/client-${saved.id}/members`; return; }
      draw(); say("formok", was ? "Saved." : "Added.");
    } catch (err) { say("formerr", err.message); }
    finally { btn.disabled = false; }
  });
  root.addEventListener("click", async (e) => {
    const hit = (q) => e.target.closest(q);
    let b;
    try {
      if ((b = hit("[data-openclient]"))) { e.preventDefault(); open(b.dataset.openclient, b.dataset.hash); return; }
      if (hit("[data-newclient]")) { location.hash = "#admin/client-new"; return; }
      if (hit("#clearbtn")) { setForm(null); return; }
      if ((b = hit("[data-tab]"))) { location.hash = `#admin/client-${clientId}/${b.dataset.tab}`; return; }
      if ((b = hit("[data-edit]"))) { setForm(SPECS[tab].rows()[+b.dataset.edit]); $("formpanel").scrollIntoView({ behavior: "smooth", block: "center" }); return; }
      if ((b = hit("[data-del]"))) {
        if (b.dataset.sure !== "1") { b.dataset.sure = "1"; b.textContent = "Sure? Delete"; return; }
        b.disabled = true; await api.remove(SPECS[tab].table, SPECS[tab].rows()[+b.dataset.del].id); await refresh(); draw(); return;
      }
      if ((b = hit("[data-done]"))) { b.disabled = true; await api.save("change_requests", { id: b.dataset.done, done: true }); await refresh(); page === "client" ? draw() : requestsPage(); return; }
      if ((b = hit("[data-key]"))) {
        // A new key cuts off the agent that uses the old one, so ask twice.
        if (b.dataset.sure !== "1") { b.dataset.sure = "1"; b.textContent = "Sure? Replaces the old key"; return; }
        const key = await api.newAgentKey(b.dataset.key);
        $("keytext").textContent = `PORTAL_URL=${api.config.url}\nPORTAL_PUBLISHABLE_KEY=${api.config.key}\nPORTAL_AGENT_KEY=${key}`;
        $("copykey").textContent = "Copy"; $("keydlg").showModal(); return;
      }
      if ((b = hit("tr[data-go]")) && !hit("a,button")) location.hash = b.dataset.go;
    } catch (err) { if (b) b.disabled = false; if ($("formerr")) say("formerr", err.message); else (root.insertAdjacentHTML("afterbegin", `<p class="err" role="alert">${esc(err.message)}</p>`)); }
  });
  $("copykey").onclick = async () => { try { await navigator.clipboard.writeText($("keytext").textContent); $("copykey").textContent = "Copied"; } catch (_) { $("copykey").textContent = "Select and copy"; } };

  // ---------- which page ----------
  const NAV = [["home", "Overview", "#admin"], ["clients", "Clients", "#admin/clients"], ["outreach", "Outreach", "#admin/outreach"], ["agents", "AI employees", "#admin/agents"], ["requests", "Requests", "#admin/requests"], ["billing", "Billing", "#admin/billing"]];
  function drawNav() {
    const n = { requests: openReqs().length, outreach: crm ? crm.due() : 0 };
    nav.innerHTML = NAV.map(([k, t, h]) => `<a href="${h}" class="${(page === "client" ? "clients" : page) === k ? "cur" : ""}">${t}${n[k] ? `<span class="navcount">${n[k]}</span>` : ""}</a>`).join("");
  }
  async function route(hash) {
    const [, where = "", t] = String(hash || "").replace(/^#/, "").split("/");
    const m = where.match(/^client-(.+)$/);
    if (/^(outreach|find|company-.+)$/.test(where)) {   // the outreach pages live in their own file
      page = "outreach"; clientId = null; data = null; drawNav(); window.scrollTo(0, 0);
      if (!crm) { root.innerHTML = `<p class="err">Outreach didn't load. Reload the page.</p>`; return; }
      return crm.route(where, t);
    }
    if (crm) crm.leave();
    const known = m && (m[1] === "new" || everyClient().some((c) => c.id === m[1]));
    page = known ? "client" : ["clients", "agents", "requests", "billing"].includes(where) ? where : "home";
    if (page !== "client") { clientId = null; data = null; }
    drawNav(); window.scrollTo(0, 0);
    if (page === "client") { try { await clientPage(m[1], t); } catch (err) { root.innerHTML = `<p class="err">Couldn't load this client: ${esc(err.message)}</p>`; } }
    else ({ home, clients: clientsPage, agents: agentsPage, requests: requestsPage, billing: billingPage })[page]();
  }
  // Outreach loads on the side, so a problem there never blocks the client pages.
  let crm = null;
  async function loadOutreach() {
    if (!window.PortalOutreach) {
      const css = document.createElement("link"); css.rel = "stylesheet"; css.href = "/portal/admin/crm.css"; document.head.appendChild(css);
      await new Promise((ok, no) => { const s = document.createElement("script"); s.src = "/portal/admin/crm.js"; s.onload = ok; s.onerror = no; document.body.appendChild(s); });
    }
    const c = crm || window.PortalOutreach.make({ api, root, drawNav: () => drawNav() });
    await c.load(); crm = c;
  }
  return { route, async load() {
    [all] = await Promise.all([loadAll(), loadOutreach().catch((err) => console.error("Outreach:", err))]);
    clientsChanged(everyClient()); drawNav();
  } };
} };
