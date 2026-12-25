// Outreach: the companies Calstead wants as clients. One card each, with who to write to,
// what was sent, and when to follow up. Loaded by admin.js, for a Calstead admin only.
// Nothing here sends email: it opens a filled-in Gmail window, and Gabe presses send.
// Follow-up dates are worked out by the database (migration 0008), so a row Claude adds
// gets the same reminders as one added here.
window.PortalOutreach = { make({ api, root, drawNav }) {
  const P = window.Portal, D = P.dates, esc = P.esc;
  const $ = (id) => document.getElementById(id);
  const STAGES = [["target", "To contact"], ["contacted", "Contacted"], ["replied", "Replied"], ["meeting", "In talks"], ["trial", "Free month"], ["won", "Won"], ["lost", "Not now"]];
  const KINDS = [["email", "Email sent"], ["reply", "They replied"], ["call", "Call"], ["meeting", "Meeting"], ["deck", "Deck sent"], ["video", "Video sent"], ["note", "Note"]];
  const INDUSTRIES = [["", "Every industry"], ["332322,332313", "Sheet metal and plate"], ["332312", "Structural steel"], ["3327%", "Machine shops"], ["332119,33211%,3315%", "Stamping, forging, foundries"], ["3324%", "Tanks and boilers"], ["3335%", "Molds, tools and dies"], ["332321,332323", "Doors, windows, railings"], ["333%", "Machinery makers"], ["334%,335%", "Electronics and electrical"], ["326%", "Plastics and rubber"], ["321%,337%", "Wood, cabinets, furniture"], ["323%", "Printing"], ["311%,312%", "Food and drink"], ["327%", "Concrete, glass, stone"]];
  const STATES = "AL AK AZ AR CA CO CT DE DC FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY NC ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY".split(" ");
  let board = [], words = null, open = null, page = "", showAll = {}, find = { q: "", state: "", kind: "", min: 20, max: 250, all: false, skip: 0 };

  // ---------- data ----------
  function live(sb) {
    const ok = ({ data, error }) => { if (error) throw new Error(error.message); return data; };
    return {
      async board() {
        const out = [];
        for (let from = 0; ; from += 1000) {
          const rows = ok(await sb.from("crm_board").select("*").order("priority").order("name").order("id").range(from, from + 999));
          out.push(...rows); if (rows.length < 1000) return out;
        }
      },
      async words() {
        const [t, s] = await Promise.all([sb.from("crm_templates").select("*"), sb.from("crm_settings").select("*").single()]);
        return { templates: ok(t), ...ok(s) };
      },
      async company(id) {
        const q = (t) => sb.from(t).select("*").eq("company_id", id);
        const [contacts, followups, activity] = (await Promise.all([q("crm_contacts").order("created_at"), q("crm_followups").order("due"), q("crm_activity").order("at", { ascending: false })])).map(ok);
        return { contacts, followups, activity };
      },
      async save(t, row) {
        const { id, ...r } = row;
        return ok(await (id ? sb.from("crm_" + t).update(r).eq("id", id) : sb.from("crm_" + t).insert(r)).select().single());
      },
      async remove(t, id) { ok(await sb.from("crm_" + t).delete().eq("id", id)); },
      async noThanks(id) { ok(await sb.rpc("crm_no_thanks", { p_company: id })); },
      async find(f) { return ok(await sb.rpc("crm_find", { q: f.q, p_state: f.state || null, p_kind: f.kind || null, p_min: f.min, p_max: f.max, p_all: f.all, p_skip: f.skip })); },
      // Loads Calstead's starting file, once: the manufacturer list, the companies already in hand, and the email wording.
      // It runs on the admin's own sign-in. If it stops halfway, choosing the file again carries on.
      async load(file, tell) {
        const f = JSON.parse(await file.text()), m = f.market;
        if (!m || !Array.isArray(m.columns) || !Array.isArray(m.rows) || !Array.isArray(f.companies) || !f.footer) throw new Error("That isn't the outreach file.");
        for (let i = 0; i < m.rows.length; i += 1000) {
          ok(await sb.from("crm_market").upsert(m.rows.slice(i, i + 1000).map((r) => Object.fromEntries(m.columns.map((c, k) => [c, r[k]])))));
          tell(`${P.fmt(Math.min(i + 1000, m.rows.length))} of ${P.fmt(m.rows.length)} manufacturers`);
        }
        const have = new Set(ok(await sb.from("crm_companies").select("name")).map((c) => c.name));
        for (const { contacts, log, follow, ...c } of f.companies) {
          if (have.has(c.name)) continue;
          const { id } = ok(await sb.from("crm_companies").insert(c).select("id").single());
          try {
            for (const x of contacts) ok(await sb.from("crm_contacts").insert({ ...x, company_id: id }));
            for (const x of log) ok(await sb.from("crm_activity").insert({ ...x, company_id: id }));   // in order: a first email sets the reminders
            for (const x of follow) ok(await sb.from("crm_followups").insert({ ...x, company_id: id }));
          } catch (err) { await sb.from("crm_companies").delete().eq("id", id); throw err; }
          tell("Adding " + c.name);
        }
        ok(await sb.from("crm_templates").upsert(f.templates));
        ok(await sb.from("crm_settings").update({ footer: f.footer, pitches: f.pitches }).eq("id", 1));   // last, so it marks the load as finished
      },
      async add(id) { return ok(await sb.rpc("crm_add_from_market", { p_id: id })); },
    };
  }
  // Made-up companies for /portal/?demo=admin.
  function demo() {
    const t = D.today(), db = { companies: [], contacts: [], followups: [], activity: [] };
    let n = 0; const uid = () => "d" + ++n, at = (d) => D.addDays(t, d) + "T15:00:00Z";
    const wk = (d) => { const w = D.parse(d).getDay(); return D.addDays(d, w === 6 ? 2 : w === 0 ? 1 : 0); };
    const act = (r) => {
      const row = { id: uid(), at: new Date().toISOString(), draft: false, subject: "", body: "", ...r }, c = db.companies.find((x) => x.id === r.company_id), day = row.at.slice(0, 10);
      db.activity.unshift(row); if (row.draft) return row;
      const mine = () => db.followups.filter((f) => f.company_id === c.id && f.status === "open").sort((a, b) => (a.due > b.due ? 1 : -1));
      if (row.kind === "reply") { mine().forEach((f) => (f.status = "skipped")); db.followups.push({ id: uid(), company_id: c.id, due: t, step: 0, label: "Answer their reply", status: "open" }); if (["target", "contacted", "lost"].includes(c.stage)) c.stage = "replied"; }
      if (row.kind === "meeting") { mine().forEach((f) => f.step && (f.status = "skipped")); if (["target", "contacted", "replied"].includes(c.stage)) c.stage = "meeting"; }
      if (["email", "call"].includes(row.kind)) {
        const f = mine().find((x) => (row.followup_id ? x.id === row.followup_id : x.due <= D.addDays(day, 1)));
        if (f) f.status = "done";
        else if (row.kind === "email" && !mine().length && ["target", "contacted"].includes(c.stage)) [3, 7, 14].forEach((d, i) => db.followups.push({ id: uid(), company_id: c.id, due: wk(D.addDays(day, d)), step: i + 1, label: `Follow-up ${i + 1} of 3`, status: "open" }));
        if (row.kind === "email" && c.stage === "target") c.stage = "contacted";
      }
      return row;
    };
    const mk = (name, city, state, staff, pitch, priority, about, email, extra = {}) => {
      const c = { id: uid(), name, city, state, staff, pitch, priority, about, stage: "target", website: name.toLowerCase().replace(/[^a-z]/g, "") + ".example", industry: "Sheet Metal Work", monthly: 750, source: "Demo", do_not_contact: false, ...extra };
      db.companies.push(c); if (email) db.contacts.push({ id: uid(), company_id: c.id, email, name: null, note: "Published on their website" }); return c;
    };
    [["Alder Creek Metals", "Rockford", "IL", 62, -5], ["Bluestem Fabrication", "Salina", "KS", 48, -8], ["Copper Fork Welding", "Dayton", "OH", 90, -3]].forEach(([a, b, c, d, w]) => { const x = mk(a, b, c, d, "Drawing reader", 1, "Its quote page asks customers to email drawings.", "sales@" + a.toLowerCase().replace(/[^a-z]/g, "") + ".example"); act({ company_id: x.id, kind: "email", at: at(w), subject: "Quote-ready in minutes: a drawing reader for " + a, body: "Hello!" }); });
    const r = mk("Driftless Steel", "La Crosse", "WI", 75, "Steel bid reader", 1, "Structural steel for schools and clinics.", "bids@driftless.example"); act({ company_id: r.id, kind: "email", at: at(-6), subject: "From bid package to takeoff in minutes" }); act({ company_id: r.id, kind: "reply", at: at(0), subject: "Can you show us?", body: "Interested. Can it read addenda?" });
    const m = mk("Elm Street Signs", "Moline", "IL", 35, "Permit packet builder", 2, "Files a permit for every sign it hangs.", "hello@elmstreet.example"); act({ company_id: m.id, kind: "meeting", at: at(-1), subject: "Intro call" });
    [["Fox Hollow Machine", "Erie", "PA"], ["Granite State Tanks", "Keene", "NH"], ["High Plains Panel", "Amarillo", "TX"]].forEach(([a, b, c], i) => mk(a, b, c, 55 + i * 20, "Drawing reader", i + 1, "Found in the manufacturer list.", i ? null : "quotes@foxhollow.example"));
    const market = [["Ironwood Sheet Metal", "Tulsa", "OK", 84], ["Juniper Plate & Weld", "Boise", "ID", 66], ["Kestrel Fabricating", "Akron", "OH", 118]].map(([name, city, state, staff], i) => ({ id: i + 1, name, city, state, staff, staff_year: 2020, industry: "Sheet Metal Work", website: name.split(" ")[0].toLowerCase() + ".example", site_ok: true, phone: null, status: "Found in current map data", score: 96 - i, company_id: null, total: 3 }));
    return {
      async board() {
        return db.companies.map((c) => {
          const p = db.contacts.filter((x) => x.company_id === c.id).sort((a, b) => !a.email - !b.email)[0] || {}, f = db.followups.filter((x) => x.company_id === c.id && x.status === "open").sort((a, b) => (a.due > b.due ? 1 : -1))[0] || {}, a = db.activity.filter((x) => x.company_id === c.id), l = a.filter((x) => !x.draft).sort((x, y) => (x.at < y.at ? 1 : -1))[0] || {};
          return { ...c, contact_email: p.email, contact_name: p.name, followup_id: f.id, next_due: f.due, next_step: f.step, next_label: f.label, last_at: l.at, last_kind: l.kind, emails_sent: a.filter((x) => x.kind === "email" && !x.draft).length, drafts: a.filter((x) => x.draft).length };
        }).sort((a, b) => a.priority - b.priority || (a.name > b.name ? 1 : -1));
      },
      async words() { return { footer: "Your name\nYour company\n\nYour mailing address\nNot useful? Reply \"no thanks\" and I won't write again.", pitches: { "*": { tool: "tool", subject: "An idea for {company}", does: "It takes the slow part of quoting off your team.", proof: "" } }, templates: [0, 1, 2, 3].map((step) => ({ step, subject: step ? "Following up on the {tool} for {company}" : "{subject0}", body: "Hello!\n\nThis is a made-up email for {company}. {tooldoes}" })) }; },
      async company(id) { const f = (k) => db[k].filter((x) => x.company_id === id); return { contacts: f("contacts"), followups: f("followups"), activity: f("activity").sort((x, y) => (x.at < y.at ? 1 : -1)) }; },
      async save(t, row) {
        if (t === "activity" && !row.id) return act(row);
        const l = db[t], old = l.find((x) => x.id === row.id);
        if (old) { Object.assign(old, row); if (t === "companies" && ["won", "lost"].includes(old.stage)) db.followups.forEach((f) => f.company_id === old.id && f.status === "open" && (f.status = "skipped")); return old; }
        const r2 = { status: "open", step: 0, stage: "target", priority: 2, about: "", source: "Added by hand", ...row, id: uid() }; l.push(r2); return r2;
      },
      async remove(t, id) { db[t] = db[t].filter((x) => x.id !== id); },
      async noThanks(id) { const c = db.companies.find((x) => x.id === id); c.do_not_contact = true; await this.save("companies", { id, stage: "lost" }); },
      async find(f) { const q = f.q.trim().toLowerCase(); return market.filter((m) => (!q || (m.name + m.city + m.industry).toLowerCase().includes(q)) && (!f.state || m.state === f.state) && m.staff >= f.min && m.staff <= f.max); },
      async add(id) { const m = market.find((x) => x.id === id), c = mk(m.name, m.city, m.state, m.staff, "Drawing reader", 2, "", null, { source: "US manufacturer database" }); m.company_id = c.id; return c.id; },
    };
  }
  const db = api.demo ? demo() : live(api.sb);

  // ---------- small parts ----------
  const stageName = (k) => (STAGES.find((s) => s[0] === k) || [k, k])[1];
  const opts = (list, v) => list.map(([k, t]) => `<option value="${esc(k)}"${String(k) === String(v ?? "") ? " selected" : ""}>${esc(t)}</option>`).join("");
  const place = (c) => [[c.city, c.state].filter(Boolean).join(", "), c.staff ? "about " + P.fmt(c.staff) + " people" : ""].filter(Boolean).join(" · ");
  const site = (w) => { const h = String(w || "").replace(/^https?:\/\//, "").replace(/\/$/, ""); return /^[\w.-]+\.[a-z]{2,}(\/\S*)?$/i.test(h) ? `<a href="https://${esc(h)}" target="_blank" rel="noopener noreferrer">${esc(h)}</a>` : esc(h); };
  const days = (d) => Math.round((D.parse(d) - D.parse(D.today())) / 864e5);
  function dueText(d) {
    const n = days(d);
    if (n < 0) return n === -1 ? "1 day late" : -n + " days late";
    if (n === 0) return "Today"; if (n === 1) return "Tomorrow";
    return D.parse(d).toLocaleString("en-US", { weekday: "short", month: "short", day: "numeric" });
  }
  const dueTag = (d) => `<span class="s ${days(d) < 0 ? "er" : days(d) === 0 ? "wa" : "mu"}">${esc(dueText(d))}</span>`;
  const dayText = (t) => new Date(t).toLocaleDateString("en-US", { month: "short", day: "numeric" });
  const isOpen = (c) => !["won", "lost"].includes(c.stage);
  const dueNow = () => board.filter((c) => c.next_due && isOpen(c) && days(c.next_due) <= 0).length;
  async function reload() { board = await db.board(); drawNav(); }
  function fail(err) { const e = $("crmerr"); if (e) { e.textContent = err.message; e.hidden = false; e.scrollIntoView({ block: "nearest" }); } else root.insertAdjacentHTML("afterbegin", `<p class="err" id="crmerr" role="alert">${esc(err.message)}</p>`); }
  const errLine = `<p class="err" id="crmerr" role="alert" hidden></p>`;

  // ---------- board ----------
  function card(c) {
    const bits = [];
    if (c.do_not_contact || c.opted_out) bits.push(`<span class="s er">Said no thanks</span>`);
    else if (c.next_due && isOpen(c)) bits.push(`${dueTag(c.next_due)}<span class="note">${esc(c.next_label)}</span>`);
    else if (c.drafts) bits.push(`<span class="s ru">Draft ready</span>`);
    else if (c.stage === "target" && !c.contact_email) bits.push(`<span class="note">Needs an email address</span>`);
    return `<li><a class="ccard${c.priority === 1 ? " top" : ""}" href="#admin/company-${esc(c.id)}" draggable="true" data-card="${esc(c.id)}"><b>${esc(c.name)}</b><span class="note">${esc(place(c))}</span>${c.pitch ? `<span class="cpitch">${esc(c.pitch)}</span>` : ""}${bits.length ? `<span class="cfoot">${bits.join("")}</span>` : ""}</a></li>`;
  }
  function columns() {
    const q = ($("crmq") ? $("crmq").value : "").trim().toLowerCase();
    const hit = (c) => !q || [c.name, c.city, c.state, c.pitch, c.industry, c.contact_email, c.contact_name, c.source].join(" ").toLowerCase().includes(q);
    const rows = board.filter(hit);
    $("crmcols").innerHTML = STAGES.map(([k, t]) => {
      const all = rows.filter((c) => c.stage === k).sort((a, b) => (a.next_due || "9").localeCompare(b.next_due || "9") || a.priority - b.priority || !a.contact_email - !b.contact_email), some = showAll[k] || q ? all : all.slice(0, 8);
      return `<section class="ccol" data-stage="${k}"><h2>${t}<span>${all.length}</span></h2>${all.length ? `<ul>${some.map(card).join("")}</ul>` : `<p class="note cnone">None</p>`}${some.length < all.length ? `<button type="button" class="ghost small" data-more="${k}">Show all ${all.length}</button>` : ""}</section>`;
    }).join("");
  }
  function dueList() {
    const soon = board.filter((c) => c.next_due && isOpen(c) && days(c.next_due) <= 7).sort((a, b) => a.next_due.localeCompare(b.next_due) || a.priority - b.priority), some = showAll.due ? soon : soon.slice(0, 6);
    return `<div class="pn"><div class="ph">Follow-ups this week<span>${soon.length ? `${dueNow()} due now, ${soon.length} in all` : "Nothing due"}</span></div>
      ${soon.length ? `<div class="tblwrap"><table class="adm crmdue">${some.map((c) => `<tr class="go" data-go="#admin/company-${esc(c.id)}"><td><b>${esc(c.name)}</b><span class="sub">${esc(c.contact_email || c.contact_name || "No contact yet")}</span></td><td>${esc(c.next_label)}</td><td>${dueTag(c.next_due)}</td>
        <td class="btns"><a class="btn small" href="#admin/company-${esc(c.id)}/write">Write it</a> <button type="button" class="ghost small" data-sent="${esc(c.id)}">Already sent</button> <button type="button" class="ghost small" data-snooze="${esc(c.id)}">Wait 3 days</button></td></tr>`).join("")}</table></div>${some.length < soon.length ? `<p class="crmmore"><button type="button" class="ghost small" data-more="due">Show all ${soon.length}</button></p>` : ""}` : `<p class="empty">No follow-ups due in the next 7 days.</p>`}</div>`;
  }
  function boardPage() {
    const n = (...k) => board.filter((c) => k.includes(c.stage)).length, cell = (k, v, s) => `<div><span class="k">${k}</span><b>${v}</b><small>${esc(s)}</small></div>`;
    const ready = board.filter((c) => c.stage === "target" && c.contact_email && !c.do_not_contact && !c.opted_out).length;
    root.innerHTML = `<div class="crumb"><b>Outreach</b><span class="sp"><a class="btn ghost" href="#admin/find">Find companies</a><button type="button" data-newco>Add company</button></span></div>
      <div class="pad">${errLine}
        <div class="strip">${cell("Follow-ups due", dueNow(), "today or late")}${cell("Waiting on a reply", n("contacted"), "emailed so far")}${cell("Talking", n("replied", "meeting", "trial"), "replied, in talks or free month")}${cell("Won", n("won"), "paying clients")}${cell("Ready to email", ready, `of ${n("target")} to contact`)}</div>
        ${words && !words.footer ? `<div class="panel" style="margin:0"><h2>Load your list</h2><p>Choose the outreach file from the project's Library. It fills this page with your companies, emails and reminders, and the search with US manufacturers. It takes about a minute.</p><label for="crmfile">Outreach file</label><input id="crmfile" type="file" accept=".json,application/json"><p class="note" id="crmload" role="status"></p></div>` : ""}
        ${dueList()}
        <div class="crmbar"><label class="vh" for="crmq">Search your companies</label><input id="crmq" type="search" placeholder="Search your companies"><span class="note">Drag a card to change its stage. A purple edge marks a top pick.</span></div>
        <div class="ccols" id="crmcols"></div>
      </div>`;
    columns(); $("crmq").oninput = columns;
  }

  // ---------- one company ----------
  function fill(c, step) {
    const t = words.templates.find((x) => x.step === step) || { subject: "", body: "" }, p = words.pitches[c.pitch] || words.pitches["*"] || {};
    const put = (s) => s.replace(/\{subject0\}/g, p.subject || "").replace(/\{tooldoes\}/g, p.does || "").replace(/\{proof\}/g, p.proof || "").replace(/\{tool\}/g, p.tool || "tool").replace(/\{company\}/g, c.name);
    return { subject: put(t.subject), body: put(t.body).replace(/\n{3,}/g, "\n\n").trim() + "\n\n" + words.footer };
  }
  const stepOf = (c) => (c.emails_sent ? Math.min(3, c.next_step || c.emails_sent) : 0);
  function writer(c) {
    if (c.do_not_contact || c.opted_out) return `<div class="panel stop"><h2>Don't write to them</h2><p>They said no thanks. Their address is on the list no Calstead email goes to.</p></div>`;
    const to = open.contacts.filter((x) => x.email);
    if (!to.length) return `<div class="panel"><h2>Write an email</h2><p class="note">There's no email address yet. Add one under People, using an address they publish themselves.</p></div>`;
    const w = fill(c, stepOf(c));
    return `<div class="panel" id="writer"><h2>${["First email", "Follow-up 1 (day 3)", "Follow-up 2 (day 7)", "Follow-up 3 (day 14)"][stepOf(c)]}</h2>
      ${c.watch_out ? `<p class="crmwatch"><b>Before you write:</b> ${esc(c.watch_out)}</p>` : ""}
      <div class="crmgrid"><div><label for="wto">To</label><select id="wto">${to.map((x) => `<option value="${esc(x.email)}">${esc(x.name ? `${x.name} (${x.email})` : x.email)}</option>`).join("")}</select></div>
      <div><label for="wstep">Start from</label><select id="wstep">${opts([[0, "First email"], [1, "Day 3 follow-up"], [2, "Day 7 follow-up"], [3, "Day 14, last note"]], stepOf(c))}</select></div></div>
      <label for="wsub">Subject</label><input id="wsub" value="${esc(w.subject)}"><label for="wbody">Email</label><textarea id="wbody" rows="16">${esc(w.body)}</textarea>
      <div class="acts"><button type="button" data-gmail>Open in Gmail</button><button type="button" class="ghost" data-copy>Copy</button><button type="button" class="ghost" data-isent>I sent it</button></div>
      <p class="note">Nothing goes out until you press send in Gmail. Then press "I sent it" so the next reminder is set.</p></div>`;
  }
  function timeline() {
    const icon = { email: "Email", reply: "Reply", call: "Call", meeting: "Meeting", deck: "Deck", video: "Video", note: "Note" };
    return open.activity.length ? `<ol class="crmlog">${open.activity.map((a) => `<li class="k-${esc(a.kind)}"><div class="lh"><b>${a.draft ? "Draft, not sent" : icon[a.kind]}</b><span class="note">${esc(dayText(a.at))}${a.to_email ? " · " + (a.kind === "reply" ? "" : "to ") + esc(a.to_email) : ""}</span>
      <span class="sp">${a.link ? `<a href="${esc(/^https?:\/\//.test(a.link) ? a.link : "#")}" target="_blank" rel="noopener noreferrer">Open</a>` : ""}${a.draft ? `<button type="button" class="linkbtn" data-draftsent="${esc(a.id)}">I sent this</button>` : ""}<button type="button" class="linkbtn" data-rm="activity" data-id="${esc(a.id)}">Delete</button></span></div>
      ${a.subject ? `<p>${esc(a.subject)}</p>` : ""}${a.body ? (a.body.length > 220 ? `<details><summary>${esc(a.body.slice(0, 110).trim())}…</summary><pre>${esc(a.body)}</pre></details>` : `<pre>${esc(a.body)}</pre>`) : ""}</li>`).join("")}</ol>` : `<p class="empty">Nothing sent or logged yet.</p>`;
  }
  async function companyPage(id, sub) {
    if (id === "new") {
      open = null;
      root.innerHTML = `<div class="crumb"><a href="#admin/outreach">Outreach</a><i class="slash">/</i><b>Add a company</b></div><div class="pad">${errLine}<div class="panel" style="margin:0">${details({ stage: "target", priority: 2 })}</div></div>`;
      return;
    }
    if (!open || open.id !== id) root.innerHTML = `<p class="empty">Loading…</p>`;
    const [d, w] = await Promise.all([db.company(id), words || db.words()]); words = w;
    if (page !== "company-" + id) return;
    const c = board.find((x) => x.id === id); open = { id, ...d };
    const next = open.followups.filter((f) => f.status === "open"), done = open.followups.filter((f) => f.status !== "open");
    root.innerHTML = `<div class="crumb"><a href="#admin/outreach">Outreach</a><i class="slash">/</i><b>${esc(c.name)}</b><span class="sp"><label class="vh" for="cstage">Stage</label><select id="cstage">${opts(STAGES, c.stage)}</select></span></div>
      <div class="pad">${errLine}<div class="crmtwo"><div>
        ${isOpen(c) || c.do_not_contact ? writer(c) : ""}
        <div class="panel"><h2>Log something</h2><form id="logform"><div class="crmgrid"><div><label for="lkind">What happened</label><select id="lkind">${opts(KINDS, "reply")}</select></div><div><label for="lday">When</label><input id="lday" type="date" value="${D.today()}" max="${D.today()}" required></div></div>
          <label for="ltext">Notes or what they said</label><textarea id="ltext" rows="3"></textarea><label for="llink">Link (optional)</label><input id="llink" type="url" placeholder="https://"><div class="acts"><button type="submit">Add to the log</button></div></form></div>
        <div class="panel"><h2>Sent and received</h2>${timeline()}</div>
      </div><div>
        <div class="panel"><h2>About them</h2><p>${esc(c.about) || '<span class="note">No notes yet.</span>'}</p><dl class="crmdl">${[["Where", esc([c.city, c.state].filter(Boolean).join(", "))], ["People", c.staff ? "About " + P.fmt(c.staff) : ""], ["Industry", esc(c.industry)], ["Website", site(c.website)], ["Phone", esc(c.phone)], ["Pitch", esc(c.pitch)], ["Worth", c.monthly ? "$" + P.fmt(c.monthly) + " a month" : ""], ["Watch out", esc(c.watch_out)], ["Found in", esc(c.source)]].filter((x) => x[1]).map(([k, v]) => `<dt>${k}</dt><dd>${v}</dd>`).join("")}</dl>
          <details class="crmedit"><summary>Edit details</summary>${details(c)}</details></div>
        <div class="panel"><h2>People</h2>${open.contacts.map((p) => `<div class="crmperson"><b>${esc(p.name || p.email || p.phone || p.title)}</b>${[p.title, p.name && p.email, (p.name || p.email) && p.phone, p.note].filter(Boolean).map((x) => `<span class="note">${esc(x)}</span>`).join("")}<button type="button" class="linkbtn" data-rm="contacts" data-id="${esc(p.id)}">Remove</button></div>`).join("") || `<p class="note">Nobody yet.</p>`}
          <details class="crmedit"><summary>Add a person</summary><form id="personform"><label for="pname">Name</label><input id="pname"><label for="ptitle">Job title</label><input id="ptitle"><label for="pemail">Email</label><input id="pemail" type="email"><label for="pphone">Phone</label><input id="pphone" type="tel"><label for="pnote">Where you found it</label><input id="pnote"><div class="acts"><button type="submit">Add</button></div></form></details></div>
        <div class="panel"><h2>Follow-ups</h2>${next.map((f) => `<div class="crmperson"><b>${esc(f.label)}</b>${dueTag(f.due)}<button type="button" class="linkbtn" data-fdone="${esc(f.id)}">Done</button><button type="button" class="linkbtn" data-fskip="${esc(f.id)}">Skip</button></div>`).join("") || `<p class="note">None planned. Logging a first email sets reminders for day 3, 7 and 14.</p>`}
          ${done.length ? `<p class="note">${done.filter((f) => f.status === "done").length} done, ${done.filter((f) => f.status === "skipped").length} skipped</p>` : ""}
          <details class="crmedit"><summary>Add a reminder</summary><form id="remform"><label for="rdue">Date</label><input id="rdue" type="date" min="${D.today()}" value="${D.addDays(D.today(), 7)}" required><label for="rlabel">About what</label><input id="rlabel" placeholder="Call about the trial"><div class="acts"><button type="submit">Add</button></div></form></details></div>
        ${c.do_not_contact ? "" : `<div class="panel"><h2>They said no thanks</h2><p class="note">Stops every reminder and puts their addresses on the do-not-email list for good.</p><div class="acts"><button type="button" class="ghost" data-nothanks>Stop contacting them</button></div></div>`}
      </div></div></div>`;
    if (sub === "write" && $("writer")) $("writer").scrollIntoView({ block: "start" });
  }
  function details(c) {
    const f = (k, l, type = "text") => `<div><label for="d-${k}">${l}</label><input id="d-${k}" type="${type}"${type === "number" ? ' min="0"' : ""}${k === "name" ? " required maxlength=200" : ""} value="${esc(c[k])}"></div>`;
    return `<form id="detform"><div class="crmgrid">${f("name", "Company")}${f("website", "Website")}${f("city", "City")}<div><label for="d-state">State</label><select id="d-state">${opts([["", "Pick one"], ...STATES.map((s) => [s, s])], c.state)}</select></div>${f("phone", "Phone", "tel")}${f("industry", "Industry")}${f("staff", "People", "number")}${f("monthly", "Worth a month ($)", "number")}
      <div><label for="d-pitch">Pitch</label><input id="d-pitch" list="pitches" value="${esc(c.pitch)}"><datalist id="pitches">${[...new Set(board.map((x) => x.pitch).filter(Boolean))].map((x) => `<option value="${esc(x)}">`).join("")}</datalist></div>
      <div><label for="d-priority">Priority</label><select id="d-priority">${opts([[1, "Top pick"], [2, "Good"], [3, "Maybe"]], c.priority)}</select></div></div>
      <label for="d-about">About them</label><textarea id="d-about" rows="3">${esc(c.about)}</textarea><label for="d-watch_out">Watch out for</label><input id="d-watch_out" value="${esc(c.watch_out)}"><div class="acts"><button type="submit">Save</button></div></form>`;
  }

  // ---------- find companies ----------
  let last = [];
  async function findPage() {
    root.innerHTML = `<div class="crumb"><a href="#admin/outreach">Outreach</a><i class="slash">/</i><b>Find companies</b></div><div class="pad">${errLine}
      <form class="panel crmfind" id="findform"><div class="wide"><label for="fq">Name, city or what they make</label><input id="fq" type="search" value="${esc(find.q)}"></div><div><label for="fkind">Industry</label><select id="fkind">${opts(INDUSTRIES, find.kind)}</select></div><div><label for="fstate">State</label><select id="fstate">${opts([["", "All states"], ...STATES.map((s) => [s, s])], find.state)}</select></div>
        <div><label for="fsize">People</label><select id="fsize">${opts([["20-250", "20 to 250"], ["20-49", "20 to 49"], ["50-99", "50 to 99"], ["100-250", "100 to 250"]], find.min + "-" + find.max)}</select></div><div><button type="submit">Search</button></div>
        <label class="check wide" for="fall"><input type="checkbox" id="fall"${find.all ? " checked" : ""}> Also show closed, defense and ruled-out companies</label></form>
      <div class="pn"><div class="ph">US manufacturers<span id="fcount"></span></div><div id="fres"><p class="empty">Searching…</p></div></div>
      <p class="note">Best on-paper targets come first. The fit score weighs whether they quote from customer drawings, their size, and whether they still show up on current maps. Headcounts come from 2020 and 2021 loan records, so check a company's site before writing. Emails aren't in this list.</p></div>`;
    ["fkind", "fstate", "fsize", "fall"].forEach((i) => ($(i).onchange = () => search(0)));
    await search(find.skip);
  }
  let turn = 0;
  async function search(skip) {
    const [min, max] = $("fsize").value.split("-").map(Number), me = ++turn;
    find = { q: $("fq").value, state: $("fstate").value, kind: $("fkind").value, min, max, all: $("fall").checked, skip };
    try {
      const rows = await db.find(find); if (me !== turn || !$("fres")) return;
      last = rows; const total = rows.length ? Number(rows[0].total) : 0;
      $("fcount").textContent = P.fmt(total) + (total === 1 ? " match" : " matches");
      $("fres").innerHTML = rows.length ? `<div class="tblwrap"><table class="adm"><thead><tr><th>Company</th><th>Industry</th><th class="r">People</th><th class="r">Fit</th><th></th></tr></thead><tbody>${rows.map((m) => `<tr><td><b>${esc(m.name)}</b><span class="sub">${esc([m.city, m.state].filter(Boolean).join(", "))}${m.website ? " · " + site(m.website) + (m.site_ok ? "" : " (check it's theirs)") : ""}</span>${m.skip_reason || m.defense || /closed|charged/.test(m.status || "") ? `<span class="s wa">${esc(m.skip_reason || (m.defense ? "May do defense work" : m.status))}</span>` : ""}</td><td>${esc(m.industry)}</td><td class="num" data-l="People">${esc(m.staff)}</td><td class="num" data-l="Fit">${esc(m.score)}</td>
        <td class="btns">${m.company_id ? `<a class="btn ghost small" href="#admin/company-${esc(m.company_id)}">On your board</a>` : `<button type="button" class="small" data-addmk="${esc(m.id)}">Add to board</button>`}</td></tr>`).join("")}</tbody></table></div>
        <p class="crmmore">${skip ? `<button type="button" class="ghost small" data-skip="${skip - 50}">Previous 50</button>` : ""} <span class="note">${P.fmt(skip + 1)} to ${P.fmt(skip + rows.length)}</span> ${skip + rows.length < total ? `<button type="button" class="ghost small" data-skip="${skip + 50}">Next 50</button>` : ""}</p>` : `<p class="empty">No matches. Try fewer filters.</p>`;
    } catch (err) { if (me === turn) fail(err); }
  }

  // ---------- actions ----------
  const val = (id) => { const v = $(id).value.trim(); return v === "" ? null : v; };
  const when = (d) => (d === D.today() ? new Date().toISOString() : new Date(d + "T12:00:00").toISOString());
  const again = async () => { await reload(); await companyPage(open.id); };
  const sure = (b, text) => { if (b.dataset.sure === "1") return true; b.dataset.sure = "1"; b.textContent = text; return false; };
  // Pushes the next reminder back 3 days, and the later ones by as much, so they stay in order. Never onto a weekend.
  async function waitThree(c) {
    const from = days(c.next_due) < 0 ? D.today() : c.next_due, by = Math.round((D.parse(D.addDays(from, 3)) - D.parse(c.next_due)) / 864e5);
    const weekday = (d) => D.addDays(d, { 6: 2, 0: 1 }[D.parse(d).getDay()] || 0);
    for (const f of (await db.company(c.id)).followups.filter((x) => x.status === "open" && (x.id === c.followup_id || x.step))) await db.save("followups", { id: f.id, due: weekday(D.addDays(f.due, by)) });
  }
  async function setStage(id, stage) { await db.save("companies", { id, stage }); await reload(); }

  async function onSubmit(e) {
    const f = e.target.id; if (!["logform", "personform", "remform", "detform", "findform"].includes(f)) return;
    e.preventDefault(); const b = e.submitter; if (b) b.disabled = true;
    try {
      if (f === "findform") await search(0);
      if (f === "logform") { await db.save("activity", { company_id: open.id, kind: $("lkind").value, at: when($("lday").value), body: $("ltext").value.trim(), link: val("llink") }); await again(); }
      if (f === "personform") {
        const r = { company_id: open.id, name: val("pname"), title: val("ptitle"), email: val("pemail"), phone: val("pphone"), note: val("pnote") };
        if (!r.name && !r.email && !r.phone) throw new Error("Add a name, an email or a phone number.");
        await db.save("contacts", r); await again();
      }
      if (f === "remform") { await db.save("followups", { company_id: open.id, due: $("rdue").value, label: val("rlabel") || "Follow up" }); await again(); }
      if (f === "detform") {
        const r = Object.fromEntries(["name", "website", "city", "state", "phone", "industry", "pitch", "watch_out"].map((k) => [k, val("d-" + k)]));
        ["staff", "monthly"].forEach((k) => (r[k] = val("d-" + k) === null ? null : Math.round(Number($("d-" + k).value)))); r.priority = Number($("d-priority").value); r.about = $("d-about").value.trim();
        if (open) { await db.save("companies", { id: open.id, ...r }); await again(); }
        else { const c = await db.save("companies", r); await reload(); location.hash = "#admin/company-" + c.id; }
      }
    } catch (err) { fail(err); } finally { if (b) b.disabled = false; }
  }
  async function onClick(e) {
    const hit = (q) => e.target.closest(q); let b;
    try {
      if (hit("[data-newco]")) { location.hash = "#admin/company-new"; return; }
      if ((b = hit("[data-more]"))) { showAll[b.dataset.more] = true; b.dataset.more === "due" ? boardPage() : columns(); return; }
      if ((b = hit("[data-sent]"))) {
        if (!sure(b, "Sure? Mark it sent")) return; b.disabled = true;
        const c = board.find((x) => x.id === b.dataset.sent);
        await db.save("activity", { company_id: c.id, kind: "email", subject: c.next_label, to_email: c.contact_email || null, followup_id: c.followup_id }); await reload(); boardPage(); return;
      }
      if ((b = hit("[data-snooze]"))) { b.disabled = true; await waitThree(board.find((x) => x.id === b.dataset.snooze)); await reload(); boardPage(); return; }
      if ((b = hit("[data-addmk]"))) { b.disabled = true; const id = await db.add(Number(b.dataset.addmk)); await reload(); b.outerHTML = `<a class="btn ghost small" href="#admin/company-${esc(id)}">On your board</a>`; return; }
      if ((b = hit("[data-skip]"))) { await search(Number(b.dataset.skip)); window.scrollTo(0, 0); return; }
      if ((b = hit("[data-gmail],[data-copy],[data-isent]"))) {
        const m = { to: $("wto").value, subject: $("wsub").value.trim(), body: $("wbody").value.trim() };
        if (/\[[^\]]+\]/.test(m.subject + m.body)) throw new Error("Fill in the part in [brackets] first.");
        if (!m.body.includes("no thanks")) throw new Error("Keep the mailing address and the \"no thanks\" line at the bottom. Sales email needs both by law.");
        if (b.hasAttribute("data-gmail")) window.open("https://mail.google.com/mail/?" + new URLSearchParams({ view: "cm", fs: "1", to: m.to, su: m.subject, body: m.body }), "_blank", "noopener");
        else if (b.hasAttribute("data-copy")) { await navigator.clipboard.writeText(m.body); b.textContent = "Copied"; }
        else { b.disabled = true; const c = board.find((x) => x.id === open.id); await db.save("activity", { company_id: c.id, kind: "email", subject: m.subject, body: m.body, to_email: m.to, followup_id: c.next_step ? c.followup_id : null }); await again(); window.scrollTo(0, 0); }
        return;
      }
      if ((b = hit("[data-draftsent]"))) {
        if (!sure(b, "Sure? Mark it sent")) return; b.disabled = true;
        const { id, created_at, at, draft, ...a } = open.activity.find((x) => x.id === b.dataset.draftsent);
        await db.save("activity", { ...a, draft: false }); await db.remove("activity", id); await again(); return;
      }
      if ((b = hit("[data-rm]"))) { if (!sure(b, "Sure? Delete")) return; b.disabled = true; await db.remove(b.dataset.rm, b.dataset.id); await again(); return; }
      if ((b = hit("[data-fdone],[data-fskip]"))) { b.disabled = true; await db.save("followups", { id: b.dataset.fdone || b.dataset.fskip, status: b.dataset.fdone ? "done" : "skipped", closed_at: new Date().toISOString() }); await again(); return; }
      if ((b = hit("[data-nothanks]"))) { if (!sure(b, "Sure? This can't be undone here")) return; b.disabled = true; await db.noThanks(open.id); await again(); window.scrollTo(0, 0); }
    } catch (err) { if (b) b.disabled = false; fail(err); }
  }
  root.addEventListener("submit", (e) => { if (page) onSubmit(e); });
  root.addEventListener("click", (e) => { if (page) onClick(e); });
  root.addEventListener("change", async (e) => {
    if (e.target.id === "cstage") { try { await setStage(open.id, e.target.value); await companyPage(open.id); } catch (err) { fail(err); } }
    if (e.target.id === "crmfile" && e.target.files[0]) {
      const el = e.target; el.disabled = true; $("crmerr").hidden = true;
      try { await db.load(el.files[0], (t) => { if ($("crmload")) $("crmload").textContent = t + ". Keep this page open."; }); words = await db.words(); await reload(); if (page === "outreach") boardPage(); }
      catch (err) { el.disabled = false; el.value = ""; fail(err); }
    }
    if (e.target.id === "wstep") { const w = fill(board.find((x) => x.id === open.id), Number(e.target.value)); $("wsub").value = w.subject; $("wbody").value = w.body; }
  });
  let drag = null;
  root.addEventListener("dragstart", (e) => { const c = e.target.closest && e.target.closest("[data-card]"); if (c) { drag = c.dataset.card; e.dataTransfer.effectAllowed = "move"; e.dataTransfer.setData("text/plain", drag); } });
  root.addEventListener("dragover", (e) => { const c = drag && e.target.closest(".ccol"); root.querySelectorAll(".ccol.over").forEach((x) => x !== c && x.classList.remove("over")); if (c) { e.preventDefault(); c.classList.add("over"); } });
  root.addEventListener("dragend", () => { drag = null; root.querySelectorAll(".ccol.over").forEach((x) => x.classList.remove("over")); });
  root.addEventListener("drop", async (e) => {
    const col = drag && e.target.closest(".ccol"), id = drag; drag = null; if (!col) return; e.preventDefault(); col.classList.remove("over");
    const c = board.find((x) => x.id === id); if (c.stage === col.dataset.stage) return;
    try { await setStage(id, col.dataset.stage); boardPage(); } catch (err) { fail(err); }
  });

  return {
    due: dueNow,
    load: async () => { board = await db.board(); },
    leave() { page = ""; },
    is: (where) => ["outreach", "find"].includes(where) || /^company-/.test(where),
    async route(where, sub) {
      page = where;
      try {
        if (where === "find") await findPage();
        else if (where === "outreach") { boardPage(); [words] = await Promise.all([db.words(), reload()]); if (page === "outreach") boardPage(); }
        else {
          const id = where.slice(8);
          if (id !== "new" && !board.some((c) => c.id === id)) { await reload(); if (!board.some((c) => c.id === id)) { location.hash = "#admin/outreach"; return; } }
          await companyPage(id, sub);
        }
      } catch (err) { fail(err); }
    },
  };
} };
