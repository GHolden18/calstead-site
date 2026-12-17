// Calstead client portal: the client's pages.
(function () {
  const P = window.Portal, D = P.dates, esc = P.esc;
  const api = P.make("client");
  const $ = (id) => document.getElementById(id);
  let user = null, admin = false, clients = [], clientId = null, data = null;

  if (api.demo) {
    $("demoline").hidden = false;
    $("demoline").innerHTML = 'Demo with made-up data. Nothing here is real. <a href="/portal/admin/?demo">See the admin side</a>';
    $("email").value = "dana@ridgelinefab.example";
    $("loginnote").textContent = "No password. We email you a one-time link. In this demo, the button signs you straight in.";
  }

  // ---------- sign in ----------
  function showOnly(id) {
    ["login", "nolink"].forEach((x) => ($(x).hidden = x !== id));
    $("app").classList.toggle("on", id === "app");
  }
  $("signin").addEventListener("submit", async (e) => {
    e.preventDefault();
    $("loginerr").hidden = true; $("sendlink").disabled = true;
    try {
      const r = await api.signIn($("email").value.trim());
      if (r.instant) return start();
      $("sent").hidden = false;
    } catch (err) {
      $("loginerr").textContent = /rate/i.test(err.message) ? "Too many sign-in emails just now. Try again in a few minutes." : err.message;
      $("loginerr").hidden = false;
    } finally { $("sendlink").disabled = false; }
  });
  document.addEventListener("click", async (e) => {
    if (e.target.closest("[data-signout]")) { e.preventDefault(); await api.signOut(); location.hash = ""; location.reload(); }
    if (e.target.closest("[data-close]")) e.target.closest("dialog").close();
  });

  async function start() {
    user = await api.session();
    if (!user) { showOnly("login"); return; }
    [admin, clients] = await Promise.all([api.isAdmin(), api.clients()]);
    if (!clients.length) { $("nolinkemail").textContent = user.email; showOnly("nolink"); return; }
    let saved = null; try { saved = sessionStorage.getItem("portal.client"); } catch (_) {}
    clientId = (clients.find((c) => c.id === saved) || clients[0]).id;
    $("adminlink").hidden = !admin;
    if (clients.length > 1) {
      $("switchwrap").hidden = false;
      $("switch").innerHTML = clients.map((c) => `<option value="${esc(c.id)}">${esc(c.name)}</option>`).join("");
      $("switch").value = clientId;
    }
    showOnly("app");
    await loadClient();
  }
  $("switch").addEventListener("change", async (e) => {
    clientId = e.target.value; try { sessionStorage.setItem("portal.client", clientId); } catch (_) {}
    await loadClient();
  });

  async function loadClient() {
    $("loading").hidden = false;
    document.querySelectorAll(".view").forEach((v) => v.classList.remove("on"));
    try { data = await api.load(clientId); }
    catch (err) { $("loading").textContent = "Couldn't load your account: " + err.message; return; }
    $("loading").hidden = true;
    const me = data.members.find((m) => m.user_id === user.id) || {};
    $("whoclient").textContent = data.client.name;
    $("whoname").textContent = admin && !me.name ? "Calstead admin" : [me.name, me.title].filter(Boolean).join(" · ");
    route();
  }

  // ---------- numbers ----------
  const thisMonth = () => D.monthOf(D.today());
  const rowsFor = (month, agentId) => data.summaries.filter((r) => D.monthOf(r.day) === month && (!agentId || r.agent_id === agentId));
  const tot = (month, agentId) => P.totals(rowsFor(month, agentId), data.agents, data.client.hourly_value);
  const statusPill = (s) => ({ working: ["", "Working"], training: ["train", "In training"], paused: ["pause", "Paused"] }[s] || ["", s]);
  const pill = (s) => { const [c, t] = statusPill(s); return `<span class="pill ${c}"><i></i>${t}</span>`; };
  const cap = (t) => String(t).charAt(0).toUpperCase() + String(t).slice(1);
  const kpi = (b, span, em) => `<div class="kpi"><b>${b}</b><span>${span}</span>${em ? `<em>${em}</em>` : ""}</div>`;
  const privacy = (title, text) => `<div class="privacy"><b>●</b><p><b>${title}</b> ${text}</p></div>`;

  // ---------- views ----------
  function overview() {
    const m = thisMonth(), last = D.addMonths(m, -1);
    const t = tot(m), l = tot(last);
    const me = data.members.find((x) => x.user_id === user.id);
    const first = me && me.name ? me.name.split(" ")[0] : "";
    const h = new Date().getHours();
    const hi = (h < 12 ? "Good morning" : h < 18 ? "Good afternoon" : "Good evening") + (first ? ", " + first : "");
    const training = data.agents.filter((a) => a.status === "training").length;
    const latest = data.reports.find((r) => r.published);
    const cards = data.agents.map((a) => {
      const x = tot(m, a.id);
      return `<a class="agent" href="#agent-${esc(a.id)}">${pill(a.status)}<h3>${esc(a.name)}</h3><p>${esc(a.job)}</p><span class="where">${esc(a.runs_on)}</span>
        <div class="row3"><div><b>${P.fmt(x.hours)}</b><span>hours saved</span></div><div><b>${P.fmt(x.caught)}</b><span>caught</span></div><div><b>${P.fmt(x.done)}</b><span>${esc(a.unit)}</span></div></div></a>`;
    }).join("");
    $("v-overview").innerHTML = `
      <div class="head"><div><h1>${esc(hi)}</h1><p>Your AI employees have saved your team <b>${P.fmt(t.hours)} hours</b> so far in ${P.monthName(m, { month: "long" })}.</p></div>
      ${latest ? `<a class="btn ghost" href="#report-${latest.month.slice(0, 7)}">${P.monthName(latest.month, { month: "long" })} report</a>` : ""}</div>
      <div class="kpis">
        ${kpi(P.fmt(t.hours), "hours saved", "Last month: " + P.fmt(l.hours))}
        ${kpi(P.fmt(t.caught), "mistakes caught", "Last month: " + P.fmt(l.caught))}
        ${kpi("$" + P.fmt(t.value), "est. labor value", "at $" + P.fmt(data.client.hourly_value) + " an hour")}
        ${kpi(data.agents.length, data.agents.length === 1 ? "AI employee" : "AI employees", training ? training + " in training" : "")}
      </div>
      <h2 style="margin-bottom:14px">Your AI employees</h2>
      ${data.agents.length ? `<div class="agents">${cards}</div>` : `<p class="empty">Your first AI employee will show up here once its build starts.</p>`}
      ${privacy("Your data stays with you.", "Your AI employees run on accounts you own. This page only shows the summary counts they report, never your files, emails or drawings.")}`;
  }

  function weeks(agentId, n) {
    // Monday-start weeks, oldest first.
    const t = D.parse(D.today()); const back = (t.getDay() + 6) % 7;
    let start = D.addDays(D.today(), -back - 7 * (n - 1));
    const out = [];
    for (let i = 0; i < n; i++) {
      const end = D.addDays(start, 6);
      const done = data.summaries.filter((r) => r.agent_id === agentId && r.day >= start && r.day <= end).reduce((s, r) => s + r.done, 0);
      out.push({ label: D.parse(start).toLocaleString("en-US", { month: "short", day: "numeric" }), done });
      start = D.addDays(start, 7);
    }
    return out;
  }

  function agentView(a) {
    const m = thisMonth(), x = tot(m, a.id);
    const recent = data.summaries.filter((r) => r.agent_id === a.id && r.day >= D.addDays(D.today(), -30));
    const up = recent.filter((r) => r.uptime_pct != null);
    const uptime = up.length ? (up.reduce((s, r) => s + Number(r.uptime_pct), 0) / up.length).toFixed(1) + "%" : "–";
    const wk = weeks(a.id, 8), mx = Math.max(1, ...wk.map((w) => w.done));
    const types = Object.entries(x.byType).sort((p, q) => q[1] - p[1]);
    const acts = [
      ...data.summaries.filter((r) => r.agent_id === a.id).slice(-60).map((r) => ({ day: r.day, k: 0, text: `${cap(a.unit)}: ${P.fmt(r.done)}. ${r.caught ? P.fmt(r.caught) + " caught." : "Nothing to flag."}` })),
      ...data.notes.filter((n) => n.agent_id === a.id).map((n) => ({ day: n.day, k: 1, text: n.note })),
    ].sort((p, q) => (q.day > p.day ? 1 : q.day < p.day ? -1 : q.k - p.k)).slice(0, 10);
    const training = a.status === "training";
    $("v-agent").innerHTML = `<a class="back" href="#overview">← All AI employees</a>
      <div class="head"><div>${pill(a.status)}<h1 style="margin-top:14px">${esc(a.name)}</h1><p>${esc(a.job)}</p><p class="where" style="margin-top:6px">${esc(a.runs_on)}</p></div>
        <button class="ghost noprint" type="button" id="askbtn">Ask for a change</button></div>
      <div class="kpis">
        ${kpi(P.fmt(x.hours), "hours saved", "this month")}
        ${kpi(P.fmt(x.caught), "mistakes caught", "this month")}
        ${kpi(P.fmt(x.done), esc(a.unit), "this month")}
        ${training ? kpi(D.parse(a.started_on).toLocaleString("en-US", { month: "short", day: "numeric" }), "in training since", "") : kpi(uptime, "uptime", "last 30 days")}
      </div>
      <div class="grid2">
        <div class="panel" style="margin-top:0"><h2>Work by week</h2>
          <div class="bars">${wk.map((w) => `<div class="bar"><span>${esc(w.label)}</span><div><i style="width:${(w.done / mx) * 100}%"></i></div><b>${P.fmt(w.done)}</b></div>`).join("")}</div>
          <h2 style="margin-top:26px">What it caught this month</h2>
          ${types.length ? `<ul class="list">${types.map(([k, v]) => `<li><span>${esc(k)}</span><b>${P.fmt(v)}</b></li>`).join("")}</ul>` : `<p class="empty">${training ? "Nothing yet. It is still in training." : "Nothing flagged this month."}</p>`}
        </div>
        <div class="panel" style="margin-top:0"><h2>Recent activity</h2>
          ${acts.length ? `<ul class="list log">${acts.map((l) => `<li><time>${P.dayName(l.day)}${l.k ? " · Gabe" : ""}</time>${esc(l.text)}</li>`).join("")}</ul>` : `<p class="empty">No activity yet.</p>`}
        </div>
      </div>
      ${a.chat_url ? chatPanel(a) : ""}
      ${controls(a)}
      ${privacy("Counts only.", `Your AI employee sends Calstead a short summary each day, like "41 ${esc(a.unit)}, 27 caught". The work itself never leaves your accounts.`)}`;
    wireControls(a);
    if (a.chat_url) openChat(a);
    $("askbtn").onclick = () => { $("askerr").hidden = true; $("askbody").value = ""; $("ask").dataset.agent = a.id; $("ask").showModal(); };
  }

  // ---------- controls: pause/resume and the settings Gabe allows ----------
  const ago = (t) => {
    if (!t) return "";
    const m = Math.round((Date.now() - new Date(t).getTime()) / 60000);
    return m < 2 ? "just now" : m < 60 ? `${m} minutes ago` : m < 48 * 60 ? `${Math.round(m / 60)} hours ago` : `${Math.round(m / 1440)} days ago`;
  };
  const settingVal = (a, s) => (a.settings && s.key in a.settings ? a.settings[s.key] : s.default);
  function controls(a) {
    const spec = Array.isArray(a.settings_spec) ? a.settings_spec : [];
    const training = a.status === "training", paused = a.status === "paused";
    const seen = a.last_seen_at ? `It last checked in ${ago(a.last_seen_at)}.` : "";
    const pauseRow = training
      ? `<p class="note">You can pause it here once it finishes training.</p>`
      : `<div class="ctl pause-row"><div><b>${paused ? "Paused" : "Working"}</b><span>${paused
          ? `Paused${a.paused_by ? " by " + esc(a.paused_by) : ""}${a.paused_at ? " " + esc(ago(a.paused_at)) : ""}. It does nothing until you turn it back on.`
          : "Pausing stops it at its next check, usually within 15 minutes."}</span></div>
          <button type="button" id="pausebtn" class="${paused ? "" : "ghost"}">${paused ? "Turn back on" : "Pause"}</button></div>`;
    const rows = spec.map((s) => {
      const v = settingVal(a, s), id = "set-" + esc(s.key);
      const input = s.type === "bool"
        ? `<label class="switch-ctl"><input type="checkbox" id="${id}" data-set="${esc(s.key)}"${v ? " checked" : ""}><i></i></label>`
        : `<select id="${id}" data-set="${esc(s.key)}">${(s.options || []).map((o) => `<option${o === v ? " selected" : ""}>${esc(o)}</option>`).join("")}</select>`;
      return `<div class="ctl"><div><label for="${id}"><b>${esc(s.label)}</b></label>${s.help ? `<span>${esc(s.help)}</span>` : ""}</div>${input}</div>`;
    }).join("");
    return `<div class="panel noprint" id="controls"><h2>Controls</h2>${pauseRow}${rows}
      <p class="note" id="ctlmsg" style="margin-top:12px">${seen} Every change is logged on your Account page and Gabe sees it.</p></div>`;
  }
  function wireControls(a) {
    const msg = (t, bad) => { $("ctlmsg").textContent = t; $("ctlmsg").className = bad ? "err" : "note"; };
    const pb = $("pausebtn");
    if (pb) pb.onclick = async () => {
      pb.disabled = true;
      try {
        a.status = await api.setPaused(a.id, a.status !== "paused");
        a.paused_at = a.status === "paused" ? new Date().toISOString() : null;
        a.paused_by = a.status === "paused" ? user.email : null;
        data.requests = (await api.load(clientId)).requests;
        agentView(a);
        msg(a.status === "paused" ? "Paused. It stops at its next check." : "Turned back on. It starts again at its next check.");
      } catch (err) { pb.disabled = false; msg(err.message, true); }
    };
    document.querySelectorAll("#controls [data-set]").forEach((el) => {
      el.onchange = async () => {
        const key = el.dataset.set, value = el.type === "checkbox" ? el.checked : el.value;
        el.disabled = true;
        try {
          await api.setSetting(a.id, key, value);
          a.settings = { ...(a.settings || {}), [key]: value };
          data.requests = (await api.load(clientId)).requests;
          msg("Saved. It uses the new setting from its next check.");
        } catch (err) {
          const s = a.settings_spec.find((x) => x.key === key);
          if (el.type === "checkbox") el.checked = !!settingVal(a, s); else el.value = settingVal(a, s);
          msg(err.message, true);
        } finally { el.disabled = false; }
      };
    });
  }

  // ---------- chat: straight to the agent's own computer; Calstead stores nothing ----------
  function chatPanel(a) {
    return `<div class="panel noprint" id="chat"><div class="chathead"><h2>Chat with ${esc(a.name)}</h2><span class="pill" id="chatstate"><i></i>Connecting…</span></div>
      <div class="chatlog" id="chatlog" aria-live="polite"><p class="empty">Loading the conversation…</p></div>
      <form class="chatform" id="chatform"><textarea id="chatin" rows="2" maxlength="4000" placeholder="Message ${esc(a.name)}" disabled></textarea><button id="chatsend" disabled>Send</button></form>
      <p class="note" style="margin-top:10px">Messages go straight to ${esc(a.name)} on its own computer and are kept there, shared with your team. Calstead doesn't store them.</p></div>`;
  }
  const DEMO_CHAT = [
    { role: "person", who: "dana@ridgelinefab.example", text: "Anything important in the sales inbox this morning?" },
    { role: "agent", who: "The inbox sorter", text: "Two things. An RFQ from Northfield Ag was buried in a reply thread, so I labelled it as a new RFQ. And a supplier invoice went to Marco instead of accounts. Both are flagged in your inbox." },
  ];
  async function openChat(a) {
    const log = $("chatlog"), state = $("chatstate"), input = $("chatin"), send = $("chatsend");
    const setState = (cls, t) => { state.className = "pill " + cls; state.innerHTML = `<i></i>${esc(t)}`; };
    const when = (t) => (t ? new Date(t * 1000).toLocaleString("en-US", { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" }) : "");
    const draw = (msgs) => {
      log.innerHTML = msgs.length ? msgs.map((m) => `<div class="msg ${m.role === "agent" ? "them" : "me"}"><span>${esc(m.role === "agent" ? a.name : m.who === user.email ? "You" : m.who)}${m.at ? " · " + esc(when(m.at)) : ""}</span><p>${esc(m.text)}</p></div>`).join("")
        : `<p class="empty">No messages yet. Say hello.</p>`;
      log.scrollTop = log.scrollHeight;
    };
    let msgs = [];
    const key = "portal.chat." + a.id;
    const base = a.chat_url.replace(/\/$/, "");
    const call = async (path, opt = {}) => {
      let tok = null; try { tok = sessionStorage.getItem(key); } catch (_) {}
      const go = (t) => fetch(base + path, { ...opt, headers: { "Content-Type": "application/json", ...(t ? { Authorization: "Bearer " + t } : {}) } });
      let r = tok ? await go(tok) : null;
      if (!r || r.status === 401) {
        const ticket = await api.chatTicket(a.id);
        const s = await fetch(base + "/session", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ ticket }) });
        const sj = await s.json().catch(() => ({}));
        if (!s.ok) throw new Error(sj.error || "Couldn't sign in to the chat.");
        try { sessionStorage.setItem(key, sj.session); } catch (_) {}
        r = await go(sj.session);
      }
      const j = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(j.error || "Something went wrong.");
      return j;
    };
    const ready = () => { input.disabled = send.disabled = false; setState("", "Online"); };
    if (api.demoChat) { msgs = DEMO_CHAT.map((m, i) => ({ ...m, at: Math.floor(Date.now() / 1000) - 3600 + i * 40 })); draw(msgs); ready(); }
    else {
      try { msgs = (await call("/history")).messages || []; draw(msgs); ready(); }
      catch (err) { setState("pause", "Offline"); log.innerHTML = `<p class="empty">${esc(a.name)} isn't reachable right now. Its computer may be off or restarting. Try again in a few minutes.</p>`; return; }
    }
    $("chatform").onsubmit = async (e) => {
      e.preventDefault();
      const text = input.value.trim(); if (!text) return;
      input.value = ""; send.disabled = true;
      msgs.push({ role: "person", who: user.email, text, at: Math.floor(Date.now() / 1000) });
      msgs.push({ role: "agent", text: "…" }); draw(msgs);
      try {
        const r = api.demoChat ? { reply: "In this demo I can't really answer, but in the real portal I would reply here from my own computer." } : await call("/message", { method: "POST", body: JSON.stringify({ text }) });
        msgs[msgs.length - 1] = { role: "agent", text: r.reply, at: Math.floor(Date.now() / 1000) };
      } catch (err) { msgs.pop(); msgs.push({ role: "agent", text: "Not sent: " + err.message }); }
      draw(msgs); send.disabled = false; input.focus();
    };
    input.onkeydown = (e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); $("chatform").requestSubmit(); } };
  }

  $("askform").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      const r = await api.save("change_requests", { client_id: clientId, agent_id: $("ask").dataset.agent || null, body: $("askbody").value.trim() });
      data.requests.unshift(r);
      $("ask").close();
      const b = $("askbtn"); if (b) { b.textContent = "Request sent"; b.disabled = true; }
    } catch (err) { $("askerr").textContent = err.message; $("askerr").hidden = false; }
  });

  function reports() {
    const list = data.reports.filter((r) => r.published);
    $("v-reports").innerHTML = `<div class="head"><div><h1>Monthly reports</h1><p>One page a month: what each AI employee did, what it caught, and what we tuned.</p></div></div>
      <div class="panel">${list.length ? list.map((r) => `<div class="report"><div><h3>${P.monthName(r.month)}</h3><p>${esc(r.headline)}</p></div><a class="btn ghost" href="#report-${r.month.slice(0, 7)}">Open</a></div>`).join("")
        : `<p class="empty">Your first monthly report arrives after your first full month.</p>`}</div>`;
  }

  function report(month) {
    const r = data.reports.find((x) => x.month.slice(0, 7) === month && (x.published || admin));
    if (!r) { location.hash = "reports"; return; }
    const t = tot(month);
    const rows = data.agents.map((a) => ({ a, x: tot(month, a.id) })).filter((o) => o.x.done || o.x.caught);
    const types = Object.entries(t.byType).sort((p, q) => q[1] - p[1]).slice(0, 8);
    const notes = data.notes.filter((n) => D.monthOf(n.day) === month).sort((p, q) => (p.day > q.day ? 1 : -1));
    const name = (id) => (data.agents.find((a) => a.id === id) || {}).name || "";
    $("v-report").innerHTML = `<a class="back noprint" href="#reports">← All reports</a>
      <div class="head rep"><div><p class="note">${esc(data.client.name)} · Calstead Studios</p><h1 style="margin-top:8px">${P.monthName(month)} report</h1><p>${esc(r.headline)}</p></div>
        <button class="ghost noprint" type="button" onclick="window.print()">Save as PDF</button></div>
      <div class="kpis">
        ${kpi(P.fmt(t.hours), "hours saved", "")}${kpi(P.fmt(t.caught), "mistakes caught", "")}
        ${kpi("$" + P.fmt(t.value), "est. labor value", "")}${kpi(P.fmt(t.done), "tasks done", "")}
      </div>
      <div class="panel rep" style="margin-top:0"><h2 style="margin-top:0">By AI employee</h2>
        <table class="stack"><thead><tr><th>AI employee</th><th>Done</th><th>Caught</th><th>Hours saved</th></tr></thead><tbody>
        ${rows.map(({ a, x }) => `<tr><td class="n">${esc(a.name)}</td><td>${P.fmt(x.done)} ${esc(a.unit)}</td><td>${P.fmt(x.caught)}</td><td>${P.fmt(x.hours, 1)}</td></tr>`).join("") || `<tr><td colspan="4" class="empty">No work recorded this month.</td></tr>`}
        </tbody></table>
        ${types.length ? `<h2>Top catches</h2><ul class="list">${types.map(([k, v]) => `<li><span>${esc(k)}</span><b>${P.fmt(v)}</b></li>`).join("")}</ul>` : ""}
        ${r.notes ? `<h2>Notes from Gabe</h2><pre>${esc(r.notes)}</pre>` : ""}
        ${notes.length ? `<h2>Changes this month</h2><ul class="list log">${notes.map((n) => `<li><time>${D.parse(n.day).toLocaleString("en-US", { month: "short", day: "numeric" })} · ${esc(name(n.agent_id))}</time>${esc(n.note)}</li>`).join("")}</ul>` : ""}
        <p class="note" style="margin-top:22px">Hours saved = tasks done × the minutes per task we agreed at kickoff. Counts come from each AI employee's daily summary.</p>
      </div>`;
  }

  function billing() {
    const open = data.invoices.filter((i) => i.status === "open").sort((p, q) => ((p.due_date || "") > (q.due_date || "") ? 1 : -1));
    const due = open[0];
    const dueLbl = (d) => (d ? D.parse(d).toLocaleString("en-US", { month: "short", day: "numeric", year: "numeric" }) : "");
    const tag = (i) => i.status === "paid" ? '<span class="tag">Paid</span>' : i.status === "open" ? `<span class="tag due">Due ${esc(dueLbl(i.due_date))}</span>` : `<span class="tag due">${esc(i.status)}</span>`;
    const act = (i) => i.status === "open" && i.hosted_url ? `<button data-pay="${esc(i.hosted_url)}">Pay</button>` : i.pdf_url ? `<a class="btn ghost" href="${esc(i.pdf_url)}" data-receipt target="_blank" rel="noopener" style="padding:8px 16px;min-height:40px">Receipt</a>` : "";
    $("v-billing").innerHTML = `<div class="head"><div><h1>Billing</h1><p>Your monthly Calstead fee. AI and computer usage is billed to you directly by each vendor.</p></div></div>
      ${due ? `<div class="due-card"><div><span>Due ${esc(dueLbl(due.due_date))}</span><b>${P.money(due.amount_cents)}</b><span class="note" style="color:var(--lav)">Invoice ${esc(due.number)} · ${esc(due.description)}${due.period ? ", " + esc(due.period) : ""}</span></div>
        ${due.hosted_url ? `<button data-pay="${esc(due.hosted_url)}">Pay invoice</button>` : `<span class="note" style="color:var(--lav)">Payment details are on the emailed invoice.</span>`}</div>`
        : `<div class="due-card"><div><span>Nothing due</span><b>$0.00</b><span class="note" style="color:var(--lav)">You're all paid up.</span></div></div>`}
      <div class="panel"><h2>Invoices</h2>
        ${data.invoices.length ? `<table class="stack"><thead><tr><th>Invoice</th><th>Period</th><th>Amount</th><th>Status</th><th></th></tr></thead><tbody>
        ${data.invoices.map((i) => `<tr><td class="n">${esc(i.number)}</td><td>${esc(i.period)}</td><td class="n">${P.money(i.amount_cents)}${i.amount_cents === 0 ? ' <span class="note">free month</span>' : ""}</td><td>${tag(i)}</td><td>${act(i)}</td></tr>`).join("")}
        </tbody></table>` : `<p class="empty">No invoices yet.</p>`}
      </div>
      ${data.vendors.length ? `<div class="panel"><h2>Billed to you directly</h2><p class="note" style="margin-bottom:14px">Usage on your own accounts, so you always see the real cost.</p>
        <div class="vendors">${data.vendors.map((v) => `<div class="vendor"><b>${esc(v.vendor)}</b><span>${esc(v.amount)}</span><br><span class="note">${esc(v.billed_by)}</span></div>`).join("")}</div></div>` : ""}
      <div class="panel"><h2>How you pay</h2>
        ${data.canPay ? `<p style="color:var(--soft)">Bank account (ACH) or card. Payments go through Stripe; Calstead never sees your full card or bank number.</p>
          <p style="margin-top:14px"><button class="ghost" type="button" id="paymethod">Change how you pay</button></p><p class="err" id="payerr" hidden></p>`
        : `<p style="color:var(--soft)">Only the people who can pay for this account can change how it pays. Ask your account owner.</p>`}
      </div>`;
    const pm = $("paymethod");
    if (pm) pm.onclick = async () => {
      pm.disabled = true;
      try { const r = await api.billingPortal(clientId); if (r.demo) $("demopay").showModal(); else location.href = r.url; }
      catch (err) { $("payerr").textContent = err.message; $("payerr").hidden = false; }
      finally { pm.disabled = false; }
    };
  }
  document.addEventListener("click", (e) => {
    const b = e.target.closest("[data-pay]");
    if (b) { const u = b.dataset.pay; if (u.startsWith("#demo")) $("demopay").showModal(); else window.open(u, "_blank", "noopener"); }
    const r = e.target.closest("[data-receipt]");
    if (r && r.getAttribute("href").startsWith("#demo")) { e.preventDefault(); $("demopay").showModal(); }
  });

  function account() {
    const name = (id) => (data.agents.find((a) => a.id === id) || {}).name || "General";
    $("v-account").innerHTML = `<div class="head"><div><h1>Account</h1><p>Who at ${esc(data.client.name)} can sign in, and how to reach us.</p></div></div>
      <div class="panel"><h2>People</h2><ul class="list">
        ${data.members.map((m) => `<li><b>${esc(m.name || m.email)}</b><span>${esc([m.title, m.can_pay ? "can pay invoices" : "reports only"].filter(Boolean).join(" · "))}</span></li>`).join("")}
      </ul><p class="note" style="margin-top:12px">To add or remove someone, email Gabe.</p></div>
      <div class="panel"><h2>Your requests</h2>
        ${data.requests.length ? data.requests.slice(0, 10).map((q) => `<div class="req"><time>${esc(new Date(q.created_at).toLocaleString("en-US", { month: "short", day: "numeric" }))} · ${esc(name(q.agent_id))} · ${q.done ? "Done" : "Open"}</time>${esc(q.body)}</div>`).join("") : `<p class="empty">No requests yet. Use "Ask for a change" on any AI employee.</p>`}
      </div>
      <div class="panel"><h2>Need something else?</h2><p style="color:var(--soft)">Ask for a new task, a rule change, or a pause. A person answers every email, usually the same day.</p>
        <p style="margin-top:14px"><a class="btn" href="mailto:founder@calsteadstudios.com?subject=${encodeURIComponent(data.client.name + " portal")}">Email Gabe</a></p><p class="note" style="margin-top:10px">founder@calsteadstudios.com</p></div>`;
  }

  function route() {
    if (!data) return;
    const h = location.hash.slice(1) || "overview";
    let v = "overview";
    const agent = h.startsWith("agent-") && data.agents.find((a) => "agent-" + a.id === h);
    if (agent) { v = "agent"; agentView(agent); }
    else if (/^report-\d{4}-\d{2}$/.test(h)) { v = "report"; report(h.slice(7)); }
    else if (["reports", "billing", "account"].includes(h)) { v = h; ({ reports, billing, account })[h](); }
    else overview();
    document.querySelectorAll(".view").forEach((s) => s.classList.toggle("on", s.id === "v-" + v));
    const nav = v === "agent" ? "overview" : v === "report" ? "reports" : v;
    document.querySelectorAll("aside a[data-v]").forEach((l) => l.classList.toggle("cur", l.dataset.v === nav));
    window.scrollTo(0, 0);
  }
  window.addEventListener("hashchange", route);

  start().catch((err) => { showOnly("login"); $("loginerr").textContent = err.message; $("loginerr").hidden = false; });
})();
