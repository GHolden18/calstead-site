// The quote review PDF: what to ask the customer first, then the parts, the job details and the sheets.
// Loaded only when someone presses "Download PDF". Everything happens in the browser; nothing is uploaded.
(() => {
  "use strict";
  const V = "/portal/vendor/";
  const cap = (x) => (x ? x[0].toUpperCase() + x.slice(1) : "");
  const upper = (x) => String(x || "").toUpperCase();

  // ---------- what goes in the report ----------
  function model(rec, title) {
    const R = rec.result, fv = Object.fromEntries(R.fields.map((f) => [f.key, f.value])), many = (R.parts || []).length > 0;
    const isAsk = (q) => !q.answer || q.answer === "Ask customer", full = (q) => q.title + " " + q.detail;
    // Package problems and missing yearly volume hold up a quote, so those questions go first.
    const checks = R.bom_check || [], pns = (x) => (upper(x).match(/[A-Z0-9]+(?:-[A-Z0-9]+)+/g) || []).filter((y) => /\d{3}/.test(y));
    const checkPns = new Set(checks.flatMap(pns));
    const yearly = (q) => q.key === "quantity" && /per year/i.test(q.title);
    const rank = (q) => (pns(q.title).some((x) => checkPns.has(x)) ? 0 : yearly(q) ? 1 : 2);
    const text = (q) => (yearly(q) && fv.release_qty ? ["About how many per year?", "Not on the drawing. Price breaks and material buys depend on it."] : [q.title, q.detail || ""]);
    const ask = R.questions.filter(isAsk).map((q, i) => [rank(q), i, q]).sort((a, b) => a[0] - b[0] || a[1] - b[1]).map((x) => text(x[2]));
    // Don't repeat a package problem when one question covers the same part and the same kind of problem.
    const KINDS = [/no detail|missing|not on the/i, /material|thick|gauge|\bga\b/i, /\bqty\b|quantit/i, /\brev\b|revision/i];
    const covered = (c) => { const k = KINDS.filter((x) => x.test(c)); return R.questions.some((q) => q.title === c || (k.length > 0 && pns(full(q)).some((x) => pns(c).includes(x)) && k.every((x) => x.test(full(q))))); };
    const problems = [...checks.filter((c) => !covered(c)),
      ...(R.failed || []).map((x) => "Couldn't read " + x + "."), ...(R.over ? [`${R.over} more sheets were over the 24-sheet limit and weren't read.`] : []),
      ...(R.files || []).filter((x) => x.status === "skipped").map((x) => `${x.name} wasn't read. ${x.why || ""}`)];
    const qText = R.questions.map(full).join(" ");
    const design = (R.checks || []).filter((c) => c.status === "warn" && !qText.includes(c.finding.replace(/\.$/, "")));
    // Until the shop setup is filled in, in-house and outside calls come from example data, so leave them out.
    const real = !R.shop_example, shop = real ? R.shop_check.filter((c) => c.status !== "ok") : [];
    const steps = (r) => cap((real ? String(r || "") : String(r || "").replace(/\s*\([^)]*\b(?:outside|exceeds|not in shop)\b[^)]*\)/gi, "")).split(/\s*>\s*/).filter(Boolean).join(", "));
    const parts = [...(R.parts || [])].sort((a, b) => (a.source !== "make") - (b.source !== "make")).map((x) => {
      const make = x.source === "make", m = [x.material, x.thickness].filter(Boolean).join(", ");
      return { make, name: x.description || x.part_no, pn: x.description ? x.part_no : "", qty: x.qty, material: m || (make ? "Not given" : ""),
        miss: make && (!m || /see detail|no detail|not (given|stated)/i.test(m)), steps: make ? steps(x.route) : x.source === "customer" ? "Customer supplied" : "Buy" };
    });
    const made = parts.filter((x) => x.make).length;
    const shown = new Set(["part_no", "revision", "description", "customer", "quantity", "release_qty", "annual_qty", "due_date", ...(many ? ["material", "thickness", "bends", "bend_radius", "holes", "hardware"] : [])]);
    const details = R.fields.filter((f) => !shown.has(f.key) && f.value && !/^(none|n\/a|-|—)$/i.test(f.value.trim())).map((f) => [f.label, f.value]);
    const release = fv.release_qty || (many ? "" : fv.quantity) || "", brief = release.split(/[,;]/)[0];
    if (brief !== release) details.unshift(["Release", release]);
    const n = (rec.sizes || []).length;
    return { title, heading: fv.description || title,
      sub: [title, fv.customer, n > 1 ? n + " sheets" : "", "Read " + new Date(rec.at || Date.now()).toLocaleDateString()].filter(Boolean).join("  ·  "),
      facts: [["Release", brief, 1], ["Per year", fv.annual_qty, 1], ["Quote due", fv.due_date || R.due], many ? ["Parts", `${made} make${parts.length > made ? `, ${parts.length - made} other` : ""}`] : ["Material", fv.material, 1]],
      ask, answered: R.questions.filter((q) => !isAsk(q)).map((q) => [q.title, q.answer + (q.assumed ? " (our assumption)" : "")]), problems, design: design.map((c) => [c.check, c.finding]),
      shop: shop.map((c) => [c.item, c.result]), parts, details,
      foot: (ask.length ? "Draft. " : "Final: every question is answered. ") + "Check this against the drawing before quoting. It doesn't include prices." + (many ? " Bends, holes and hardware for each part are on the screen and in the Excel export." : "") +
        (real ? "" : " In-house and outside work isn't shown, because the shop setup still has example data.") };
  }

  // ---------- drawing it (points, US letter) ----------
  const INK = "#1a1f36", MUTE = "#5a6375", WARN = "#b03d0b", RULE = "#e1e5ec", LEAD = 1.36;
  function draw(jsPDF, fonts, m, imgs) {
    const doc = new jsPDF({ unit: "pt", format: "letter", compress: true });
    fonts.forEach(([style, data]) => { doc.addFileToVFS(style + ".ttf", data); doc.addFont(style + ".ttf", "Inter", style); });
    const PW = doc.internal.pageSize.getWidth(), PH = doc.internal.pageSize.getHeight(), X = 42, W = PW - 2 * X, TOP = 40, END = PH - 48;
    let y = TOP;
    const set = (r) => { doc.setFont("Inter", r.b ? "bold" : "normal"); doc.setFontSize(r.s || 9.8); doc.setTextColor(r.c || INK); };
    const page = () => { doc.addPage(); y = TOP; };
    // A cell is a list of runs {t, b, s, c}, each starting on its own line. Long words are broken to fit.
    const lay = (runs, w) => { const out = []; runs.forEach((r) => { if (!r.t) return; set(r); doc.splitTextToSize(String(r.t), w).forEach((t) => out.push({ ...r, t, h: (r.s || 9.8) * LEAD })); }); return out; };
    const height = (ls) => ls.reduce((a, l) => a + l.h, 0);
    const put = (ls, x, top) => { ls.forEach((l) => { set(l); doc.text(l.t, x, top + l.h * 0.74); top += l.h; }); return top; };
    function table(widths, rows, head) {
      const pad = 3.8, gap = 9;
      const cells = (r) => r.map((c, i) => lay(c, widths[i] - (i < widths.length - 1 ? gap : 0)));
      const rowH = (cs) => Math.max(...cs.map(height)) + 2 * pad;
      const paint = (cs) => { let x = X; const h = rowH(cs); cs.forEach((c, i) => { put(c, x, y + pad); x += widths[i]; }); y += h; doc.setDrawColor(RULE); doc.setLineWidth(0.75); doc.line(X, y, X + W, y); };
      const top = head && cells(head.map((t) => [{ t, s: 9, c: MUTE }]));
      if (top) paint(top);
      rows.forEach((r) => {
        let cs = cells(r);
        if (y + rowH(cs) > END && y > TOP) { page(); if (top) paint(top); }
        // One row taller than a page: print it a page at a time instead of running off the bottom.
        while (y + rowH(cs) > END) {
          const room = END - y - 2 * pad, now = cs.map((c) => { let h = 0, k = 0; while (k < c.length && h + c[k].h <= room) h += c[k++].h; return c.slice(0, k); });
          if (!now.some((c) => c.length)) break;
          cs = cs.map((c, i) => c.slice(now[i].length)); paint(now); page(); if (top) paint(top);
        }
        paint(cs);
      });
    }
    const first = (rows, widths) => (rows.length ? Math.max(...rows[0].map((c, i) => height(lay(c, widths[i] - 9)))) + 8 : 0);
    function section(name, widths, rows, head) {
      if (!rows.length) return;
      // Keep a heading with its first row.
      if (y + 32 + (head ? 20 : 0) + Math.min(first(rows, widths), 200) > END) page(); else y += 13;
      y = put([{ t: name, b: 1, s: 12.5, h: 17 }], X, y) + 2;
      table(widths, rows, head);
    }
    const pairs = (rows) => rows.map(([a, b]) => [[{ t: a, c: MUTE }], [{ t: b }]]);

    y = put(lay([{ t: m.heading, b: 1, s: 17 }], W), X, y);
    y = put(lay([{ t: m.sub, c: MUTE, s: 10 }], W), X, y + 2) + 10;
    const ok = !m.ask.length;
    doc.setFillColor(ok ? "#eaf7f1" : "#fdf1ea"); doc.setDrawColor(ok ? "#b5dfcc" : "#efc4ab"); doc.setLineWidth(0.75); doc.roundedRect(X, y, W, 32, 4, 4, "FD");
    put([{ t: ok ? "No open questions for the customer" : `${m.ask.length} question${m.ask.length > 1 ? "s" : ""} for the customer before quoting`, b: 1, s: 12, c: ok ? "#0b6b4b" : "#8f3209", h: 16 }], X + 12, y + 8);
    y += 42;
    const fw = W / m.facts.length, facts = m.facts.map(([l, v, need]) => lay([{ t: l, s: 9, c: MUTE }, { t: v || "Not given", b: 1, s: 11, c: !v && need ? WARN : INK }], fw - 20));
    const fh = Math.max(...facts.map(height)) + 14;
    doc.setDrawColor("#d8dde6"); doc.roundedRect(X, y, W, fh, 4, 4, "S");
    facts.forEach((f, i) => { if (i) doc.line(X + i * fw, y, X + i * fw, y + fh); put(f, X + i * fw + 10, y + 7); });
    y += fh;

    const two = [W * 0.24, W * 0.76];
    section("Ask the customer", [22, W - 22], m.ask.map(([t, d], i) => [[{ t: i + 1, b: 1, c: WARN }], [{ t, b: 1 }, { t: d }]]));
    section("Answered", two, pairs(m.answered));
    section("Package problems", [W], m.problems.map((t) => [[{ t }]]));
    section("Design checks", two, pairs(m.design));
    section("Not in house", two, pairs(m.shop));
    section("Parts", [W * 0.33, W * 0.13, W * 0.28, W * 0.26], m.parts.map((p) => [[{ t: p.name, b: 1 }, { t: p.pn }], [{ t: p.qty }], [{ t: p.material, c: p.miss ? WARN : INK }], [{ t: p.steps }]]), ["Part", "Qty", "Material", "Steps"]);
    section("Job details", two, pairs(m.details));
    const foot = lay([{ t: m.foot, s: 9, c: MUTE }], W);
    if (y + 10 + height(foot) > END) page();
    put(foot, X, y + 10);

    // Sheets: two to a page, or one large one when there's only one.
    const per = imgs.length > 1 ? 2 : 1, slot = (END - TOP - 22) / per;
    imgs.forEach((src, i) => {
      if (i % per === 0) { page(); y = put([{ t: "Drawing", b: 1, s: 12.5, h: 17 }], X, y) + 5; }
      const p = doc.getImageProperties(src), k = Math.min(W / p.width, (slot - 24) / p.height), w = p.width * k, h = p.height * k;
      if (imgs.length > 1) y = put([{ t: `Sheet ${i + 1} of ${imgs.length}`, s: 9, c: MUTE, h: 13 }], X, y) + 2;
      doc.addImage(src, "JPEG", X, y, w, h); doc.setDrawColor("#cccccc"); doc.rect(X, y, w, h); y += h + 9;
    });
    const n = doc.getNumberOfPages();
    for (let i = 1; i <= n; i++) {
      doc.setPage(i); set({ s: 8.5, c: MUTE });
      doc.text(doc.splitTextToSize(m.title, W - 90)[0], X, PH - 26); doc.text(`Page ${i} of ${n}`, PW - X, PH - 26, { align: "right" });
    }
    doc.setProperties({ title: m.title + " quote review" });
    return doc;
  }

  // ---------- loading the PDF writer and fonts, once ----------
  let ready = null;
  const script = (src) => new Promise((ok, no) => { const s = document.createElement("script"); s.src = src; s.onload = ok; s.onerror = () => no(new Error("the PDF writer didn't load")); document.head.appendChild(s); });
  const font = async (name) => {
    const r = await fetch(V + "fonts/" + name); if (!r.ok) throw new Error("the PDF font didn't load");
    const b = new Uint8Array(await r.arrayBuffer()); let s = "";
    for (let i = 0; i < b.length; i += 32768) s += String.fromCharCode.apply(null, b.subarray(i, i + 32768));
    return btoa(s);
  };
  const load = () => (ready = ready || Promise.all([window.jspdf ? null : script(V + "jspdf.js"), font("Inter-Regular.ttf"), font("Inter-SemiBold.ttf")])
    .then(([, a, b]) => [["normal", a], ["bold", b]]).catch((e) => { ready = null; throw e; }));

  window.quoteReport = {
    async save(rec, title, imgs) {
      const fonts = await load();
      const name = (title.replace(/[\\/:*?"<>|\s]+/g, " ").trim().slice(0, 80) || "drawing") + " quote review.pdf";
      draw(window.jspdf.jsPDF, fonts, model(rec, title), imgs).save(name);
    },
  };
})();
