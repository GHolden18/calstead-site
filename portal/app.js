// Calstead client portal: the client's pages.
(function () {
  const P = window.Portal, D = P.dates, esc = P.esc;
  const api = P.make(new URLSearchParams(location.search).get("demo") === "admin" ? "admin" : "client");
  const ADMIN = "calstead-admin";   // the switcher's value for Calstead's own view
  const $ = (id) => document.getElementById(id);
  const isDemo = (c) => window.DemoPortal.is(c);
  // /portal/?view=<client id> opens straight into that client's portal, after sign-in if needed.
  const wanted = new URLSearchParams(location.search).get("view");
  if (wanted) {
    try { sessionStorage.setItem("portal.client", wanted); } catch (_) {}
    history.replaceState(null, "", location.pathname + location.hash);
  }
  let user = null, admin = false, clients = [], clientId = null, data = null;

  if (api.demo) {
    $("demoline").hidden = false;
    const other = new URLSearchParams(location.search).get("demo") === "admin" ? ["/portal/?demo", "See a client's view"] : ["/portal/?demo=admin", "See Calstead's admin view"];
    $("demoline").innerHTML = `Demo with made-up data. Nothing here is real. <a href="${other[0]}">${other[1]}</a>`;
    $("email").value = "dana@ridgelinefab.example";
    $("loginnote").textContent = "No password. We email you a one-time code. In this demo, the button signs you straight in.";
  }

  // ---------- sign in ----------
  function showOnly(id) {
    ["login", "nolink"].forEach((x) => ($(x).hidden = x !== id));
    $("app").classList.toggle("on", id === "app");
  }
  // Three steps share the sign-in page: ask for a code, type it in, or finish from the email's button.
  let codeEmail = "", linkKey = "";
  function signinStep(id) { ["signin", "codeform", "linkform"].forEach((x) => ($(x).hidden = x !== id)); }
  function say(id, text) { $(id).textContent = text || ""; $(id).hidden = !text; }
  const wait = (m) => (/after (\d+) second/i.exec(m) || [])[1];
  const sendError = (m) => wait(m) ? `Please wait ${wait(m)} seconds, then ask for a new code.`
    : /rate/i.test(m) ? "Too many sign-in emails just now. Try again in a few minutes." : m;
  const codeError = (m) => /expired|invalid|not found/i.test(m) ? "That code didn't work. Check it, or send a new one. Only the newest code works." : /rate/i.test(m) ? "Too many tries just now. Wait a few minutes, then try again." : m;
  // Only people on a team can get a login (the only_invited hook in the database refuses everyone else).
  // The page answers the same way for every email, so it doesn't tell a stranger who our clients are.
  // That covers the "wait N seconds" reply too, which only an email that is set up can get.
  const notSetUp = (m) => /isn't on a client account|signups not allowed/i.test(m);
  const askedAt = {};
  async function requestCode(email) {
    const key = email.toLowerCase(), left = 60 - Math.floor((Date.now() - (askedAt[key] || -1e9)) / 1000);
    if (left > 0) throw new Error(`Ask again after ${left} seconds`);
    let r = { instant: false };
    try { r = await api.signIn(email); }
    catch (err) { if (!notSetUp(err.message) && !wait(err.message)) throw err; }
    askedAt[key] = Date.now();
    return r;
  }
  function askForCode(email) {
    codeEmail = email; $("codeto").textContent = email; $("code").value = ""; say("codeerr"); say("codeok");
    signinStep("codeform"); $("code").focus();
  }
  $("signin").addEventListener("submit", async (e) => {
    e.preventDefault();
    say("loginerr"); $("sendlink").disabled = true;
    const email = $("email").value.trim();
    try {
      const r = await requestCode(email);
      if (r.instant) return await start();
      askForCode(email);
    } catch (err) { say("loginerr", sendError(err.message)); } finally { $("sendlink").disabled = false; }
  });
  $("codeform").addEventListener("submit", async (e) => {
    e.preventDefault();
    say("codeerr"); say("codeok");
    const token = $("code").value.replace(/\D/g, "");
    if (token.length < 6) return say("codeerr", "Type the whole code from the email.");
    $("usecode").disabled = true;
    try { await api.useCode(codeEmail, token); }
    catch (err) { say("codeerr", codeError(err.message)); $("code").select(); return; }
    finally { $("usecode").disabled = false; }
    await start().catch((err) => say("codeerr", err.message));
  });
  $("newcode").addEventListener("click", async () => {
    say("codeerr"); say("codeok"); $("newcode").disabled = true;
    try { await requestCode(codeEmail); $("code").value = ""; say("codeok", "If this email is set up, a new code is on its way. Only the newest code works."); $("code").focus(); }
    catch (err) { say("codeerr", sendError(err.message)); } finally { $("newcode").disabled = false; }
  });
  $("otheremail").addEventListener("click", () => { signinStep("signin"); $("email").focus(); $("email").select(); });
  // The email's button only opens this page. Pressing the button here is what signs in,
  // so a mail scanner that opens every link can't use up the sign-in.
  $("linkform").addEventListener("submit", async (e) => {
    e.preventDefault(); $("uselink").disabled = true;
    try { await api.useLink(linkKey); }
    catch (err) { signinStep("signin"); say("loginerr", /expired|invalid|not found/i.test(err.message) ? "That email was already used or has expired. Ask for a new code." : err.message); return; }
    finally { $("uselink").disabled = false; }
    await start().catch((err) => { signinStep("signin"); say("loginerr", err.message); });
  });
  function readLink() {
    const m = /^#signin=([\w-]+)$/.exec(location.hash);
    if (!m || api.demo) return;
    linkKey = m[1]; history.replaceState(null, "", location.pathname + location.search);
    signinStep("linkform");
  }
  readLink();
  window.addEventListener("hashchange", readLink);
  document.addEventListener("click", async (e) => {
    if (e.target.closest("[data-signout]")) { e.preventDefault(); await api.signOut(); location.hash = ""; location.reload(); }
    if (e.target.closest("[data-close]")) e.target.closest("dialog").close();
  });

  async function start() {
    user = await api.session();
    if (!user) { showOnly("login"); return; }
    [admin, clients] = await Promise.all([api.isAdmin(), api.clients()]);
    if (!clients.length && !admin) { $("nolinkemail").textContent = user.email; showOnly("nolink"); return; }
    let saved = null; try { saved = sessionStorage.getItem("portal.client"); } catch (_) {}
    // An admin lands on the admin view, unless a client view was open or the link points into one.
    const inClient = clients.some((c) => c.id === saved) && !isAdminHash();
    clientId = inClient ? saved : admin ? ADMIN : clients[0].id;
    drawSwitch();
    showOnly("app");
    await loadClient();
  }
  $("acct").addEventListener("toggle", () => {   // the bar scrolls sideways on phones, so the menu is placed against the window
    const r = $("acct").querySelector("summary").getBoundingClientRect(), menu = $("acct").querySelector(".acctmenu");
    menu.style.top = r.bottom + 8 + "px"; menu.style.right = Math.max(8, innerWidth - r.right) + "px";
  });
  document.addEventListener("click", (e) => { const m = $("acct"); if (m && m.open && !m.contains(e.target)) m.open = false; });
  window.addEventListener("hashchange", () => { const m = $("acct"); if (m) m.open = false; });
  const isAdminHash = () => /^#admin(\/|$)/.test(location.hash);
  function drawSwitch() {
    $("switchwrap").hidden = clients.length < 2 && !admin;
    $("switch").innerHTML = (admin ? `<option value="${ADMIN}">Calstead admin</option>` : "") + clients.map((c) => `<option value="${esc(c.id)}">${esc(c.name)}</option>`).join("");
    $("switch").value = clientId;
  }
  async function switchTo(id, hash) {
    clientId = id; try { sessionStorage.setItem("portal.client", id); } catch (_) {}
    $("switch").value = id;
    history.replaceState(null, "", location.pathname + location.search + (hash || ""));
    await loadClient();
  }
  $("switch").addEventListener("change", (e) => switchTo(e.target.value));

  // Calstead's own view. Its code is only fetched for an admin; the database is what keeps clients out.
  let adminView = null;
  async function loadAdmin() {
    if (!window.PortalAdmin) await new Promise((ok, no) => {
      const s = document.createElement("script"); s.src = "/portal/admin/admin.js"; s.onload = ok; s.onerror = () => no(new Error("The admin view didn't load. Reload the page.")); document.body.appendChild(s);
    });
    adminView = adminView || window.PortalAdmin.make({ api, root: $("v-admin"), nav: $("admnav"),
      open: (id, hash) => switchTo(id, hash), clientsChanged: (list) => { clients = list; drawSwitch(); } });
    await adminView.load();
  }

  async function loadClient() {
    $("loading").hidden = false;
    document.querySelectorAll(".view").forEach((v) => v.classList.remove("on"));
    const adm = clientId === ADMIN;
    document.querySelectorAll("aside > a[data-v]").forEach((l) => (l.hidden = adm || l.dataset.v === "visual"));
    $("admnav").hidden = !adm; $("statusline").hidden = adm;
    $("viewing").hidden = adm || !admin;
    if (adm) {
      data = null; applyTheme(null);
      $("whoname").textContent = "Calstead admin"; $("whoemail").textContent = user.email || ""; $("whoclient").textContent = "All clients";
      $("whoinit").textContent = "CS"; $("acctco").textContent = "Calstead admin"; $("acctco").hidden = false; $("acct").open = false;
      document.querySelectorAll(".acctmenu a.mine").forEach((l) => (l.hidden = true));
      try { await loadAdmin(); } catch (err) { $("loading").textContent = "Couldn't load the admin view: " + err.message; return; }
      $("loading").hidden = true;
      route(); return;
    }
    document.querySelectorAll(".acctmenu a.mine").forEach((l) => (l.hidden = false));
    try { data = await api.load(clientId); }
    catch (err) { $("loading").textContent = "Couldn't load your account: " + err.message; return; }
    $("loading").hidden = true;
    const me = data.members.find((m) => m.user_id === user.id) || {};
    const nm = admin && !me.name ? "Calstead admin" : (me.name || user.email || "");
    $("whoname").textContent = nm;
    $("whoemail").textContent = user.email || "";
    $("whoclient").textContent = [data.client.name, me.title].filter(Boolean).join(" · ");
    $("whoinit").textContent = (nm.match(/\b[A-Za-z]/g) || ["?"]).slice(0, 2).join("").toUpperCase();
    $("acctco").textContent = data.client.name;
    $("acctco").hidden = !admin;
    $("viewing").innerHTML = `You're looking at <b>${esc(data.client.name)}</b>'s portal. <button type="button" class="linkbtn" id="backadmin">Back to admin</button>`;
    if (isDemo(data.client)) {   // everyone sees the demo line; only Calstead gets the way back
      $("viewing").hidden = false;
      $("viewing").innerHTML = `<b>${esc(data.client.name)}</b> with made-up numbers.${admin ? ` <button type="button" class="linkbtn" id="backadmin">Back to admin</button>` : ""}`;
    }
    if (admin) $("backadmin").onclick = () => switchTo(ADMIN);
    $("acct").open = false;
    applyTheme(data.client.theme);
    document.querySelector("aside > a[data-v=visual]").hidden = !hasVisual();
    statusLine();
    route();
  }

  // ---------- Visual Center ----------
  // Sample data for now (visual.js), so it only shows where a shop's AI employees are: not in, say, an email-only portal.
  const hasVisual = () => data.agents.some((a) => a.settings && ["reader", "planner", "buyer"].includes(a.settings.app));
  const chartOf = (a) => (!hasVisual() ? "" : ({ reader: "reader", planner: "planner", buyer: "steel" }[a.settings && a.settings.app] || (/inbox sorter/i.test(a.name) ? "inbox" : "")));
  const visualLink = (name) => {
    const app = { "drawing reader": "reader", "parts planner": "planner", "steel buyer": "buyer" }[name];
    const a = data.agents.find((x) => (app ? x.settings && x.settings.app === app : x.name.toLowerCase().includes(name)));
    return a ? "#agent-" + a.id : null;
  };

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
  function statusLine() {
    $("statusline").innerHTML = `<span>Calstead's records hold counts only. Your files are kept on your AI employee's computer, which sends Claude what it needs to do the work.</span>`;
    if (isDemo(data.client)) $("statusline").innerHTML = `<span>Demo with made-up numbers</span>`;
    const w = data.agents.reduce((n, a) => n + (a.chat_url ? a.waiting_count || 0 : 0), 0);
    $("navcount").hidden = !w; $("navcount").textContent = w;
  }

  // ---------- views ----------
  // Each client's portal wears its own brand color: client.theme = {brand, brandInk}. Same layout for everyone.
  function applyTheme(t) {
    const r = document.documentElement.style, ok = (c) => typeof c === "string" && /^#[0-9a-f]{6}$/i.test(c);
    if (t && ok(t.brand)) {
      r.setProperty("--brand", t.brand);
      r.setProperty("--brand-ink", ok(t.brandInk) ? t.brandInk : "#ffffff");
      r.setProperty("--brand-soft", t.brand + "1a");
    } else ["--brand", "--brand-ink", "--brand-soft"].forEach((k) => r.removeProperty(k));
  }

  // ---------- Home: what needs a person, a place to start a quote, one line on how it's going ----------
  const firstName = () => { const me = data.members.find((m) => m.user_id === user.id); return me && me.name ? me.name.trim().split(/\s+/)[0] : ""; };
  const plural = (n, one, many) => `${P.fmt(n)} ${n === 1 ? one : many || one + "s"}`;
  const pageOf = (a) => (a.settings && PAGES[a.settings.app]) || null;
  const toolURL = (a, more) => api.demoChat ? `#agent-${a.id}` : `/portal/${pageOf(a)[0]}/?a=${encodeURIComponent(a.id)}${more || ""}`;
  // Only Calstead can use an agent a demo borrows, so nobody else is offered it.
  const reach = (a) => !!(a.chat_url || (admin && a.settings && a.settings.on) || (api.demoChat && pageOf(a)));
  // An admin looking into a client's portal sees how many items wait, not what they are, and can't start work there.
  const insider = () => isDemo(data.client) || data.members.some((m) => m.user_id === user.id);
  function overview() {
    const m = thisMonth(), t = tot(m), hour = new Date().getHours(), name = firstName();
    const hello = `Good ${hour < 12 ? "morning" : hour < 18 ? "afternoon" : "evening"}${name ? ", " + name : ""}.`;
    const latest = data.reports.find((r) => r.published), mon = P.monthName(m, { month: "long" });
    const by = (s) => data.agents.filter((a) => a.status === s).length, n = data.agents.length;
    const crew = !n ? "" : by("working") === n ? (n === 1 ? "Your AI employee is working." : `All ${n} of your AI employees are working.`)
      : [by("working") && `${by("working")} working`, by("training") && `${by("training")} in training`, by("paused") && `${by("paused")} paused`].filter(Boolean).join(", ") + ".";
    const saved = Math.round(t.hours) > 0 ? ` In ${esc(mon)} ${n === 1 ? "it's" : "they've"} saved you about ${plural(Math.round(t.hours), "hour")}, worth $${P.fmt(t.value)} at $${P.fmt(data.client.hourly_value)} an hour.` : "";
    const reader = insider() && data.agents.find((a) => a.settings && a.settings.app === "reader" && a.status === "working" && reach(a));
    $("v-overview").innerHTML = `
      <div class="home">
        <h1 id="hello" aria-live="polite">${esc(hello)}</h1>
        <div class="pn" id="todo">${n ? `<p class="empty">Checking what needs you…</p>` : `<p class="empty">Your first AI employee will show up here once Gabe has built it. There's nothing you need to do yet.</p>`}</div>
        ${reader ? `<div class="quotebox" id="quotebox"></div>` : ""}
        <p class="homeline">${n ? `<a href="#employees">${esc(crew)}</a>${saved}` : ""}${latest ? ` <a href="#report-${latest.month.slice(0, 7)}">See the ${P.monthName(latest.month, { month: "long" })} report</a>` : ""}</p>
      </div>`;
    if (reader) quoteBox(reader);
    if (n) loadTodo(hello);
  }

  // Each AI employee keeps its own list of what's waiting. The browser asks them directly, so Calstead's database still holds counts only.
  const recentDay = (iso) => Date.now() - new Date(iso) < 30 * 864e5;
  async function waitingFor(a) {
    const app = a.settings && a.settings.app, call = await toolLink(a);
    if (app === "reader" || app === "steel") {
      let reads = ((await call("/x/reads")).reads || []).filter((r) => r.status === "done" && (r.open === undefined ? r.questions : r.open + r.waiting) && recentDay(r.at));
      if (isDemo(data.client) && !a.chat_url) reads = reads.filter((r) => (a.settings.reads || []).includes(r.id));
      const full = await Promise.all(reads.slice(0, 8).map((r) => call("/x/reads/" + r.id).then((j) => ({ r, res: (j.read || j).result || {} }))));
      return full.map(({ r, res }) => ({ r, open: (res.questions || []).filter((q) => !q.answer).length, wait: app === "reader" ? (res.questions || []).filter((q) => q.answer === "Ask customer").length : 0 })).filter((o) => o.open || o.wait)
        .map(({ r, open, wait }) => ({ title: `${r.description || r.part_no || r.project || r.name}: ${open ? `${plural(open, "question")} before you can ${app === "steel" ? "bid" : "quote"}` : `waiting on the customer for ${plural(wait, "answer")}`}`, sub: [r.customer || r.gc, r.description && r.part_no].filter(Boolean).join(", "), btn: open ? "Answer questions" : "Add their answers", href: toolURL(a, "&r=" + r.id) }));
    }
    if (app === "planner") {
      const p = (await call("/x/plan")).plan;
      return p && p.waiting && (!p.sample || isDemo(data.client)) ? [{ title: `${plural(p.waiting, "vendor change")} to check`, sub: "The plan stays as it is until you accept.", btn: "See the changes", href: toolURL(a, "&tab=updates") }] : [];
    }
    if (app === "buyer") {
      const s = (await call("/x/state")).state;
      if (!s || (s.sample && !isDemo(data.client))) return [];
      const act = { buy: ["Compare the supplier prices.", "Open buying"], late: ["Late, short, or missing a delivery date.", "See the order"], count: ["Check the count against the truck.", "See the count"], mail: ["Nothing is used until you accept it.", "Read messages"] };
      return [...(s.waiting ? [{ tab: "mail", text: `${plural(s.waiting, "supplier message")} to check` }] : []), ...(s.todo || [])].map((i) => ({ title: i.text.replace(/\.$/, ""), sub: (act[i.tab] || act.buy)[0], btn: (act[i.tab] || act.buy)[1], href: toolURL(a, "&tab=" + i.tab) }));
    }
    return ((await call("/needs")).items || []).map((i) => ({ title: i.title, sub: i.kind === "draft_reply" ? "A reply is written. It won't go out until you send it from Gmail." : "Waiting for your OK.", btn: i.kind === "draft_reply" ? "Read the reply" : "Review", href: `#agent-${a.id}/needs` }));
  }
  let todoRun = 0;
  async function loadTodo(hello) {
    const run = ++todoRun, asked = data.agents.filter((a) => a.status !== "paused" && reach(a));
    const member = insider();
    const countOnly = (a) => (a.chat_url && a.waiting_count ? [{ title: `${a.name} has ${plural(a.waiting_count, "item")} waiting`, sub: "", btn: "Review", href: `#agent-${a.id}/needs`, n: a.waiting_count }] : []);
    const slow = (p) => Promise.race([p, new Promise((_, no) => setTimeout(() => no(new Error("no answer")), 12000))]);
    const got = await Promise.all(asked.map((a) => (member ? slow(waitingFor(a)).then((items) => ({ a, items }), () => ({ a, items: countOnly(a), lost: true })) : { a, items: countOnly(a) })));
    if (run !== todoRun || !$("todo")) return;   // they moved on
    const items = got.flatMap((g) => g.items), lost = got.filter((g) => g.lost).map((g) => g.a.name), count = items.reduce((n, i) => n + (i.n || 1), 0);
    $("hello").textContent = `${hello} ${count ? `${plural(count, "thing")} ${count === 1 ? "needs" : "need"} you.` : lost.length || !member ? "" : "Nothing needs you right now."}`.trim();
    $("todo").innerHTML = items.map((i) => `<div class="todo"><div><b>${esc(i.title)}</b>${i.sub ? `<p>${esc(i.sub)}</p>` : ""}</div><a class="btn" href="${esc(i.href)}">${esc(i.btn)}</a></div>`).join("")
      + (lost.length ? `<p class="todonote">Couldn't reach ${lost.length === 1 ? esc(lost[0].replace(/^The /, "the ")) : `${lost.length} of your AI employees`} just now, so something may be missing here. Try again in a few minutes.</p>` : "")
      + (!items.length && !lost.length ? `<p class="empty">${member ? "You're all caught up. Anything that needs an answer will show up here." : "Only this client's own people can see what's waiting for them here."}</p>` : "");
    $("navcount").hidden = !count; $("navcount").textContent = count;
  }

  // Start a quote from Home: the file goes straight to the drawing reader's computer, then its page opens.
  function quoteBox(a, held) {
    const box = $("quotebox"), draw = (t) => { box.innerHTML = t; };
    const msg = (t) => { $("qerr").textContent = t; $("qerr").hidden = !t; };
    draw(`<div class="qtop"><div><h2>Start a quote</h2><p>Drop a drawing or the whole RFQ here.</p></div><button type="button" class="ghost" id="qpick">Choose files</button></div>
      <label class="qok"><input type="checkbox" id="qok"> This is commercial work, not ITAR or export-controlled.</label>
      <p class="note" id="qheld" hidden></p><p class="err" id="qerr" role="alert" hidden></p><input type="file" id="qfile" multiple hidden>`);
    const take = async (list) => {
      if (!list.length) return;
      held = list; msg("");
      const label = list.length === 1 ? list[0].name : list.length + " files";
      if (!$("qok").checked) { $("qheld").textContent = `${label} added. Tick the box above to start.`; $("qheld").hidden = false; $("qok").focus(); return; }
      if (list.length > 60) return msg("Up to 60 files at a time. Zip them, or send smaller groups.");
      if (list.reduce((n, f) => n + f.size, 0) > 50e6) return msg("Files can add up to 50 MB. Send them in smaller groups.");
      box.querySelectorAll("button,input").forEach((b) => (b.disabled = true));
      $("qheld").textContent = `Sending ${label}…`; $("qheld").hidden = false;
      try {
        const files = await Promise.all(list.map((f) => new Promise((ok, no) => { const r = new FileReader(); r.onload = () => ok({ name: f.name, type: f.type, data: String(r.result).split(",")[1] || "" }); r.onerror = () => no(new Error("That file couldn't be opened.")); r.readAsDataURL(f); })));
        const id = (await (await toolLink(a))("/x/read", { method: "POST", body: JSON.stringify({ files, commercial: true, context: "" }) })).read.id;
        if (isDemo(data.client) && !a.chat_url && api.sb) await api.sb.from("agents").update({ settings: { ...a.settings, reads: [id, ...(a.settings.reads || [])].slice(0, 200) } }).eq("id", a.id);
        location.href = toolURL(a, "&r=" + id);
      } catch (err) { quoteBox(a); $("qerr").textContent = /fetch/i.test(err.message) ? "The drawing reader's computer isn't answering. Try again in a minute." : err.message; $("qerr").hidden = false; }
    };
    $("qpick").onclick = () => $("qfile").click();
    $("qfile").onchange = () => take([...$("qfile").files]);
    $("qok").onchange = () => { if ($("qok").checked && held) take(held); };
    box.ondragover = (e) => { e.preventDefault(); box.classList.add("over"); };
    box.ondragleave = () => box.classList.remove("over");
    box.ondrop = (e) => { e.preventDefault(); box.classList.remove("over"); take([...e.dataTransfer.files]); };
  }

  function employees() {
    const m = thisMonth(), mon = esc(P.monthName(m, { month: "short" }));
    $("v-employees").innerHTML = `<div class="crumb"><b>AI employees</b></div>
      <div class="pad"><div class="pn">${data.agents.length ? `<table class="emptable"><tr><th>Name</th><th>Status</th><th class="r">Done in ${mon}</th><th class="r">Hours saved</th><th></th></tr>${data.agents.map((a) => {
        const x = tot(m, a.id);
        return `<tr class="go" data-go="#agent-${esc(a.id)}"><td><b>${esc(a.name)}</b><span class="sub">${esc(a.job)}</span></td><td>${pill(a.status)}</td><td class="num">${P.fmt(x.done)} ${esc(a.unit)}</td><td class="num">${P.fmt(x.hours)}</td><td class="r"><a class="btn ghost" href="#agent-${esc(a.id)}">Open</a></td></tr>`;
      }).join("")}</table>` : `<p class="empty">Your first AI employee will show up here once Gabe has built it.</p>`}</div></div>`;
    $("v-employees").querySelectorAll("tr[data-go]").forEach((tr) => tr.addEventListener("click", (e) => { if (!e.target.closest("a")) location.hash = tr.dataset.go; }));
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

  // Agents with their own page: settings.app -> folder and button label.
  const PAGES = { reader: ["reader", "Open drawing reader"], steel: ["steel", "Open bid reader"], planner: ["planner", "Open planner"], buyer: ["buyer", "Open steel buyer"] };
  const TABS = [["needs", "Needs you"], ["overview", "Overview"], ["chat", "Chat"], ["did", "What it did"], ["knows", "Its rules"], ["settings", "Settings"]];
  function agentView(a, tab) {
    const m = thisMonth(), x = tot(m, a.id);
    const wk = weeks(a.id, 8), mx = Math.max(1, ...wk.map((w) => w.done));
    const types = Object.entries(x.byType).sort((p, q) => q[1] - p[1]);
    const acts = [
      ...data.summaries.filter((r) => r.agent_id === a.id).slice(-60).map((r) => ({ day: r.day, k: 0, text: `${P.fmt(r.done)} ${a.unit}${r.caught ? ` · ${P.fmt(r.caught)} ${r.caught === 1 ? "problem" : "problems"} caught` : ""}` })),
      ...data.notes.filter((n) => n.agent_id === a.id).map((n) => ({ day: n.day, k: 1, text: n.note })),
    ].sort((p, q) => (q.day > p.day ? 1 : q.day < p.day ? -1 : q.k - p.k)).slice(0, 10);
    const training = a.status === "training";
    const live = !!a.chat_url;
    const tabs = TABS.filter(([k]) => live || k === "overview" || k === "settings");
    if (!tabs.some(([k]) => k === tab)) tab = live && a.waiting_count ? "needs" : "overview";
    $("v-agent").innerHTML = `<div class="crumb"><a href="#employees">AI employees</a><i class="slash">/</i><b>${esc(a.name)}</b>${pill(a.status)}
        <span class="sp noprint">${chartOf(a) ? `<a class="btn ghost" href="#visual/${chartOf(a)}">See its flow chart</a>` : ""}${(live || reach(a)) && a.settings && PAGES[a.settings.app] ? `<a class="btn" href="/portal/${PAGES[a.settings.app][0]}/?a=${encodeURIComponent(a.id)}">${PAGES[a.settings.app][1]}</a>` : ""}<button class="ghost" type="button" id="askbtn">Ask for a change</button></span></div>
      <p class="sub">${esc(a.job)} <span>${esc(a.runs_on)}</span></p>
      <nav class="atabs noprint" role="tablist" aria-label="${esc(a.name)}">${tabs.map(([k, t]) => `<button type="button" role="tab" data-atab="${k}" aria-selected="${k === tab}">${t}${k === "needs" ? `<em id="tabneed"${a.waiting_count ? "" : " hidden"}>${P.fmt(a.waiting_count || 0)}</em>` : ""}</button>`).join("")}</nav>
      ${live ? `<section class="atab" data-tab="needs">${needsPanel(a)}</section>` : ""}
      <section class="atab" data-tab="overview">
      ${live ? `<div class="panel livepanel" id="livepanel" hidden></div>` : ""}
      <div class="kpis${training ? "" : " three"}" id="countkpis">
        ${kpi(P.fmt(x.hours), "hours saved", "this month")}
        ${kpi(P.fmt(x.caught), "problems it caught", "this month")}
        ${kpi(P.fmt(x.done), esc(a.unit), "this month")}
        ${training ? kpi(D.parse(a.started_on).toLocaleString("en-US", { month: "short", day: "numeric" }), "in training since", "") : ""}
      </div>
      <div class="grid2">
        <div class="panel" style="margin-top:0"><h2>Work by week</h2>
          <div class="bars">${wk.map((w) => `<div class="bar"><span>${esc(w.label)}</span><div><i style="width:${(w.done / mx) * 100}%"></i></div><b>${P.fmt(w.done)}</b></div>`).join("")}</div>
          <h2 style="margin-top:26px">Problems it caught this month</h2>
          ${types.length ? `<ul class="list">${types.map(([k, v]) => `<li><span>${esc(k)}</span><b>${P.fmt(v)}</b></li>`).join("")}</ul>` : `<p class="empty">${training ? "Nothing yet. It is still in training." : "No problems caught this month."}</p>`}
        </div>
        <div class="panel" style="margin-top:0"><h2>Recent activity</h2>
          ${acts.length ? `<ul class="list log">${acts.map((l) => `<li><time>${P.dayName(l.day)}${l.k ? " · Gabe" : ""}</time>${esc(l.text)}</li>`).join("")}</ul>` : `<p class="empty">No activity yet.</p>`}
        </div>
      </div>
      ${privacy("Counts only.", `Your AI employee sends Calstead a short summary each day, like "41 ${esc(a.unit)}, 3 problems caught". Your files and messages aren't stored in Calstead's records.`)}
      </section>
      ${live ? `<section class="atab" data-tab="chat">${chatPanel(a)}</section><section class="atab" data-tab="did">${didPanel(a)}</section><section class="atab" data-tab="knows">${knowsPanel(a)}</section>` : ""}
      <section class="atab" data-tab="settings">${controls(a)}</section>`;
    const show = (k) => {
      document.querySelectorAll("#v-agent [data-atab]").forEach((b) => b.setAttribute("aria-selected", String(b.dataset.atab === k)));
      document.querySelectorAll("#v-agent .atab").forEach((sec) => (sec.hidden = sec.dataset.tab !== k));
      history.replaceState(null, "", "#agent-" + a.id + "/" + k);
      if (k === "chat") { const l = $("chatlog"); if (l) l.scrollTop = l.scrollHeight; }
    };
    document.querySelectorAll("#v-agent [data-atab]").forEach((b) => (b.onclick = () => show(b.dataset.atab)));
    show(tab);
    wireControls(a);
    if (a.chat_url) openAgent(a);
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

  // ---------- the agent's own computer: chat, Needs you, What it did, What it knows ----------
  // Everything here is read live from the agent's computer through its tunnel. Calstead stores none of it.
  const when = (t) => (t ? new Date(t * 1000).toLocaleString("en-US", { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" }) : "");
  const now = () => Math.floor(Date.now() / 1000);
  function demoAgent(a) {
    const DECK = { id: "demodeck0001", name: "December inbox review.pptx", size: 38211, type: "application/vnd.openxmlformats-officedocument.presentationml.presentation", previews: 5, made: true };
    const d = (window.__demoAgent = window.__demoAgent || {
      convos: [
        { id: "c00000000001", title: "Anything important this morning?", updated: now() - 3560 },
        { id: "c00000000002", title: "December review deck", updated: now() - 86400 },
      ],
      msgs: {
        c00000000001: [
          { id: "m1", role: "person", who: "dana@ridgelinefab.example", text: "Anything important in the sales inbox this morning?", at: now() - 3600 },
          { id: "m2", role: "agent", who: a.name, text: "Two things:\n\n- An **RFQ from Northfield Ag** was buried in a reply thread, so I labelled it as a new RFQ.\n- A supplier invoice went to Marco instead of accounts.\n\nBoth are flagged in your inbox.", at: now() - 3560 },
        ],
        c00000000002: [
          { id: "m3", role: "person", who: "dana@ridgelinefab.example", text: "Make a short deck on what you did in December for Monday's meeting. Use our blue.", at: now() - 86500 },
          { id: "m4", role: "agent", who: a.name, text: "Here's a 5-slide deck in the **clean** theme with your blue. It covers hours saved, what I caught, and two ideas for January.", at: now() - 86400, files: [DECK] },
        ],
      },
      needs: [
        { id: "n1", at: now() - 1500, kind: "draft_reply", title: "Reply to Tom Becker: Quote for 40 brackets?", body: "Hi Tom,\n\nThanks for sending the drawing. We can quote the 40 brackets this week. Could you confirm the finish you need, powder coat or bare?\n\nDana", context: "Hi, can you quote 40 of the attached brackets in A36? We need them by the end of January. Thanks, Tom", status: "waiting" },
        { id: "n2", at: now() - 5400, kind: "draft_reply", title: "Reply to Sara Lin: Invoice 1182 question", body: "Hi Sara,\n\nGood catch. I'll check invoice 1182 against the PO and get back to you by tomorrow.\n\nDana", context: "The total on invoice 1182 doesn't match our PO. Can you take a look?", status: "waiting" },
      ],
      activity: [
        { id: "e1", at: now() - 900, kind: "labelled", text: "Labelled “Quote for 40 brackets?” from Tom Becker as Needs reply", can_undo: true },
        { id: "e2", at: now() - 1300, kind: "labelled", text: "Labelled “December specials” from Fastenal as Newsletters", can_undo: true },
        { id: "e3", at: now() - 2000, kind: "labelled", text: "Labelled “Your order has shipped” from McMaster-Carr as Money", can_undo: true },
        { id: "e4", at: now() - 7200, kind: "approved", text: "Approved: Reply to Northfield Ag (dana@ridgelinefab.example). Saved to your Gmail Drafts.", can_undo: false },
      ],
      rules: [
        { id: "r1", text: "Emails from Northfield Ag are always client or lead, even when they look like newsletters.", by: "dana@ridgelinefab.example", at: now() - 86400 * 3 },
        { id: "r2", text: "Never draft replies to job applicants.", by: "dana@ridgelinefab.example", at: now() - 86400 * 9 },
      ],
    });
    const id = () => Math.random().toString(16).slice(2, 14);
    const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
    const fake = async (path, opt = {}) => {
      const body = opt.body ? JSON.parse(opt.body) : {};
      let m;
      const app = a.settings && a.settings.app, READ = { id: "de0000000001", at: new Date().toISOString(), status: "done", description: "Mounting bracket", part_no: "MB-2210", customer: "Prairie Ag", questions: 3 };
      if (app && path === "/needs") return { items: [] };
      if (path === "/x/reads") return { reads: [READ] };
      if (path === "/x/reads/" + READ.id) return { read: { ...READ, result: { questions: [{ answer: "" }, { answer: "" }, { answer: "Zinc" }] } } };
      if (path === "/x/read") { await sleep(700); return { read: { id: READ.id } }; }
      if (path === "/x/plan") return { plan: { waiting: 1 } };
      if (path === "/convos" && !opt.method) return { convos: [...d.convos].sort((p, q) => q.updated - p.updated) };
      if (path === "/convos") { const c = { id: id(), title: "", updated: now() }; d.convos.push(c); d.msgs[c.id] = []; return { convo: c }; }
      if ((m = path.match(/^\/convos\/(\w+)$/))) return { convo: d.convos.find((c) => c.id === m[1]), messages: [...(d.msgs[m[1]] || [])] };
      if ((m = path.match(/^\/convos\/(\w+)\/delete$/))) { d.convos = d.convos.filter((c) => c.id !== m[1]); return { ok: true }; }
      if ((m = path.match(/^\/convos\/(\w+)\/rename$/))) { d.convos.find((c) => c.id === m[1]).title = body.title; return { ok: true }; }
      if (path === "/files") { const f = { id: id(), name: body.name, size: Math.round(body.data.length * 0.75), type: body.type, previews: 0, made: false }; return { file: f }; }
      if (path === "/needs") return { items: d.needs.filter((i) => i.status === "waiting") };
      if (path === "/activity") return { items: d.activity };
      if (path === "/rules" && !opt.method) return { rules: d.rules };
      if ((m = path.match(/^\/needs\/(\w+)$/))) {
        const it = d.needs.find((i) => i.id === m[1]); it.status = body.action === "skip" ? "skipped" : "approved";
        d.activity.unshift({ id: id(), at: now(), kind: it.status, text: `${body.action === "skip" ? "Skipped" : "Approved"}: ${it.title} (${user.email})${body.action === "skip" ? "" : ". Saved to your Gmail Drafts."}`, can_undo: false });
        return { ok: true, note: body.action === "skip" ? "Skipped." : "Saved to your Gmail Drafts. Open it there to send." };
      }
      if ((m = path.match(/^\/activity\/(\w+)\/undo$/))) { const e = d.activity.find((x) => x.id === m[1]); e.undone = true; e.can_undo = false; return { ok: true, note: "Removed the label." }; }
      if (path === "/rules") { const r = { id: id(), text: body.text, by: user.email, at: now() }; d.rules.push(r); return { rule: r }; }
      if ((m = path.match(/^\/rules\/(\w+)\/delete$/))) { d.rules = d.rules.filter((r) => r.id !== m[1]); return { ok: true }; }
      if ((m = path.match(/^\/rules\/(\w+)$/))) { const r = d.rules.find((x) => x.id === m[1]); r.text = body.text; return { rule: r }; }
      throw new Error("not found");
    };
    // A pretend reply, streamed the way the real one is.
    async function* demoTurn(cid, body) {
      const c = d.convos.find((x) => x.id === cid);
      d.msgs[cid].push({ id: id(), role: "person", who: user.email, text: body.text, at: now(), files: body.fileMetas });
      if (!c.title) c.title = body.text.slice(0, 60);
      const t = body.text;
      const deck = /deck|slides|presentation|powerpoint/i.test(t);
      const choose = /which|choose|pick|option/i.test(t);
      const rule = /don'?t|never|always|from now on|instead/i.test(t) ? t.replace(/^(please\s+)?/i, "").replace(/\.?$/, ".") : null;
      const reply = deck ? "Sure. I'll make that a short deck in your theme.\n\nThere you go: **5 slides**. Tap a slide to see it bigger, or download the file to edit it in PowerPoint."
        : choose ? "Happy to. Which inbox should I go through first?"
        : rule ? "Understood. I'll handle it that way from now on once you save it as a rule."
        : "In this demo I can't really answer, but in the real portal I reply here from my own computer, with **formatting**, files and slide decks.";
      const msg = { id: id(), role: "agent", who: a.name, text: reply, at: now() };
      const [first, rest] = deck ? reply.split("\n\n") : [reply, ""];
      for (const w of first.split(/(?<= )/)) { await sleep(35); yield { t: "text", d: w }; }
      if (deck) {
        yield { t: "status", d: "Making the slides…" }; await sleep(900);
        msg.files = [DECK]; yield { t: "file", file: DECK };
        yield { t: "text", d: "\n\n" };
        for (const w of rest.split(/(?<= )/)) { await sleep(35); yield { t: "text", d: w }; }
      }
      if (choose) { msg.choices = ["Sales", "Support", "Both"]; yield { t: "choices", choices: msg.choices }; }
      if (rule) yield { t: "rule", rule };
      d.msgs[cid].push(msg); c.updated = now();
      yield { t: "done", message: msg, rule };
    }
    fake.raw = async (path, opt = {}) => {
      let m;
      if ((m = path.match(/^\/convos\/(\w+)\/message$/))) {
        const gen = demoTurn(m[1], JSON.parse(opt.body)), enc = new TextEncoder();
        return new Response(new ReadableStream({ async pull(ctl) { const n = await gen.next(); if (n.done) ctl.close(); else ctl.enqueue(enc.encode("data: " + JSON.stringify(n.value) + "\n\n")); } }),
          { headers: { "Content-Type": "text/event-stream" } });
      }
      if ((m = path.match(/^\/files\/demodeck0001(?:\/preview\/(\d+))?$/))) return fetch(m[1] ? `demo/slide-${m[1]}.png` : "demo/deck.pptx");
      return new Response(JSON.stringify(await fake(path, opt)), { headers: { "Content-Type": "application/json" } });
    };
    return fake;
  }
  async function toolLink(a) {
    if (api.demoChat) return agentLink(a);
    const host = api.sb ? await window.DemoPortal.host(api.sb, a) : a;
    if (!host || !host.chat_url) throw new Error("Its computer is starting up. Try again in a few minutes.");
    return agentLink(host);
  }
  function agentLink(a) {
    // ?demo&agent=http://localhost:PORT on localhost tests the page against a real agent helper.
    const testAgent = api.demoChat && location.hostname === "localhost" && new URLSearchParams(location.search).get("agent");
    if (api.demoChat && !testAgent) return demoAgent(a);
    const key = "portal.chat." + a.id, base = (testAgent || a.chat_url).replace(/\/$/, "");
    const raw = async (path, opt = {}) => {
      let tok = null; try { tok = sessionStorage.getItem(key); } catch (_) {}
      const go = (t) => fetch(base + path, { ...opt, headers: { "Content-Type": "application/json", ...(t ? { Authorization: "Bearer " + t } : {}) } });
      let r = tok ? await go(tok) : null;
      if (!r || r.status === 401) {
        const ticket = testAgent ? "cct_test" : await api.chatTicket(a.id);
        const s = await fetch(base + "/session", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ ticket }) });
        const sj = await s.json().catch(() => ({}));
        if (!s.ok) throw new Error(sj.error || "Couldn't sign in to your AI employee.");
        try { sessionStorage.setItem(key, sj.session); } catch (_) {}
        r = await go(sj.session);
      }
      return r;
    };
    const call = async (path, opt = {}) => {
      const r = await raw(path, opt);
      const j = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(j.error || "Something went wrong.");
      return j;
    };
    call.raw = raw;
    return call;
  }

  // Safe Markdown for agent replies: escape everything first, then add a few tags back.
  function md(src) {
    const inline = (t) => t
      .replace(/`([^`\n]+)`/g, "<code>$1</code>")
      .replace(/\*\*([^*\n]+)\*\*/g, "<b>$1</b>")
      .replace(/(^|[\s(])[*_]([^*_\n]+)[*_](?=[\s.,;:!?)]|$)/g, "$1<i>$2</i>")
      .replace(/\[([^\]\n]+)\]\((https?:\/\/[^\s)]+)\)/g, '<a href="$2" target="_blank" rel="noopener noreferrer">$1</a>');
    const lines = esc(src || "").split("\n"), out = [];
    let list = null, para = [], code = null;
    const flush = () => { if (para.length) out.push("<p>" + inline(para.join("<br>")) + "</p>"); para = []; if (list) { out.push(`</${list}>`); list = null; } };
    for (const line of lines) {
      if (code !== null) { if (/^```/.test(line)) { out.push("<pre><code>" + code.join("\n") + "</code></pre>"); code = null; } else code.push(line); continue; }
      if (/^```/.test(line)) { flush(); code = []; continue; }
      let m;
      if ((m = line.match(/^#{1,4}\s+(.*)/))) { flush(); out.push("<h4>" + inline(m[1]) + "</h4>"); continue; }
      if ((m = line.match(/^\s*(?:[-*•]|(\d+)[.)])\s+(.*)/))) {
        const kind = m[1] ? "ol" : "ul";
        if (para.length) { out.push("<p>" + inline(para.join("<br>")) + "</p>"); para = []; }
        if (list !== kind) { if (list) out.push(`</${list}>`); out.push(`<${kind}>`); list = kind; }
        out.push("<li>" + inline(m[2]) + "</li>"); continue;
      }
      if (!line.trim()) { flush(); continue; }
      if (list) { out.push(`</${list}>`); list = null; }
      para.push(line);
    }
    if (code !== null) out.push("<pre><code>" + code.join("\n") + "</code></pre>");
    flush();
    return out.join("");
  }
  const size = (n) => (n > 1048576 ? (n / 1048576).toFixed(1) + " MB" : Math.max(1, Math.round(n / 1024)) + " KB");

  const ownNote = (a) => `Kept on ${esc(a.name)}'s own computer and shared with your team. Calstead doesn't store it.`;
  function needsPanel(a) {
    return `<div class="panel noprint needs" id="needs"><div class="chathead"><h2>Needs you</h2><span class="tag due" id="needcount" hidden></span></div>
      <div id="needlist"><p class="empty">Checking…</p></div><p class="note" style="margin-top:10px">Nothing here happens until you say so. ${ownNote(a)}</p></div>`;
  }
  function chatPanel(a) {
    return `<div class="panel noprint chat2" id="chat">
      <div class="chathead"><h2>Chat with ${esc(a.name)}</h2><span class="pill" id="chatstate"><i></i>Connecting…</span></div>
      <div class="chatgrid">
        <div class="convos" role="navigation" aria-label="Conversations"><button type="button" class="ghost small" id="newconvo">+ New conversation</button><ul id="convolist"></ul></div>
        <div class="chatmain">
          <div class="convobar"><select id="convosel" aria-label="Conversation"></select><button type="button" class="ghost small" id="newconvo2">+ New</button></div>
          <div class="chatlog" id="chatlog" aria-live="polite"><p class="empty">Loading the conversation…</p></div>
          <div class="ruleoffer" id="ruleoffer" hidden></div>
          <div class="chips" id="chips" hidden></div>
          <form class="composer" id="chatform">
            <textarea id="chatin" rows="1" maxlength="4000" placeholder="Message ${esc(a.name)}" aria-label="Message ${esc(a.name)}"></textarea>
            <div class="comprow">
              <div class="plus">
                <button type="button" class="iconbtn" id="plusbtn" aria-label="Add files and more" aria-haspopup="menu" aria-expanded="false">+</button>
                <div class="plusmenu" id="plusmenu" role="menu" hidden>
                  <button type="button" role="menuitem" data-plus="files"><b>Add files or photos</b><span>PDF, Word, Excel, images, text</span></button>
                  <button type="button" role="menuitem" data-plus="deck"><b>Make a slide deck</b><span>A themed PowerPoint you can download</span></button>
                  <button type="button" role="menuitem" data-plus="summary"><b>Summarize today</b><span>What it handled and what needs you</span></button>
                  <button type="button" role="menuitem" data-plus="rule"><b>Teach it a rule</b><span>Change how it handles something</span></button>
                  <button type="button" role="menuitem" data-plus="new"><b>New conversation</b><span>Start fresh</span></button>
                </div>
                <input type="file" id="chatfile" multiple hidden>
              </div>
              <span class="comphint"></span>
              <button class="sendbtn" id="chatsend" aria-label="Send" disabled>↑</button>
            </div>
          </form>
        </div>
      </div>
      </div>`;
  }
  function didPanel(a) {
    return `<div class="panel noprint" id="did"><h2>What it did</h2><ul class="list log" id="didlist"><li><span>Loading…</span></li></ul><p class="note" style="margin-top:10px">Last 7 days. Undo puts a label back the way it was.</p></div>`;
  }
  function knowsPanel(a) {
    return `<div class="panel noprint" id="knows"><h2>Its rules</h2><ul class="list rules" id="rulelist"><li><span>Loading…</span></li></ul>
        <form class="chatform" id="ruleform"><input id="rulein" maxlength="500" placeholder="Teach it a rule, like “Always flag emails from the bank”"><button class="ghost">Add</button></form>
        <p class="note" style="margin-top:10px">It follows these on every run. Every change is kept, so a rule can be put back.</p></div>`;
  }

  async function openAgent(a) {
    const call = agentLink(a);
    const state = $("chatstate"), log = $("chatlog"), input = $("chatin"), send = $("chatsend");
    const setState = (cls, t) => { state.className = "pill " + cls; state.innerHTML = `<i></i>${esc(t)}`; };
    const offline = (el, what) => { el.innerHTML = `<p class="empty">${esc(a.name)} isn't reachable right now, so ${what} can't load. Its computer may be off or restarting.</p>`; };
    // --- Needs you ---
    async function loadNeeds() {
      const box = $("needlist");
      let items;
      try { items = (await call("/needs")).items || []; } catch (_) { offline(box, "waiting items"); return; }
      $("needcount").hidden = !items.length; $("needcount").textContent = items.length + " waiting";
      if ($("tabneed")) { $("tabneed").hidden = !items.length; $("tabneed").textContent = items.length; }
      box.innerHTML = items.length ? items.map((i) => `<div class="need" data-need="${esc(i.id)}">
          <div class="needtop"><b>${esc(i.title)}</b><time>${esc(when(i.at))}</time></div>
          ${i.context ? `<details open><summary>Their email</summary><p>${esc(i.context)}</p></details>` : ""}
          <label class="note" for="nb-${esc(i.id)}">The reply (you can change it)</label>
          <textarea id="nb-${esc(i.id)}" rows="5">${esc(i.body)}</textarea>
          <div class="needbtns"><button type="button" data-approve>${i.kind === "draft_reply" ? "Save to my Gmail Drafts" : "Approve"}</button><button type="button" class="ghost" data-skip>Skip</button>${i.kind === "draft_reply" ? `<span class="note">You still need to send it from Gmail.</span>` : ""}<span class="note" data-msg></span></div></div>`).join("")
        : `<p class="empty">Nothing waiting. It will ask here before doing anything that needs a person.</p>`;
      box.querySelectorAll(".need").forEach((el) => {
        const id = el.dataset.need, kind = (items.find((i) => i.id === id) || {}).kind, msg = el.querySelector("[data-msg]");
        const act = async (action) => {
          el.querySelectorAll("button").forEach((b) => (b.disabled = true));
          try {
            const r = await call("/needs/" + id, { method: "POST", body: JSON.stringify({ action, body: el.querySelector("textarea").value }) });
            el.classList.add("done"); el.innerHTML = `<p class="ok" style="margin:0">${esc(r.note || "Done.")}${action === "approve" && kind === "draft_reply" ? ` <b>It hasn't been sent yet.</b> <a href="https://mail.google.com/mail/#drafts" target="_blank" rel="noopener">Open Gmail Drafts</a>` : ""}</p>`;
            loadDid();
            const left = box.querySelectorAll(".need:not(.done)").length;
            $("needcount").hidden = !left; $("needcount").textContent = left + " waiting";
            if ($("tabneed")) { $("tabneed").hidden = !left; $("tabneed").textContent = left; }
            const all = Math.max(0, (Number($("navcount").textContent) || 0) - 1); $("navcount").hidden = !all; $("navcount").textContent = all;
          } catch (err) { msg.textContent = err.message; msg.className = "err"; el.querySelectorAll("button").forEach((b) => (b.disabled = false)); }
        };
        el.querySelector("[data-approve]").onclick = () => act("approve");
        el.querySelector("[data-skip]").onclick = () => act("skip");
      });
    }
    // --- What it did ---
    // --- a live panel some agents offer, like Money (amounts come straight from the agent's computer) ---
    async function loadPanel() {
      const box = $("livepanel");
      if (!box) return;
      let p;
      try { p = await call("/panel"); } catch (_) { return; }   // most agents have none
      box.hidden = false;
      if (p.hide_counts && $("countkpis")) $("countkpis").hidden = true;
      box.innerHTML = `<div class="chathead"><h2>${esc(p.title || "Live")}</h2><span class="pill"><i></i>Live</span></div>` + (p.error
        ? `<p class="empty">${esc(p.error)}</p>`
        : `<div class="kpis inpanel">${(p.stats || []).map((k) => kpi(esc(k.value), esc(k.label), esc(k.sub || ""))).join("")}</div>
           ${p.rows ? `<h2 style="margin-top:22px">Latest sales</h2>${p.rows.length ? `<ul class="list log">${p.rows.map((r) => `<li><time>${esc(r.when)}</time><span>${esc(r.what)}${r.who ? ` · ${esc(r.who)}` : ""}</span><b>${esc(r.amount)}</b></li>`).join("")}</ul>` : `<p class="empty">${esc(p.empty || "Nothing yet.")}</p>`}` : ""}
           ${p.note ? `<p class="note" style="margin-top:12px">${esc(p.note)}</p>` : ""}`);
    }
    async function loadDid() {
      const box = $("didlist");
      let items;
      try { items = (await call("/activity")).items || []; } catch (_) { offline(box, "its activity"); return; }
      box.innerHTML = items.length ? items.slice(0, 40).map((e) => `<li><time>${esc(when(e.at))}${e.undone ? " · undone" : ""}</time><span class="${e.undone ? "struck" : ""}">${esc(e.text)}</span>${e.can_undo ? `<button type="button" class="ghost small" data-undo="${esc(e.id)}">Undo</button>` : ""}</li>`).join("")
        : `<li><span>Nothing yet this week.</span></li>`;
      box.querySelectorAll("[data-undo]").forEach((b) => (b.onclick = async () => {
        b.disabled = true;
        try { await call(`/activity/${b.dataset.undo}/undo`, { method: "POST", body: "{}" }); loadDid(); }
        catch (err) { b.disabled = false; b.textContent = "Couldn't undo"; b.title = err.message; }
      }));
    }
    // --- What it knows ---
    async function loadRules() {
      const box = $("rulelist");
      let rules;
      try { rules = (await call("/rules")).rules || []; } catch (_) { offline(box, "its rules"); return; }
      box.innerHTML = rules.length ? rules.map((r) => `<li data-rule="${esc(r.id)}"><span class="ruletext">${esc(r.text)}</span><span class="rulebtns"><button type="button" class="ghost small" data-edit>Edit</button><button type="button" class="ghost small" data-del>Delete</button></span></li>`).join("")
        : `<li><span>No rules yet. Teach it one below, or correct it in the chat.</span></li>`;
      box.querySelectorAll("[data-rule]").forEach((li) => {
        const id = li.dataset.rule;
        li.querySelector("[data-del]").onclick = async (e) => {
          if (e.target.dataset.sure !== "1") { e.target.dataset.sure = "1"; e.target.textContent = "Sure?"; return; }
          await call(`/rules/${id}/delete`, { method: "POST", body: "{}" }); loadRules();
        };
        li.querySelector("[data-edit]").onclick = () => {
          const t = li.querySelector(".ruletext").textContent;
          li.innerHTML = `<form class="chatform" style="margin:0;width:100%"><input maxlength="500" value="${esc(t)}"><button>Save</button></form>`;
          const f = li.querySelector("form"); f.querySelector("input").focus();
          f.onsubmit = async (ev) => { ev.preventDefault(); await call(`/rules/${id}`, { method: "POST", body: JSON.stringify({ text: f.querySelector("input").value }) }); loadRules(); };
        };
      });
    }
    $("ruleform").onsubmit = async (e) => {
      e.preventDefault(); const t = $("rulein").value.trim(); if (!t) return;
      try { await call("/rules", { method: "POST", body: JSON.stringify({ text: t }) }); $("rulein").value = ""; loadRules(); }
      catch (err) { $("rulein").value = t; alertLine($("rulelist"), err.message); }
    };
    const alertLine = (box, t) => box.insertAdjacentHTML("afterbegin", `<li class="err"><span>${esc(t)}</span></li>`);
    // --- chat ---
    let convos = [];
    // If its computer is restarting, keep trying quietly instead of making the person reload.
    for (let tries = 0; ; tries++) {
      try { convos = (await call("/convos")).convos || []; send.disabled = false; setState("", "Online"); break; }
      catch (err) {
        setState("pause", tries ? "Offline · retrying" : "Offline");
        if (!tries) { offline(log, "the chat"); offline($("needlist"), "waiting items"); offline($("didlist"), "its activity"); offline($("rulelist"), "its rules"); }
        await new Promise((r) => setTimeout(r, 20000));
        if (!document.body.contains(log)) return;   // they left this page
      }
    }
    loadNeeds(); loadDid(); loadRules(); loadPanel();
    initChat(a, call, convos);
  }

  // The chat: conversations, streamed replies, files in and out, slide previews and buttons.
  const blobs = new Map();   // file id (+ slide) -> object URL, so redraws don't refetch
  async function blobURL(call, path) {
    if (!blobs.has(path)) blobs.set(path, call.raw(path).then((r) => { if (!r.ok) throw new Error("missing"); return r.blob(); }).then((b) => URL.createObjectURL(b)));
    return blobs.get(path);
  }
  function slideBox() {
    let dlg = $("slidebox");
    if (!dlg) {
      document.body.insertAdjacentHTML("beforeend", `<dialog id="slidebox" class="slidebox"><img alt=""><div class="slidenav"><button type="button" class="ghost small" data-s="-1">← Previous</button><span></span><button type="button" class="ghost small" data-s="1">Next →</button><button type="button" class="small" data-close>Close</button></div></dialog>`);
      dlg = $("slidebox");
      dlg.addEventListener("click", (e) => { if (e.target === dlg) dlg.close(); });
    }
    return dlg;
  }
  function initChat(a, call, convos) {
    const log = $("chatlog"), input = $("chatin"), send = $("chatsend"), skey = "portal.convo." + a.id;
    let cid = null, msgs = [], pending = [], busy = false;
    try { cid = sessionStorage.getItem(skey); } catch (_) {}
    if (!convos.some((c) => c.id === cid)) cid = convos[0] ? convos[0].id : null;

    const offer = (rule) => {
      const o = $("ruleoffer");
      if (!rule) { o.hidden = true; return; }
      o.hidden = false;
      o.innerHTML = `<p><b>Save this as a rule?</b> ${esc(rule)}</p><div class="needbtns"><button type="button" id="rulesave">Save rule</button><button type="button" class="ghost" id="ruleno">No thanks</button></div>`;
      $("rulesave").onclick = async () => { try { await call("/rules", { method: "POST", body: JSON.stringify({ text: rule }) }); o.innerHTML = `<p class="ok" style="margin:0">Saved. It's under Its rules.</p>`; } catch (err) { o.innerHTML = `<p class="err">${esc(err.message)}</p>`; } };
      $("ruleno").onclick = () => (o.hidden = true);
    };
    const drawConvos = () => {
      const title = (c) => c.title || "New conversation";
      $("convolist").innerHTML = convos.map((c) => `<li><button type="button" data-convo="${esc(c.id)}" aria-current="${c.id === cid}"><b>${esc(title(c))}</b><span>${esc(when(c.updated))}</span></button></li>`).join("") || `<li class="note">No conversations yet.</li>`;
      $("convosel").innerHTML = convos.map((c) => `<option value="${esc(c.id)}"${c.id === cid ? " selected" : ""}>${esc(title(c))}</option>`).join("") || `<option>New conversation</option>`;
      $("convolist").querySelectorAll("[data-convo]").forEach((b) => (b.onclick = () => openConvo(b.dataset.convo)));
    };
    const fileCard = (f) => `<div class="filecard">
        ${f.previews ? `<div class="slides">${Array.from({ length: f.previews }, (_, i) => `<button type="button" class="slide" data-slide="${esc(f.id)}/${i + 1}/${f.previews}" aria-label="Slide ${i + 1}"><img data-src="/files/${esc(f.id)}/preview/${i + 1}" alt=""></button>`).join("")}</div>` : ""}
        <div class="filerow"><span class="ficon">${/\.pptx$/i.test(f.name) ? "▤" : "▢"}</span><div><b>${esc(f.name)}</b><span>${f.made ? "Made by " + esc(a.name) + " · " : ""}${size(f.size || 0)}</span></div><button type="button" class="ghost small" data-dl="${esc(f.id)}" data-name="${esc(f.name)}">Download</button></div></div>`;
    // The blinking cursor goes at the end of the last line, not on a line of its own.
    const withCaret = (html) => { const c = '<i class="caret"></i>'; const m = html.match(/<\/(?:p|li|h4)>(?:<\/(?:ul|ol)>)?$/); return m ? html.slice(0, m.index) + c + html.slice(m.index) : html + c; };
    const bubble = (m, i) => {
      const agent = m.role === "agent", last = i === msgs.length - 1;
      const who = agent ? a.name : m.who === user.email ? "You" : m.who;
      const body = agent ? md(m.text) : `<p>${esc(m.text)}</p>`;
      return `<div class="msg ${agent ? "them" : "me"}" data-i="${i}"><span>${esc(who)}${m.at ? " · " + esc(when(m.at)) : ""}</span>
        ${m.text || !agent ? `<div class="bub">${m.streaming && !m.status ? withCaret(body) : body}</div>` : ""}
        ${m.status ? `<div class="bub status"><i class="spin"></i>${esc(m.status)}</div>` : ""}
        ${(m.files || []).map(fileCard).join("")}
        ${m.choices && m.choices.length ? `<div class="choices">${m.choices.map((c) => `<button type="button" class="ghost small" data-choice="${esc(c)}"${last && !busy ? "" : " disabled"}>${esc(c)}</button>`).join("")}</div>` : ""}
      </div>`;
    };
    const wire = (root) => {
      root.querySelectorAll("img[data-src]").forEach((img) => blobURL(call, img.dataset.src).then((u) => (img.src = u)).catch(() => img.classList.add("broken")));
      root.querySelectorAll("[data-dl]").forEach((b) => (b.onclick = async () => {
        b.disabled = true;
        try { const u = await blobURL(call, "/files/" + b.dataset.dl); const l = document.createElement("a"); l.href = u; l.download = b.dataset.name; document.body.appendChild(l); l.click(); l.remove(); }
        catch (_) { b.textContent = "Couldn't download"; }
        b.disabled = false;
      }));
      root.querySelectorAll("[data-slide]").forEach((b) => (b.onclick = () => showSlide(...b.dataset.slide.split("/"))));
      root.querySelectorAll("[data-choice]").forEach((b) => (b.onclick = () => sendMsg(b.dataset.choice, [])));
    };
    const showSlide = (fid, n, total) => {
      const dlg = slideBox(); n = Number(n); total = Number(total);
      const go = (k) => { n = Math.min(total, Math.max(1, k)); dlg.querySelector("span").textContent = `Slide ${n} of ${total}`; blobURL(call, `/files/${fid}/preview/${n}`).then((u) => (dlg.querySelector("img").src = u)); };
      dlg.querySelectorAll("[data-s]").forEach((b) => (b.onclick = () => go(n + Number(b.dataset.s))));
      dlg.onkeydown = (e) => { if (e.key === "ArrowRight") go(n + 1); if (e.key === "ArrowLeft") go(n - 1); };
      go(n); if (!dlg.open) dlg.showModal();
    };
    const draw = () => {
      log.innerHTML = msgs.length ? msgs.map(bubble).join("") : `<p class="empty">Ask ${esc(a.name)} anything about its work, or ask it for a slide deck.</p>`;
      wire(log); log.scrollTop = log.scrollHeight;
    };
    const redrawLast = () => {   // while streaming, only the last bubble changes
      const el = log.querySelector(`[data-i="${msgs.length - 1}"]`);
      if (!el) return draw();
      const nearBottom = log.scrollHeight - log.scrollTop - log.clientHeight < 80;
      el.outerHTML = bubble(msgs[msgs.length - 1], msgs.length - 1);
      wire(log.querySelector(`[data-i="${msgs.length - 1}"]`));
      if (nearBottom) log.scrollTop = log.scrollHeight;
    };
    async function openConvo(id) {
      cid = id; try { sessionStorage.setItem(skey, id); } catch (_) {}
      offer(null); drawConvos();
      if (!id) { msgs = []; draw(); return; }
      log.innerHTML = `<p class="empty">Loading…</p>`;
      try { msgs = (await call("/convos/" + id)).messages || []; draw(); }
      catch (err) { log.innerHTML = `<p class="err">${esc(err.message)}</p>`; }
    }
    const newConvo = async () => { if (busy) return; const c = (await call("/convos", { method: "POST", body: "{}" })).convo; convos.unshift(c); await openConvo(c.id); input.focus(); };
    $("newconvo").onclick = $("newconvo2").onclick = newConvo;
    $("convosel").onchange = (e) => openConvo(e.target.value);

    // --- attachments ---
    const drawChips = () => {
      $("chips").hidden = !pending.length;
      $("chips").innerHTML = pending.map((f, i) => `<span class="chip${f.error ? " bad" : ""}">${esc(f.name)} <em>${f.error ? esc(f.error) : f.id ? size(f.size) : "uploading…"}</em><button type="button" aria-label="Remove" data-rm="${i}">×</button></span>`).join("");
      $("chips").querySelectorAll("[data-rm]").forEach((b) => (b.onclick = () => { pending.splice(Number(b.dataset.rm), 1); drawChips(); }));
    };
    const upload = async (file) => {
      const item = { name: file.name, size: file.size };
      pending.push(item); drawChips();
      if (file.size > 10 * 1048576) { item.error = "over 10 MB"; return drawChips(); }
      try {
        const data = await new Promise((ok, bad) => { const r = new FileReader(); r.onload = () => ok(String(r.result).split(",")[1] || ""); r.onerror = bad; r.readAsDataURL(file); });
        Object.assign(item, (await call("/files", { method: "POST", body: JSON.stringify({ name: file.name, type: file.type, data }) })).file);
      } catch (err) { item.error = err.message || "couldn't upload"; }
      drawChips();
    };
    $("chatfile").onchange = (e) => { [...e.target.files].slice(0, 5 - pending.length).forEach(upload); e.target.value = ""; };
    const panel = $("chat");
    panel.ondragover = (e) => { e.preventDefault(); panel.classList.add("drop"); };
    panel.ondragleave = () => panel.classList.remove("drop");
    panel.ondrop = (e) => { e.preventDefault(); panel.classList.remove("drop"); [...e.dataTransfer.files].slice(0, 5 - pending.length).forEach(upload); };

    // --- sending, with the reply streamed in ---
    async function sendMsg(text, files) {
      if (busy) return;
      if (!cid) { const c = (await call("/convos", { method: "POST", body: "{}" })).convo; convos.unshift(c); cid = c.id; try { sessionStorage.setItem(skey, cid); } catch (_) {} }
      busy = true; send.disabled = true; offer(null);
      const me = { role: "person", who: user.email, text, at: now(), files }, them = { role: "agent", text: "", streaming: true, status: "Thinking…" };
      msgs.push(me, them); draw();
      try {
        const r = await call.raw(`/convos/${cid}/message`, { method: "POST", body: JSON.stringify({ text, files: files.map((f) => f.id), fileMetas: files }) });
        if (!r.ok) { const j = await r.json().catch(() => ({})); throw new Error(j.error || "Something went wrong."); }
        const reader = r.body.getReader(), dec = new TextDecoder();
        let buf = "", frame = 0;
        const paint = () => { if (!frame) frame = requestAnimationFrame(() => { frame = 0; redrawLast(); }); };
        for (;;) {
          const { value, done } = await reader.read();
          if (done) break;
          buf += dec.decode(value, { stream: true });
          let cut;
          while ((cut = buf.indexOf("\n\n")) >= 0) {
            const chunk = buf.slice(0, cut); buf = buf.slice(cut + 2);
            if (!chunk.startsWith("data:")) continue;
            const ev = JSON.parse(chunk.slice(5));
            if (ev.t === "text") { them.text += ev.d; them.status = ""; }
            else if (ev.t === "status") them.status = ev.d;
            else if (ev.t === "file") { them.status = ""; (them.files = them.files || []).push(ev.file); }
            else if (ev.t === "choices") them.choices = ev.choices;
            else if (ev.t === "rule") offer(ev.rule);
            else if (ev.t === "error") { them.text = "Not sent: " + ev.error; }
            else if (ev.t === "done") { Object.assign(them, ev.message, { streaming: false, status: "" }); }
            paint();
          }
        }
        if (them.streaming) { them.streaming = false; if (!them.text && !them.files) them.text = "The reply was cut off. Try again."; }
      } catch (err) { them.streaming = false; them.status = ""; them.text = "Not sent: " + err.message; }
      busy = false; send.disabled = false; draw(); input.focus();
      const c = convos.find((x) => x.id === cid);
      if (c) { c.updated = now(); if (!c.title) c.title = text.slice(0, 60); convos.sort((p, q) => q.updated - p.updated); drawConvos(); }
    }
    $("chatform").onsubmit = (e) => {
      e.preventDefault();
      if (pending.some((f) => !f.id && !f.error)) return;   // still uploading
      const text = input.value.trim(), files = pending.filter((f) => f.id);
      if (!text && !files.length) return;
      input.value = ""; input.style.height = ""; pending = []; drawChips();
      sendMsg(text, files);
    };
    input.onkeydown = (e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); $("chatform").requestSubmit(); } };
    const grow = () => { input.style.height = "auto"; input.style.height = Math.min(input.scrollHeight, 220) + "px"; };
    input.oninput = grow;

    // --- the + menu ---
    const plusBtn = $("plusbtn"), menu = $("plusmenu");
    const closeMenu = () => { menu.hidden = true; plusBtn.setAttribute("aria-expanded", "false"); };
    plusBtn.onclick = (e) => {
      e.stopPropagation();
      const open = menu.hidden;
      menu.hidden = !open; plusBtn.setAttribute("aria-expanded", String(open));
      if (open) menu.querySelector("button").focus();
    };
    menu.onkeydown = (e) => {
      const items = [...menu.querySelectorAll("button")], i = items.indexOf(document.activeElement);
      if (e.key === "ArrowDown") { e.preventDefault(); items[(i + 1) % items.length].focus(); }
      if (e.key === "ArrowUp") { e.preventDefault(); items[(i - 1 + items.length) % items.length].focus(); }
      if (e.key === "Escape") { closeMenu(); plusBtn.focus(); }
    };
    document.addEventListener("click", (e) => { if (!menu.hidden && !e.target.closest(".plus")) closeMenu(); });
    const prefill = (t) => { input.value = t; grow(); input.focus(); input.setSelectionRange(t.length, t.length); };
    menu.querySelectorAll("[data-plus]").forEach((b) => (b.onclick = () => {
      closeMenu();
      const k = b.dataset.plus;
      if (k === "files") $("chatfile").click();
      if (k === "deck") prefill("Make a short slide deck about ");
      if (k === "summary") sendMsg("Summarize what you handled today and anything that needs me.", []);
      if (k === "rule") prefill("From now on, ");
      if (k === "new") newConvo();
    }));
    drawConvos(); openConvo(cid);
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
    $("v-reports").innerHTML = `<div class="crumb"><b>Reports</b><span>One page a month per AI employee</span></div>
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
    $("v-report").innerHTML = `<div class="crumb noprint"><a href="#reports">Reports</a><i class="slash">/</i><b>${P.monthName(month)}</b><span class="sp"><button class="ghost" type="button" onclick="window.print()">Save as PDF</button></span></div>
      <div class="head rep"><div><h1>${P.monthName(month)} report for ${esc(data.client.name)}</h1><p>${esc(r.headline)}</p></div></div>
      <div class="kpis">
        ${kpi(P.fmt(t.hours), "hours saved", "")}${kpi(P.fmt(t.caught), "problems caught", "")}
        ${kpi("$" + P.fmt(t.value), "value of the time saved", "")}${kpi(P.fmt(t.done), "tasks done", "")}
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
    $("v-billing").innerHTML = `<div class="crumb"><b>Billing</b><span>Your plan includes a monthly allowance for AI use.</span></div>
      ${due ? `<div class="due-card"><div><span>Due ${esc(dueLbl(due.due_date))}</span><b>${P.money(due.amount_cents)}</b><span class="note" style="color:inherit">Invoice ${esc(due.number)} · ${esc(due.description)}${due.period ? ", " + esc(due.period) : ""}</span></div>
        ${due.hosted_url ? `<button data-pay="${esc(due.hosted_url)}">Pay invoice</button>` : `<span class="note" style="color:inherit">Payment details are on the emailed invoice.</span>`}</div>`
        : `<div class="due-card"><div><span>Nothing due</span><b>$0.00</b><span class="note" style="color:inherit">You're all paid up.</span></div></div>`}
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
    $("v-account").innerHTML = `<div class="crumb"><b>Account</b><span>Who at ${esc(data.client.name)} can sign in</span></div>
      <div class="panel" id="team"></div>
      <div class="panel"><h2>Your requests</h2>
        ${data.requests.length ? data.requests.slice(0, 10).map((q) => `<div class="req"><time>${esc(new Date(q.created_at).toLocaleString("en-US", { month: "short", day: "numeric" }))} · ${esc(name(q.agent_id))} · ${q.done ? "Done" : "Open"}</time>${esc(q.body)}</div>`).join("") : `<p class="empty">No requests yet. Use "Ask for a change" on any AI employee.</p>`}
      </div>
      <div class="panel"><h2>Need something else?</h2><p style="color:var(--soft)">Ask for a new task, a rule change, or a pause. A person answers every email, usually the same day.</p>
        <p style="margin-top:14px"><a class="btn" href="mailto:founder@calsteadstudios.com?subject=${encodeURIComponent(data.client.name + " portal")}">Email Gabe</a></p><p class="note" style="margin-top:10px">founder@calsteadstudios.com</p></div>`;
    team();
  }

  // ---------- the team: company admins manage their own people ----------
  const canTeam = () => !isDemo(data.client) && (admin || data.members.some((m) => m.user_id === user.id && m.role === "admin"));
  const roleName = (m) => (m.role === "admin" ? "Admin" : "Member");
  // One person per line: an email, or "Name, email", or "Name <email>".
  function parsePeople(text) {
    const good = [], bad = [];
    text.split(/[\n;]+/).map((l) => l.trim()).filter(Boolean).forEach((l) => {
      const m = l.match(/[^\s<>,()"']+@[^\s<>,()"']+\.[^\s<>,()"']+/);
      if (!m) { bad.push(l); return; }
      const name = l.replace(m[0], "").replace(/[<>()"',\t]+/g, " ").replace(/\s+/g, " ").trim();
      const email = m[0].toLowerCase();
      if (!good.some((g) => g.email === email)) good.push({ email, name });
    });
    return { good, bad };
  }
  function team(msg, bad) {
    const mine = canTeam(), el = $("team");
    el.innerHTML = `<h2>People <span class="note">${data.members.length} can sign in</span></h2>
      ${mine ? `<p class="note" style="margin-bottom:6px">Admins can add and remove people here. Members use the AI employees and see the same reports.</p>` : ""}
      <div class="tblwrap"><table class="team"><thead><tr><th>Name</th><th>Email</th><th>Role</th><th>Invoices</th><th>Signed in</th>${mine ? "<th></th>" : ""}</tr></thead><tbody>
      ${data.members.map((m) => `<tr><td><b>${esc(m.name || "—")}</b>${m.title ? `<span class="sub">${esc(m.title)}</span>` : ""}</td><td>${esc(m.email)}</td>
        <td>${mine ? `<select data-role="${esc(m.id)}" aria-label="Role for ${esc(m.email)}"><option value="member"${m.role !== "admin" ? " selected" : ""}>Member</option><option value="admin"${m.role === "admin" ? " selected" : ""}>Admin</option></select>` : roleName(m)}</td>
        <td>${mine ? `<label class="chk"><input type="checkbox" data-pay-ok="${esc(m.id)}"${m.can_pay ? " checked" : ""} aria-label="${esc(m.email)} can pay invoices"> Can pay</label>` : m.can_pay ? "Can pay" : "—"}</td>
        <td data-l="Signed in">${m.user_id ? "Yes" : '<span class="note">Not yet</span>'}</td>${mine ? `<td class="r"><button type="button" class="ghost small" data-rm="${esc(m.id)}">Remove</button></td>` : ""}</tr>`).join("")}
      </tbody></table></div>
      ${mine ? `<form id="teamadd" class="teamadd"><label for="people">Add people</label>
        <textarea id="people" rows="3" placeholder="One per line, for example:&#10;Marco Felt, marco@yourshop.com&#10;dana@yourshop.com" required></textarea>
        <div class="acts" style="margin-top:10px"><select id="peoplerole" aria-label="Role for the people you add"><option value="member">As members</option><option value="admin">As admins</option></select><button type="submit">Add to the team</button><button type="button" class="ghost" id="copyinvite">Copy invite message</button></div></form>` : `<p class="note" style="margin-top:12px">${isDemo(data.client) ? "Adding people is off in a demo." : "To add or remove someone, ask one of your admins."}</p>`}
      <p class="${bad ? "err" : "ok"}" id="teammsg" role="status"${msg ? "" : " hidden"}>${esc(msg || "")}</p>`;
    if (!mine) return;
    const again = async (work, done) => {
      let t = done, b = false;
      try { t = (await work()) || done; } catch (err) { t = err.message; b = true; }
      try { const d = await api.load(clientId); data.members = d.members; data.requests = d.requests; } catch (_) {}
      if (location.hash === "#account") { account(); team(t, b); }
    };
    const change = (m, p) => api.teamSave(clientId, { email: m.email, name: m.name, title: m.title, role: m.role || "member", can_pay: m.can_pay, ...p });
    const by = (id) => data.members.find((m) => m.id === id);
    el.querySelectorAll("[data-role]").forEach((s) => (s.onchange = () => { const m = by(s.dataset.role); s.disabled = true; again(() => change(m, { role: s.value }), `${m.name || m.email} is now ${s.value === "admin" ? "an admin" : "a member"}.`); }));
    el.querySelectorAll("[data-pay-ok]").forEach((c) => (c.onchange = () => { const m = by(c.dataset.payOk); c.disabled = true; again(() => change(m, { can_pay: c.checked }), "Saved."); }));
    el.querySelectorAll("[data-rm]").forEach((b) => (b.onclick = () => {
      const m = by(b.dataset.rm);
      if (b.dataset.sure !== "1") { b.dataset.sure = "1"; b.textContent = "Sure? Remove"; return; }
      b.disabled = true; again(() => api.teamRemove(m.id), `${m.name || m.email} can't sign in to this portal any more.`);
    }));
    $("teamadd").onsubmit = (e) => {
      e.preventDefault();
      const { good, bad: skipped } = parsePeople($("people").value), role = $("peoplerole").value;
      const dup = good.filter((p) => data.members.some((m) => m.email === p.email)), fresh = good.filter((p) => !dup.includes(p));
      e.target.querySelectorAll("button").forEach((b) => (b.disabled = true));
      again(async () => {
        const failed = [];
        for (const p of fresh) { try { await api.teamSave(clientId, { ...p, role, can_pay: false }); } catch (err) { failed.push(`${p.email} (${err.message})`); } }
        const n = fresh.length - failed.length;
        const t = [`Added ${n} ${n === 1 ? "person" : "people"}.`, dup.length ? `Already on the team: ${dup.map((p) => p.email).join(", ")}.` : "", skipped.length ? `No email found in: ${skipped.join(", ")}.` : "", failed.length ? `Not added: ${failed.join(", ")}.` : "", n ? "Send them the invite message so they know where to sign in." : ""].filter(Boolean).join(" ");
        if (!n) throw new Error(t);
        return t;
      });
    };
    $("copyinvite").onclick = async () => {
      const t = `You've been added to ${data.client.name}'s Calstead portal.\n\nSign in at ${location.origin}/portal/ with this email address. There's no password. We email you a code, and you type it in.`;
      try { await navigator.clipboard.writeText(t); $("copyinvite").textContent = "Copied"; } catch (_) { $("teammsg").textContent = t; $("teammsg").hidden = false; }
    };
  }

  function route() {
    if (clientId === ADMIN) {
      document.querySelectorAll(".view").forEach((s) => s.classList.toggle("on", s.id === "v-admin"));
      if (adminView) adminView.route(location.hash);
      return;
    }
    if (isAdminHash() && admin) { switchTo(ADMIN, location.hash); return; }
    if (!data) return;
    const h = location.hash.slice(1) || "overview";
    let v = "overview";
    const [ah, atab] = h.split("/"), chart = ah === "visual" && hasVisual();
    const agent = ah.startsWith("agent-") && data.agents.find((a) => "agent-" + a.id === ah);
    if (agent) { v = "agent"; agentView(agent, atab); }
    else if (chart) v = "visual";
    else if (/^report-\d{4}-\d{2}$/.test(h)) { v = "report"; report(h.slice(7)); }
    else if (["employees", "reports", "billing", "account"].includes(h)) { v = h; ({ employees, reports, billing, account })[h](); }
    else overview();
    document.querySelectorAll(".view").forEach((s) => s.classList.toggle("on", s.id === "v-" + v));
    const nav = v === "agent" ? "employees" : v === "report" ? "reports" : v;
    document.querySelectorAll("aside a[data-v]").forEach((l) => l.classList.toggle("cur", l.dataset.v === nav));
    if (chart) window.VisualCenter.show($("v-visual"), h.split("/").slice(1), visualLink);   // after its section is on screen, so it can measure
    window.scrollTo(0, 0);
  }
  window.addEventListener("hashchange", route);

  start().catch((err) => { showOnly("login"); $("loginerr").textContent = err.message; $("loginerr").hidden = false; });
})();
