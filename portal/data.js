// Calstead client portal: data layer. One interface, two backends:
// Supabase (live) and Demo (made-up data kept in this browser tab).
(function () {
  const cfg = window.PORTAL_CONFIG || {};
  const params = new URLSearchParams(location.search);
  const DEMO = params.has("demo") || !cfg.supabaseUrl || !cfg.supabaseKey;

  // ---- dates (local, as YYYY-MM-DD strings) ----
  const pad = (n) => String(n).padStart(2, "0");
  const iso = (d) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
  const parse = (s) => { const [y, m, d] = s.split("-").map(Number); return new Date(y, m - 1, d); };
  const today = () => iso(new Date());
  const addDays = (s, n) => { const d = parse(s); d.setDate(d.getDate() + n); return iso(d); };
  const monthOf = (s) => s.slice(0, 7);
  const addMonths = (m, n) => { const [y, mo] = m.split("-").map(Number); const d = new Date(y, mo - 1 + n, 1); return iso(d).slice(0, 7); };

  // ---- demo data ----
  function rng(seed) { let s = seed >>> 0; return () => ((s = (s * 1664525 + 1013904223) >>> 0) / 4294967296); }
  // Made-up daily counts for agents that carry a rate: [tasks a day, share that needs a person].
  function sampleWork(agents) {
    const t = today(), out = [];
    agents.forEach((a, i) => {
      const r = rng(17 + i * 101);
      for (let d = a.started_on; d <= t; d = addDays(d, 1)) {
        const wd = parse(d).getDay();
        if (wd === 0 || wd === 6) continue;
        const ramp = Math.min(1, 0.45 + 0.55 * ((parse(d) - parse(a.started_on)) / 864e5) / 30);
        const done = Math.max(0, Math.round(a.rate[0] * ramp * (0.6 + r() * 0.8)));
        let caught = 0; const by = {};
        for (let k = 0; k < done; k++) if (r() < a.rate[1]) {
          const ty = a.catch_types[Math.floor(Math.pow(r(), 1.6) * a.catch_types.length)];
          if (ty) { by[ty] = (by[ty] || 0) + 1; caught++; }
        }
        out.push({ agent_id: a.id, client_id: a.client_id, day: d, done, caught, caught_by_type: by, uptime_pct: 99 + Math.round(r() * 10) / 10, source: "agent" });
      }
    });
    return out;
  }
  // A demo portal's numbers are made up here, in the browser, so none are ever stored as if they were real.
  function fillDemo(d) {
    if (!window.DemoPortal || !window.DemoPortal.is(d.client)) return d;
    const work = d.agents.filter((a) => a.settings && Array.isArray(a.settings.rate)).map((a) => ({ ...a, rate: a.settings.rate }));
    const month = addMonths(monthOf(today()), -1);
    d.summaries = sampleWork(work);
    d.client.theme = (d.agents.map((a) => a.settings && a.settings.theme).filter(Boolean))[0];
    if (work.some((a) => monthOf(a.started_on) <= month) && !d.reports.length)
      d.reports = [{ id: "sample", client_id: d.client.id, month: month + "-01", headline: "Sample report with made-up numbers.", notes: "This is where Gabe writes what changed this month and what comes next.", published: true }];
    return d;
  }
  function makeDemo() {
    const t = today();
    const C1 = "c-ridgeline", C2 = "c-lakeside";
    const clients = [
      { id: C1, name: "Ridgeline Fabrication", hourly_value: 50, stripe_customer_id: "cus_demo1" },
      { id: C2, name: "Lakeside Family Dental", hourly_value: 45, stripe_customer_id: null },
    ];
    const members = [
      { id: "m1", client_id: C1, email: "dana@ridgelinefab.example", name: "Dana Ruiz", title: "Owner", can_pay: true, role: "admin", user_id: "u-dana" },
      { id: "m2", client_id: C1, email: "marco@ridgelinefab.example", name: "Marco Felt", title: "Estimator", can_pay: false, role: "member", user_id: null },
      { id: "m3", client_id: C2, email: "office@lakesidedental.example", name: "Priya Shah", title: "Office manager", can_pay: true, role: "admin", user_id: null },
    ];
    const agents = [
      { id: "a-quote", client_id: C1, name: "The drawing reader", job: "Reads customer drawings and gets each quote ready: materials, shop steps, and the questions to ask.", runs_on: "Runs on your own cloud computer", status: "working", unit: "quotes", minutes_per_task: 50, catch_types: ["Missing hole dimensions", "Material grade missing", "Finish not specified", "Tolerance conflict", "Quantity mismatch"], started_on: addDays(t, -100), settings: { app: "reader" }, sort: 1, rate: [1.6, 0.7] },
      { id: "a-inbox", client_id: C1, name: "The inbox sorter", job: "Sorts the sales inbox every 15 minutes and labels new RFQs, orders and invoices.", runs_on: "Runs on your own cloud computer", status: "working", unit: "emails sorted", minutes_per_task: 1, catch_types: ["RFQ buried in a reply", "Invoice sent to the wrong person", "Order change after confirmation"], started_on: addDays(t, -58), sort: 2, rate: [52, 0.012],
        settings_spec: [{ key: "draft_replies", label: "Draft replies for you to approve", type: "bool", default: true }, { key: "label_newsletters", label: "Label newsletters and promotions", type: "bool", default: true }, { key: "label_notifications", label: "Label automatic notices", type: "bool", default: true }, { key: "urgent_after", label: "Flag unanswered customer emails after", type: "choice", options: ["4 hours", "1 day", "2 days"], default: "1 day" }],
        settings: {}, last_seen_at: new Date(Date.now() - 6 * 60000).toISOString(), chat_url: "https://demo.invalid", waiting_count: 2 },
      { id: "a-follow", client_id: C1, name: "The follow-up writer", job: "Drafts a polite follow-up for every quote with no answer after 7 days. You approve each one.", runs_on: "Runs on your own cloud computer", status: "training", unit: "drafts", minutes_per_task: 6, catch_types: [], started_on: addDays(t, -6), sort: 4, rate: [3, 0] },
      { id: "a-plan", client_id: C1, name: "The parts planner", job: "Reads vendor emails and keeps the build plan current. You accept each change.", runs_on: "Runs on your own cloud computer", status: "working", unit: "vendor emails", minutes_per_task: 8, catch_types: ["Late delivery", "Short shipment"], started_on: addDays(t, -20), sort: 3, rate: [4, 0.2], settings: { app: "planner" } },
      { id: "a-recall", client_id: C2, name: "The recall caller list", job: "Builds each morning's list of patients due for a cleaning, from the schedule export.", runs_on: "Runs on your own cloud computer", status: "working", unit: "patients listed", minutes_per_task: 2, catch_types: ["Duplicate patient", "Missing phone number"], started_on: addDays(t, -40), sort: 1, rate: [18, 0.05] },
    ];
    const summaries = sampleWork(agents);
    const notes = [
      { id: "n1", agent_id: "a-quote", client_id: C1, day: addDays(t, -3), note: "Gabe updated its finish prices, at your request." },
      { id: "n2", agent_id: "a-quote", client_id: C1, day: addDays(t, -40), note: "Learned your saw's size limits, so it flags oversize cuts." },
      { id: "n3", agent_id: "a-inbox", client_id: C1, day: addDays(t, -2), note: "Tuned the rule for supplier quotes." },
      { id: "n4", agent_id: "a-follow", client_id: C1, day: addDays(t, -6), note: "First build started. Every draft waits for your OK." },
    ];
    const lastM = addMonths(monthOf(t), -1), prevM = addMonths(monthOf(t), -2), prev2 = addMonths(monthOf(t), -3);
    const reports = [
      { id: "r1", client_id: C1, month: lastM + "-01", headline: "Busiest month yet. Both AI employees ran every workday.", notes: "The drawing reader now flags oversize cuts.\nThe inbox sorter keeps finding RFQs buried in reply threads.\nNext month: start the follow-up writer.", published: true },
      { id: "r2", client_id: C1, month: prevM + "-01", headline: "The inbox sorter went live.", notes: "Added your powder coat price sheet.\nThe inbox sorter started labelling RFQs, orders and invoices.", published: true },
      { id: "r3", client_id: C1, month: prev2 + "-01", headline: "First month. The drawing reader went live.", notes: "Trained on 30 past quotes before going live.", published: true },
    ];
    const lbl = (m) => parse(m + "-01").toLocaleString("en-US", { month: "long", year: "numeric" });
    const nextM = addMonths(monthOf(t), 1);
    const invoices = [
      { id: "i4", client_id: C1, number: "CS-0004", period: lbl(nextM), description: "Managed AI employees", amount_cents: 150000, status: "open", due_date: nextM + "-01", paid_at: null, hosted_url: "#demo-pay", pdf_url: null },
      { id: "i3", client_id: C1, number: "CS-0003", period: lbl(monthOf(t)), description: "Managed AI employees", amount_cents: 150000, status: "paid", due_date: monthOf(t) + "-01", paid_at: monthOf(t) + "-01", hosted_url: null, pdf_url: "#demo-receipt" },
      { id: "i2", client_id: C1, number: "CS-0002", period: lbl(lastM), description: "Founding client, free month", amount_cents: 0, status: "paid", due_date: lastM + "-01", paid_at: lastM + "-01", hosted_url: null, pdf_url: "#demo-receipt" },
      { id: "i1", client_id: C1, number: "CS-0001", period: lbl(prevM), description: "Founding client, free month", amount_cents: 0, status: "paid", due_date: prevM + "-01", paid_at: prevM + "-01", hosted_url: null, pdf_url: "#demo-receipt" },
    ];
    const vendor_costs = [
      { id: "v2", client_id: C1, vendor: "Orgo cloud computer", amount: "$29 a month", billed_by: "Billed by Orgo", sort: 2 },
      { id: "v3", client_id: C1, vendor: "Claude (AI model)", amount: "About $14 last month", billed_by: "Billed by Anthropic", sort: 3 },
    ];
    const change_requests = [
      { id: "q1", client_id: C1, agent_id: "a-quote", user_id: "u-dana", body: "Can it also flag drawings with no revision letter?", done: false, created_at: addDays(t, -1) + "T15:20:00" },
    ];
    agents.forEach((a) => delete a.rate);
    return { clients, members, agents, daily_summaries: summaries, agent_notes: notes, reports, invoices, vendor_costs, change_requests, admins: [] };
  }

  // ---- Demo backend ----
  function demoBackend(role) {
    const db = makeDemo();
    let user = null;
    const uid = () => Math.random().toString(36).slice(2, 10);
    return {
      demo: true,
      async session() { return user; },
      async signIn(email) {
        user = role === "admin"
          ? { id: "u-gabe", email: "founder@calsteadstudios.com" }
          : { id: "u-dana", email: email || "dana@ridgelinefab.example" };
        return { instant: true };
      },
      async signOut() { user = null; },
      async isAdmin() { return !!user && user.id === "u-gabe"; },
      async clients() {
        if (!user) return [];
        if (user.id === "u-gabe") return db.clients.slice();
        const ids = db.members.filter((m) => m.user_id === user.id).map((m) => m.client_id);
        return db.clients.filter((c) => ids.includes(c.id));
      },
      async load(clientId) {
        const f = (t) => db[t].filter((r) => r.client_id === clientId);
        const admin = user && user.id === "u-gabe";
        return {
          client: db.clients.find((c) => c.id === clientId),
          members: f("members"), agents: f("agents").sort((a, b) => a.sort - b.sort),
          summaries: f("daily_summaries"), notes: f("agent_notes"),
          reports: f("reports").filter((r) => admin || r.published),
          invoices: f("invoices"), vendors: f("vendor_costs").sort((a, b) => a.sort - b.sort),
          requests: f("change_requests"),
          canPay: admin || db.members.some((m) => m.client_id === clientId && m.user_id === user.id && m.can_pay),
        };
      },
      // Calstead's admin view: every client at once.
      async loadAll() {
        if (!user || user.id !== "u-gabe") throw new Error("not allowed");
        return { clients: db.clients.slice(), members: db.members.slice(), agents: db.agents.slice(), summaries: db.daily_summaries.slice(), requests: db.change_requests.slice(), invoices: db.invoices.slice() };
      },
      async teamSave(clientId, p) {
        const email = String(p.email || "").trim().toLowerCase(), old = db.members.find((m) => m.client_id === clientId && m.email === email);
        if (!/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(email)) throw new Error("That email address doesn't look right.");
        if (old && old.role === "admin" && p.role !== "admin" && !db.members.some((m) => m.client_id === clientId && m.role === "admin" && m !== old)) throw new Error("A company needs at least one admin. Make someone else an admin first.");
        const row = { name: p.name || null, title: p.title || null, role: p.role || "member", can_pay: !!p.can_pay };
        if (old) Object.assign(old, row); else db.members.push({ id: uid(), client_id: clientId, email, user_id: null, ...row });
        db.change_requests.unshift({ id: uid(), client_id: clientId, agent_id: null, user_id: user.id, body: old ? `Updated ${email}.` : `Added ${email} to the team as ${row.role}.`, done: true, created_at: new Date().toISOString() });
      },
      async teamRemove(id) {
        const m = db.members.find((x) => x.id === id);
        if (m.role === "admin" && !db.members.some((x) => x.client_id === m.client_id && x.role === "admin" && x !== m)) throw new Error("A company needs at least one admin. Make someone else an admin first.");
        db.members.splice(db.members.indexOf(m), 1);
        db.change_requests.unshift({ id: uid(), client_id: m.client_id, agent_id: null, user_id: user.id, body: `Removed ${m.email} from the team.`, done: true, created_at: new Date().toISOString() });
      },
      async save(table, row) {
        const list = db[table];
        if (table === "daily_summaries") {
          const i = list.findIndex((r) => r.agent_id === row.agent_id && r.day === row.day);
          const a = db.agents.find((x) => x.id === row.agent_id); row.client_id = a.client_id;
          if (i >= 0) list[i] = { ...list[i], ...row }; else list.push(row);
          return row;
        }
        if (table === "agent_notes") row.client_id = db.agents.find((x) => x.id === row.agent_id).client_id;
        if (table === "members") row.email = String(row.email || "").trim().toLowerCase();
        if (row.id) { const i = list.findIndex((r) => r.id === row.id); if (i >= 0) { list[i] = { ...list[i], ...row }; return list[i]; } }
        const r = { ...row, id: row.id || uid() };
        if (table === "change_requests") { r.user_id = user.id; r.created_at = new Date().toISOString(); r.done = false; }
        list.push(r); return r;
      },
      async remove(table, id) { const l = db[table]; const i = l.findIndex((r) => r.id === id); if (i >= 0) l.splice(i, 1); },
      async newAgentKey() { return "cak_demo_" + uid() + uid() + uid(); },
      async setPaused(agentId, paused) {
        const a = db.agents.find((x) => x.id === agentId);
        if (a.status === "training" && user.id !== "u-gabe") throw new Error("It is still in training. Ask Gabe to pause it.");
        a.status = paused ? "paused" : "working"; a.paused_at = paused ? new Date().toISOString() : null; a.paused_by = paused ? user.email : null;
        db.change_requests.unshift({ id: uid(), client_id: a.client_id, agent_id: a.id, user_id: user.id, body: paused ? "Paused it from the portal." : "Turned it back on from the portal.", done: true, created_at: new Date().toISOString() });
        return a.status;
      },
      async chatTicket() { return "cct_demo"; },
      demoChat: true,
      async setSetting(agentId, key, value) {
        const a = db.agents.find((x) => x.id === agentId), s = (a.settings_spec || []).find((x) => x.key === key);
        if (!s) throw new Error("That setting is not available.");
        a.settings = { ...(a.settings || {}), [key]: value };
        db.change_requests.unshift({ id: uid(), client_id: a.client_id, agent_id: a.id, user_id: user.id, body: `Set "${s.label}" to ${s.type === "bool" ? (value ? "on" : "off") : value} from the portal.`, done: true, created_at: new Date().toISOString() });
        return a.settings;
      },
      async billingPortal() { return { demo: true }; },
      config: { url: "https://your-project.supabase.co", key: "sb_publishable_demo" },
    };
  }

  // ---- Supabase backend ----
  function supabaseBackend() {
    const sb = window.supabase.createClient(cfg.supabaseUrl, cfg.supabaseKey, {
      auth: { persistSession: true, detectSessionInUrl: true, flowType: "pkce" },
    });
    const ok = ({ data, error }) => { if (error) throw new Error(error.message); return data; };
    const fnUrl = (cfg.functionsUrl || cfg.supabaseUrl.replace(/\/$/, "") + "/functions/v1");
    return {
      demo: false, sb,
      async session() { const { data } = await sb.auth.getSession(); return data.session ? data.session.user : null; },
      async signIn(email, redirectTo) {
        ok(await sb.auth.signInWithOtp({ email, options: { emailRedirectTo: redirectTo || location.origin + location.pathname } }));
        return { instant: false };
      },
      // The code typed in from the email, or the one-time key in the email's button.
      async useCode(email, token) { ok(await sb.auth.verifyOtp({ email, token, type: "email" })); },
      async useLink(token_hash) { ok(await sb.auth.verifyOtp({ token_hash, type: "email" })); },
      async signOut() { await sb.auth.signOut(); },
      async isAdmin() { return !!ok(await sb.rpc("am_admin")); },
      async clients() { return ok(await sb.from("clients").select("*").order("name")); },
      async load(clientId) {
        const since = addDays(today(), -400);
        const q = (t, sel = "*") => sb.from(t).select(sel).eq("client_id", clientId);
        const [client, members, agents, summaries, notes, reports, invoices, vendors, requests, canPay] = await Promise.all([
          sb.from("clients").select("*").eq("id", clientId).single(),
          q("members").order("name"), q("agents").order("sort"),
          q("daily_summaries").gte("day", since).order("day").limit(20000),
          q("agent_notes").order("day", { ascending: false }).limit(200),
          q("reports").order("month", { ascending: false }),
          q("invoices").order("created_at", { ascending: false }),
          q("vendor_costs").order("sort"),
          q("change_requests").order("created_at", { ascending: false }).limit(100),
          sb.rpc("can_pay_for", { p_client: clientId }),
        ]).then((rs) => rs.map(ok));
        return fillDemo({ client, members, agents, summaries, notes, reports, invoices, vendors, requests, canPay: !!canPay });
      },
      // Calstead's admin view: every client at once. The database only returns it all to a Calstead admin.
      async loadAll() {
        const since = addMonths(monthOf(today()), -1) + "-01", all = (t) => sb.from(t).select("*");
        const [clients, members, agents, summaries, requests, invoices] = (await Promise.all([
          all("clients").order("name"), all("members").order("name"), all("agents").order("sort"),
          all("daily_summaries").gte("day", since).order("day").limit(20000),
          all("change_requests").order("created_at", { ascending: false }).limit(300),
          all("invoices").order("due_date", { ascending: false }).limit(1000),
        ])).map(ok);
        return { clients, members, agents, summaries, requests, invoices };
      },
      async teamSave(clientId, p) {
        return ok(await sb.rpc("team_save", { p_client: clientId, p_email: p.email, p_name: p.name || null, p_title: p.title || null, p_role: p.role || "member", p_can_pay: !!p.can_pay }));
      },
      async teamRemove(id) { ok(await sb.rpc("team_remove", { p_member: id })); },
      async save(table, row) {
        const r = { ...row };
        if (table === "daily_summaries") return ok(await sb.from(table).upsert(r, { onConflict: "agent_id,day" }).select().single());
        if (table === "change_requests") delete r.user_id;
        if (!r.id) { delete r.id; return ok(await sb.from(table).insert(r).select().single()); }
        const id = r.id; delete r.id;
        return ok(await sb.from(table).update(r).eq("id", id).select().single());
      },
      async remove(table, id) { ok(await sb.from(table).delete().eq("id", id)); },
      async newAgentKey(agentId) { return ok(await sb.rpc("new_agent_key", { p_agent: agentId })); },
      async chatTicket(agentId) { return ok(await sb.rpc("new_chat_ticket", { p_agent: agentId })); },
      async setPaused(agentId, paused) { return ok(await sb.rpc("set_agent_paused", { p_agent: agentId, p_paused: paused })); },
      async setSetting(agentId, key, value) { return ok(await sb.rpc("set_agent_setting", { p_agent: agentId, p_key: key, p_value: value })); },
      async billingPortal(clientId) {
        const { data } = await sb.auth.getSession();
        const r = await fetch(fnUrl + "/billing-portal", {
          method: "POST",
          headers: { "Content-Type": "application/json", apikey: cfg.supabaseKey, Authorization: "Bearer " + data.session.access_token },
          body: JSON.stringify({ client_id: clientId }),
        });
        const j = await r.json().catch(() => ({}));
        if (!r.ok) throw new Error(j.error || "Could not open billing.");
        return j;
      },
      config: { url: cfg.supabaseUrl, key: cfg.supabaseKey },
    };
  }

  // ---- numbers ----
  function totals(rows, agents, hourly) {
    const by = {}; let done = 0, caught = 0, minutes = 0;
    const mins = Object.fromEntries(agents.map((a) => [a.id, Number(a.minutes_per_task) || 0]));
    rows.forEach((r) => {
      done += r.done; caught += r.caught; minutes += r.done * (mins[r.agent_id] || 0);
      Object.entries(r.caught_by_type || {}).forEach(([k, v]) => (by[k] = (by[k] || 0) + v));
    });
    const hours = minutes / 60;
    return { done, caught, hours, value: hours * (Number(hourly) || 0), byType: by };
  }

  window.Portal = {
    DEMO,
    make: (role) => (DEMO ? demoBackend(role) : supabaseBackend()),
    dates: { iso, parse, today, addDays, monthOf, addMonths },
    totals,
    esc: (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c])),
    money: (c) => "$" + (c / 100).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 }),
    monthName: (m, opt = { month: "long", year: "numeric" }) => parse(m.slice(0, 7) + "-01").toLocaleString("en-US", opt),
    dayName: (d) => {
      const t = today();
      if (d === t) return "Today"; if (d === addDays(t, -1)) return "Yesterday";
      return parse(d).toLocaleString("en-US", { month: "short", day: "numeric" });
    },
    fmt: (n, dp = 0) => Number(n).toLocaleString("en-US", { maximumFractionDigits: dp, minimumFractionDigits: 0 }),
  };
})();
