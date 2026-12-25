// Demo portals: a portal set up for a company that hasn't signed, so Calstead can use it as they would.
// A client is a demo when its name ends in "(demo)". Its rows sit in the same tables under the same privacy rules.
// An AI employee there runs its own helper (agent-kit/setup/orgo-demo.sh). Until it has one, Calstead can borrow one of its
// own agents: settings.on is that agent's id. Its computer only lets in people who can already use that agent, so a demo
// never opens Calstead's helpers to anyone new.
window.DemoPortal = {
  is: (client) => !!client && /\(demo\)\s*$/i.test(client.name || ""),
  // Where an agent's page should connect: itself once its helper is up, or the agent it borrows.
  async host(sb, a) {
    const on = a.settings && a.settings.on;
    if (a.chat_url || !on) return a;
    const { data } = await sb.from("agents").select("id,chat_url").eq("id", on).maybeSingle();
    return data || null;
  },
  // The company's color on the reader and planner pages, plus a line saying it's a demo.
  dress(a) {
    const t = (a.settings && a.settings.theme) || {}, r = document.documentElement.style, ok = (c) => /^#[0-9a-f]{6}$/i.test(c || "");
    if (ok(t.brand)) {
      r.setProperty("--brand", t.brand); r.setProperty("--brand-ink", ok(t.brandInk) ? t.brandInk : "#ffffff"); r.setProperty("--brand-soft", t.brand + "1a");
    }
    const s = document.createElement("div");
    s.style.cssText = "background:#fff6e5;border-bottom:1px solid #f0d49a;color:#1a1f36;font-size:13px;line-height:1.4;padding:7px 20px;text-align:center";
    s.textContent = "Demo. Use made-up drawings and data only.";
    document.querySelector(".bar").after(s);
  },
};
