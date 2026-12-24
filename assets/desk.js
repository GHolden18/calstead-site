/* Home page: one desk, before and after. Dragging the line turns each pile of paper into the AI employee that clears it.
   Both scenes are drawn here as SVG from one layout, so they always line up under the line. */
{
  const section = document.getElementById("monday");
  const desk = section.querySelector(".desk");
  const cut = section.querySelector(".cut");
  const go = section.querySelector(".go");
  const hold = section.querySelector(".hold");
  const total = section.querySelector(".total b");
  const still = matchMedia("(prefers-reduced-motion: reduce)");
  const spring = "cubic-bezier(0.3, 1.5, 0.5, 1)";
  const ink = "#1A0B3D";

  const CREW = [
    { id: "quote-prepper", name: "Quote Prepper", pile: "Quotes", count: 38, sheets: 21, color: "#8E3CFF", todo: "38 quotes to write up by hand.", caught: "One drawing never says how big the bolt holes are. The email asking is drafted." },
    { id: "claims-clerk", name: "Claims Clerk", pile: "Claims", count: 24, sheets: 14, color: "#C39BFF", todo: "24 claims to fill in, photo by photo.", caught: "One claim says 4 damaged pallets. The photos show 2." },
    { id: "invoice-matcher", name: "Invoice Matcher", pile: "Invoices", count: 41, sheets: 25, color: "#FFB27A", todo: "41 invoices to check line by line.", caught: "One bill is for 120 bearings. Only 100 arrived, so it’s on hold." },
    { id: "permit-packet-builder", name: "Permit Packet Builder", pile: "Permits", count: 12, sheets: 11, color: "#FF8FB1", todo: "12 permit forms to fill in from the plans.", caught: "One form says 6 rooms. The plans show 8." },
    { id: "intake-coordinator", name: "Intake Coordinator", pile: "Intake", count: 28, sheets: 17, color: "#7FD6FF", todo: "28 new forms to type into the system.", caught: "One patient left the insurance ID blank. The email asking is drafted." },
  ];

  const WIDE = { w: 1440, h: 740, top: 556, base: 592, at: [[118, 592], [290, 592], [466, 592], [1010, 592], [1186, 592]], size: 1.2, text: 21, tall: 1, monitor: [720, 268, 330], clock: [720, 128, 58], window: [96, 56, 330, 236], calendar: [1010, 84], plant: 1356, phone: 900, rest: 65.5 };
  const TALL = { w: 720, h: 980, top: 770, base: 850, at: [[122, 850], [140, 330], [360, 862], [580, 330], [600, 850]], size: 1.2, text: 28, tall: 0.68, monitor: [360, 424, 350], clock: [360, 86, 50], window: [270, 164, 180, 150], shelf: 330, rest: 76 };

  /* ---------- drawing ---------- */
  const text = (x, y, size, words, fill, anchor = "middle") => `<text x="${x}" y="${y}" font-size="${size}" font-weight="700" fill="${fill}" text-anchor="${anchor}" letter-spacing="-0.02em">${words}</text>`;
  const shadow = (x, y, rx, opacity = 0.28) => `<ellipse cx="${x}" cy="${y}" rx="${rx}" ry="${rx * 0.11}" fill="${ink}" opacity="${opacity}"/>`;
  const page = (x, y, turn, w = 118, h = 146, fill = "#fff", extra = "") => `<g transform="translate(${x} ${y}) rotate(${turn})"><rect x="5" y="7" width="${w}" height="${h}" rx="4" fill="${ink}" opacity=".18"/><rect width="${w}" height="${h}" rx="4" fill="${fill}"/><path d="M14 22h${w * 0.45}M14 42h${w - 28}M14 58h${w - 28}M14 74h${w - 44}${h > 120 ? `M14 90h${w - 28}` : ""}" stroke="#C9BBE6" stroke-width="6"/>${extra}</g>`;

  const plate = (x, y, words, count, dark, L) => {
    const w = words.length * L.text * 0.56 + (count ? L.text * 2.5 : 0) + 26;
    const h = L.text * 1.75;
    return `<g transform="translate(${x - w / 2} ${y})"><rect width="${w}" height="${h}" rx="${h / 2}" fill="${dark ? ink : "#fff"}"/>${text(count ? 16 : w / 2, h * 0.68, L.text, words, dark ? "#fff" : ink, count ? "start" : "middle")}${count ? text(w - 16, h * 0.68, L.text, count, "#FFB27A", "end") : ""}</g>`;
  };

  function tower([x, y], person, seed, L) {
    const sheets = Math.round(person.sheets * L.tall);
    const lean = seed % 2 ? 0.9 : -0.8;
    let out = "", up = 0, dx = 0;
    for (let i = 0; i < sheets; i++) {
      dx = Math.sin(i * 1.9 + seed * 2) * 7 + lean * i * 0.55;
      const folder = i % 7 === 4;
      const h = folder ? 14 : 8;
      up += h + 1.5;
      const fill = folder ? ["#FFD84D", "#FF8FB1", "#B49CFF"][(i + seed) % 3] : ["#fff", "#F3EBFF", "#FFE9DA", "#fff"][(i + seed) % 4];
      out += `<g transform="translate(${dx} ${-up})">${folder ? `<rect x="${-20 + seed * 9}" y="-7" width="38" height="9" rx="3" fill="${fill}"/>` : ""}<rect x="-66" width="132" height="${h}" rx="2.5" fill="${fill}"/><rect x="-66" y="${h - 2.5}" width="132" height="2.5" rx="1" fill="${ink}" opacity=".16"/></g>`;
    }
    out += `<g transform="translate(${dx} ${-up})"><path d="M-62-3 58-11 76 3 72 34 60 6-58 1z" fill="#fff"/><path d="M60 6 76 3 72 34z" fill="#E2D5F7"/></g>`;
    return `${shadow(x, y, 86)}<g transform="translate(${x} ${y})"><g class="sway" style="animation-delay:${-seed * 0.7}s">${out}</g></g>${plate(x, y + 12, person.pile, person.count, true, L)}`;
  }

  const ROOF = '<path d="M-42-90 0-124l42 34" fill="none" stroke="#fff" stroke-width="13" stroke-linecap="round" stroke-linejoin="round"/>';
  const HELMET = '<path d="M-36-86a36 34 0 0 1 72 0z" fill="#FFD84D"/><path d="M-46-85h92" stroke="#FFD84D" stroke-width="10" stroke-linecap="round"/><path d="M0-118v26" stroke="#D9A900" stroke-width="7" stroke-linecap="round"/>';
  const PROPS = [
    `<g transform="translate(46 -34) rotate(22)"><path d="M-6-38H7v50L.5 26-6 12z" fill="#FFD84D"/><path d="M-6-38H7v10H-6z" fill="#FF8FB1"/><path d="m-2 19 2.500 7 3-7z" fill="${ink}"/></g>`,
    `<g transform="translate(36 -24)"><rect x="-20" y="-14" width="42" height="29" rx="6" fill="${ink}"/><rect x="-8" y="-20" width="16" height="9" rx="3" fill="${ink}"/><circle r="9" fill="#EBDFFF"/><circle r="4" fill="${ink}"/></g>`,
    `<g fill="none" stroke="${ink}" stroke-width="4"><circle cx="-15" cy="-58" r="15"/><circle cx="15" cy="-58" r="15"/></g>`,
    `<g transform="translate(40 -32)"><rect x="-18" y="-7" width="40" height="14" rx="7" fill="#fff"/><path d="M-10 0h24" stroke="#8E3CFF" stroke-width="3"/></g>`,
    `<path d="M-40-60a40 40 0 0 1 80 0" fill="none" stroke="${ink}" stroke-width="6"/><rect x="-47" y="-68" width="14" height="25" rx="7" fill="${ink}"/><rect x="33" y="-68" width="14" height="25" rx="7" fill="${ink}"/><path d="M40-44q0 14-22 14" fill="none" stroke="${ink}" stroke-width="4"/><circle cx="16" cy="-30" r="5" fill="${ink}"/>`,
  ];

  function worker([x, y], person, i, L) {
    return `${shadow(x, y, 70, 0.35)}<g transform="translate(${x} ${y}) scale(${L.size})">
      <g class="hop" data-i="${i}"><path d="M-14-10V-2M14-10V-2" stroke="${ink}" stroke-width="9" stroke-linecap="round"/>
      <rect x="-39" y="-98" width="78" height="92" rx="39" fill="${person.color}"/><path d="M-39-46v1a39 39 0 0 0 78 0v-1a39 32 0 0 1-78 0z" fill="${ink}" opacity=".12"/><ellipse cx="-20" cy="-84" rx="9" ry="5" fill="#fff" opacity=".35" transform="rotate(-32 -20 -84)"/>
      ${i === 3 ? HELMET : ROOF}<g class="blink" fill="#fff"><ellipse cx="-15" cy="-58" rx="11" ry="13"/><ellipse cx="15" cy="-58" rx="11" ry="13"/></g><g class="pupils" fill="${ink}"><circle cx="-15" cy="-57" r="6"/><circle cx="15" cy="-57" r="6"/></g><path d="M-10-35q10 11 20 0" fill="none" stroke="${ink}" stroke-width="4" stroke-linecap="round"/>${PROPS[i]}</g></g>${plate(x, y + 12, person.pile, 0, false, L)}`;
  }

  function room(after, L) {
    const [wx, wy, ww, wh] = L.window;
    const [cx, cy, cr] = L.clock;
    const [mx, my, mw] = L.monitor;
    const mh = mw * 0.62;
    const id = after ? "a" : "b";
    const hour = after ? [4, 30] : [7, 40];
    const wall = after ? ["#5B2CC4", "#32157E"] : ["#F7A06C", "#D9622F"];
    const wood = after ? ["#C9B5FF", "#9B7BEB", "#7E5BD6"] : ["#9A3F1C", "#742C10", "#5C210A"];
    const frame = after ? "#EBDFFF" : "#742C10";
    const hand = (turn, length, width) => `<path d="M0 0V${-length}" stroke="${ink}" stroke-width="${width}" stroke-linecap="round" transform="rotate(${turn})"/>`;
    let s = `<defs>
      <linearGradient id="wall-${id}" x2="0" y2="1"><stop stop-color="${wall[0]}"/><stop offset="1" stop-color="${wall[1]}"/></linearGradient>
      <linearGradient id="sky-${id}" x2="0" y2="1">${after ? '<stop stop-color="#8FD8FF"/><stop offset="1" stop-color="#FFE3C7"/>' : '<stop stop-color="#0E0526"/><stop offset="1" stop-color="#3B1C8C"/>'}</linearGradient>
      <radialGradient id="glow-${id}"><stop stop-color="${after ? "#C9A6FF" : "#FFE0B8"}" stop-opacity=".55"/><stop offset="1" stop-color="${after ? "#C9A6FF" : "#FFE0B8"}" stop-opacity="0"/></radialGradient>
      <clipPath id="pane-${id}"><rect x="${wx}" y="${wy}" width="${ww}" height="${wh}" rx="8"/></clipPath></defs>
      <rect width="${L.w}" height="${L.h}" fill="url(#wall-${id})"/>`;
    if (after) s += `<path d="M${wx} ${wy + wh}h${ww}l${L.w * 0.3} ${L.h}H${wx + L.w * 0.1}z" fill="#fff" opacity=".07"/>`;
    s += `<ellipse cx="${mx}" cy="${my + mh / 2}" rx="${mw * 1.25}" ry="${mh * 1.35}" fill="url(#glow-${id})"/>`;

    /* The window says what time it is: dark out before, afternoon sun after. */
    s += `<rect x="${wx - 13}" y="${wy - 13}" width="${ww + 26}" height="${wh + 26}" rx="16" fill="${frame}"/><g clip-path="url(#pane-${id})"><rect x="${wx}" y="${wy}" width="${ww}" height="${wh}" fill="url(#sky-${id})"/>`;
    if (after) s += `<circle cx="${wx + ww * 0.7}" cy="${wy + wh * 0.36}" r="${wh * 0.15}" fill="#FFD84D"/><g class="cloud"><path d="M${wx + ww * 0.1} ${wy + wh * 0.4}h${ww * 0.3}a14 14 0 0 0 0-28 24 24 0 0 0-46-6 18 18 0 0 0-${ww * 0.3 - 46} 34z" fill="#fff"/></g><path d="M${wx} ${wy + wh * 0.8}q${ww * 0.25}-${wh * 0.28} ${ww * 0.55}-${wh * 0.04}t${ww * 0.45}-${wh * 0.06}V${wy + wh}H${wx}z" fill="#8E6BE8"/>`;
    else s += `<path d="M${wx + ww * 0.76} ${wy + wh * 0.16}a${wh * 0.14} ${wh * 0.14} 0 1 0 ${wh * 0.13} ${wh * 0.21} ${wh * 0.11} ${wh * 0.11} 0 0 1-${wh * 0.13}-${wh * 0.21}z" fill="#FFE9B8"/>${[[0.12, 0.2], [0.3, 0.1], [0.45, 0.3], [0.2, 0.42], [0.58, 0.14]].map(([a, b]) => `<circle cx="${wx + ww * a}" cy="${wy + wh * b}" r="2.500" fill="#fff"/>`).join("")}${[[0, 0.62], [0.2, 0.48], [0.4, 0.7], [0.6, 0.55], [0.82, 0.66]].map(([a, b], k) => `<rect x="${wx + ww * a}" y="${wy + wh * b}" width="${ww * 0.19}" height="${wh}" fill="#0B0420"/><rect x="${wx + ww * (a + 0.04)}" y="${wy + wh * (b + 0.08)}" width="${ww * 0.035}" height="${wh * 0.06}" fill="#FFD84D" opacity="${k % 2 ? 0.9 : 0.35}"/>`).join("")}`;
    s += `</g><path d="M${wx + ww / 2} ${wy}v${wh}M${wx} ${wy + wh / 2}h${ww}" stroke="${frame}" stroke-width="9"/><rect x="${wx - 24}" y="${wy + wh + 10}" width="${ww + 48}" height="13" rx="6" fill="${frame}"/>`;

    s += `<circle cx="${cx + 4}" cy="${cy + 8}" r="${cr + 5}" fill="${ink}" opacity=".2"/><g transform="translate(${cx} ${cy})"><circle r="${cr}" fill="#fff" stroke="${frame === "#EBDFFF" ? "#B49CFF" : frame}" stroke-width="10"/>${[0, 90, 180, 270].map((t) => `<path d="M0 ${-cr + 11}v8" stroke="${ink}" stroke-width="4" transform="rotate(${t})"/>`).join("")}${hand(hour[0] * 30 + hour[1] / 2, cr * 0.42, 8)}${hand(hour[1] * 6, cr * 0.62, 5)}<circle r="5" fill="${ink}"/></g>`;
    if (L.calendar) { const [x, y] = L.calendar; s += `<g transform="translate(${x - 58} ${y})"><rect x="4" y="7" width="116" height="128" rx="10" fill="${ink}" opacity=".18"/><rect width="116" height="128" rx="10" fill="#fff"/><path d="M0 40V10a10 10 0 0 1 10-10h96a10 10 0 0 1 10 10v30z" fill="${after ? "#8E3CFF" : "#C2410C"}"/>${text(58, 28, 22, "Monday", "#fff")}<g fill="#DCCDF6">${[0, 1, 2].map((r) => [0, 1, 2, 3].map((c) => `<rect x="${14 + c * 24}" y="${54 + r * 23}" width="16" height="14" rx="3"${r === 1 && c === 0 ? ` fill="${after ? "#8E3CFF" : "#C2410C"}"` : ""}/>`).join("")).join("")}</g></g>`; }
    if (!after && L === WIDE) s += page(1130, 66, 6) + page(1262, 96, -7, 118, 146, "#FFE9DA") + page(498, 58, -8, 96, 118);
    if (after && L === WIDE) s += `<g transform="translate(1180 92)"><rect x="4" y="7" width="190" height="112" rx="12" fill="${ink}" opacity=".2"/><rect width="190" height="112" rx="12" fill="#FFB27A"/>${text(95, 50, 25, "Nothing", ink)}${text(95, 80, 25, "overdue", ink)}</g>`;

    if (L.shelf) s += `<rect x="24" y="${L.shelf}" width="216" height="14" rx="5" fill="${wood[0]}"/><rect x="480" y="${L.shelf}" width="216" height="14" rx="5" fill="${wood[0]}"/>`;

    s += `<rect y="${L.top}" width="${L.w}" height="${L.h - L.top}" fill="${wood[1]}"/><rect y="${L.top}" width="${L.w}" height="${L.base - L.top + 34}" fill="${wood[0]}"/><rect y="${L.base + 34}" width="${L.w}" height="10" fill="${wood[2]}"/>`;

    /* Monitor */
    s += `${shadow(mx, L.top + 14, 104)}<path d="M${mx - 17} ${my + mh}h34l6 ${L.top - my - mh + 8}h-46z" fill="${ink}"/><rect x="${mx - 78}" y="${L.top + 2}" width="156" height="13" rx="6" fill="${ink}"/><rect x="${mx - mw / 2}" y="${my}" width="${mw}" height="${mh}" rx="16" fill="${ink}"/><rect x="${mx - mw / 2 + 13}" y="${my + 13}" width="${mw - 26}" height="${mh - 26}" rx="7" fill="${after ? "#F6F0FF" : "#FFE9DA"}"/>`;
    if (after) {
      const row = (y, bad, words) => `<g transform="translate(${mx - mw * 0.33} ${y})"><circle r="17" fill="${bad ? "#C2410C" : "#8E3CFF"}"/>${bad ? '<path d="M0-8v9M0 8v.1" stroke="#fff" stroke-width="5" stroke-linecap="round"/>' : '<path d="m-8 0 6 6 10-11" fill="none" stroke="#fff" stroke-width="5" stroke-linecap="round" stroke-linejoin="round"/>'}${text(32, 11, 32, words, bad ? "#A8330A" : ink, "start")}</g>`;
      s += row(my + mh * 0.36, false, "138 done") + row(my + mh * 0.66, true, "5 need you");
    } else {
      s += `${text(mx, my + mh * 0.56, 88, "143", "#A8330A")}${text(mx, my + mh * 0.76, 27, "waiting", ink)}`;
      const note = (x, y, turn, words, fill) => `<g transform="translate(${x} ${y}) rotate(${turn})"><rect x="3" y="5" width="82" height="74" fill="${ink}" opacity=".2"/><rect width="82" height="74" fill="${fill}"/>${text(41, 45, 21, words, ink)}</g>`;
      s += note(mx - mw / 2 - 26, my - 22, -7, "Call!", "#FFD84D") + note(mx + mw / 2 - 52, my - 14, 8, "Late", "#FF8FB1") + note(mx + mw / 2 - 48, my + mh - 66, -5, "Friday", "#FFD84D");
    }

    if (L.plant) s += `${shadow(L.plant, L.base, 60)}<g transform="translate(${L.plant} ${L.base})"><g class="sway slow">${after ? '<path d="M-4-80q-62-60-26-140 48 48 34 140M6-80q0-100 66-138 12 82-52 138M-8-78q-76-14-86-72 66 0 96 72" fill="#5CC492"/><path d="M0-80q-4-80 10-152 40 80 6 152" fill="#7FE0B2"/>' : '<path d="M-6-80q-10-62-60-58 26 8 30 60M6-80q14-70 66-50-34 2-38 52M0-80q-2-50-16-74 32 20 30 74" fill="#8A6A35"/>'}</g><path d="M-44-86h88l-11 86h-66z" fill="${after ? "#FFB27A" : "#7A2E12"}"/><rect x="-50" y="-92" width="100" height="18" rx="6" fill="${after ? "#FFC79C" : "#8F3A1A"}"/></g>`;
    if (L.phone) s += `${shadow(L.phone, L.base + 8, 48)}<g transform="translate(${L.phone} ${L.base + 6})"><g class="${after ? "" : "ring"}"><path d="M-36 0l8-34h56l8 34z" fill="${after ? "#EBDFFF" : "#C2410C"}"/><circle cy="-15" r="9" fill="#fff" opacity=".85"/><path d="M-42-36q42-26 84 0l-5 12q-10 2-14-9-23-9-46 0-4 11-14 9z" fill="${ink}"/></g>${after ? "" : '<g class="rings" fill="none" stroke="#fff" stroke-width="5" stroke-linecap="round"><path d="M-54-58q-12 14-8 30M54-58q12 14 8 30M-40-76q-8 4-14 10M40-76q8 4 14 10"/></g>'}</g>`;

    const cupX = L === WIDE ? 572 : 520, cupY = L === WIDE ? L.base + 2 : L.top + 10;
    s += `${shadow(cupX, cupY, 36)}<g transform="translate(${cupX} ${cupY})"><path d="M22-38q20 0 16 15T20-9" fill="none" stroke="#fff" stroke-width="8"/><path d="M-24-52h48v42a10 10 0 0 1-10 10h-28a10 10 0 0 1-10-10z" fill="#fff"/><path d="M-24-52h48v8h-48z" fill="${after ? "#D9C6FF" : "#5C210A"}"/>${after ? '<path class="steam" d="M-8-62q-8-12 0-22t0-22M10-62q-8-12 0-22t0-22" fill="none" stroke="#fff" stroke-width="5" stroke-linecap="round"/>' : ""}</g>`;

    L.at.forEach((at, i) => { s += after ? worker(at, CREW[i], i, L) : tower(at, CREW[i], i, L); });
    if (!after) {
      s += L === WIDE ? page(620, 640, -9, 150, 100) + page(770, 632, 7, 150, 100, "#FFE9DA") : "";
      s += [0, 1, 2].map((k) => `<g class="fall" style="animation-delay:${-k * 2.4}s;--from:${L.w * [0.42, 0.62, 0.86][k]}px;--far:${L.top}px"><rect width="54" height="68" rx="3" fill="#fff"/><path d="M8 14h24M8 26h38M8 36h38M8 46h28" stroke="#C9BBE6" stroke-width="4"/></g>`).join("");
    }
    return `<svg class="${after ? "clear" : "mess"}" viewBox="0 0 ${L.w} ${L.h}" aria-hidden="true">${s}</svg>`;
  }

  /* ---------- the line ---------- */
  const stage = desk.querySelector(".stage");
  const bubble = desk.querySelector(".bubble");
  const narrow = matchMedia("(max-width: 760px)");
  let L, taps = [], line = 100, awake = CREW.map(() => false), shown = 143, touched = false, open = -1, frame = 0, tick = 0;

  function build() {
    L = narrow.matches ? TALL : WIDE;
    desk.style.aspectRatio = `${L.w} / ${L.h}`;
    stage.innerHTML = room(false, L) + room(true, L);
    desk.querySelectorAll(".tap").forEach((tap) => tap.remove());
    taps = CREW.map((person, i) => {
      const [x, y] = L.at[i];
      const tap = document.createElement("button");
      tap.type = "button";
      tap.className = "tap";
      tap.style.cssText = `left:${(x - 80) / L.w * 100}%;top:${(y - 170) / L.h * 100}%;width:${160 / L.w * 100}%;height:${215 / L.h * 100}%`;
      tap.addEventListener("click", () => { if (!dragged) tell(open === i ? -1 : i); });
      desk.insertBefore(tap, bubble);
      return tap;
    });
    tell(-1);
    set(line, false);
  }

  function set(value, lively = true) {
    line = Math.max(0, Math.min(100, value));
    cut.value = line;
    desk.style.setProperty("--line", line + "%");
    desk.classList.toggle("all-after", line < 18);
    desk.classList.toggle("all-before", line > 82);
    CREW.forEach((person, i) => {
      const now = line < L.at[i][0] / L.w * 100;
      taps[i].setAttribute("aria-label", now ? `${person.name}: see what it caught` : `${person.pile}: ${person.count} waiting`);
      if (now === awake[i]) return;
      awake[i] = now;
      if (open === i) tell(-1);
      if (now && lively && !still.matches) wake(i);
    });
    const left = CREW.reduce((sum, person, i) => sum + (awake[i] ? 1 : person.count), 0);
    cut.setAttribute("aria-valuetext", `${left} waiting on you`);
    go.textContent = line > 4 ? "Put them to work" : "Bring the mess back";
    count(left, lively);
    const x = line / 100 * L.w;
    stage.querySelectorAll(".pupils").forEach((eyes, i) => {
      const far = x - L.at[i][0];
      eyes.setAttribute("transform", `translate(${Math.max(-5, Math.min(5, far / 40))} 2)`);
    });
  }

  function count(to, lively) {
    cancelAnimationFrame(tick);
    if (!lively || still.matches) { shown = to; total.textContent = to; return; }
    const from = shown, start = performance.now();
    const step = (now) => {
      const part = Math.min(1, (now - start) / 420);
      shown = Math.round(from + (to - from) * part);
      total.textContent = shown;
      if (part < 1) tick = requestAnimationFrame(step);
    };
    tick = requestAnimationFrame(step);
  }

  /* The line passes a pile: the paper whirls off it and the worker jumps up. */
  function wake(i) {
    const [x, y] = L.at[i];
    stage.querySelector(`.hop[data-i="${i}"]`).animate([
      { transform: "translateY(34px) scale(1.15, 0.5)" },
      { transform: "translateY(-44px) scale(0.92, 1.1)", offset: 0.4 },
      { transform: "translateY(0) scale(1.08, 0.9)", offset: 0.72 },
      { transform: "none" },
    ], { duration: 620, easing: "ease-out" });
    for (let k = 0; k < 9; k++) {
      const sheet = document.createElement("span");
      sheet.className = "loose";
      sheet.style.left = x / L.w * 100 + "%";
      sheet.style.top = (y - 40 - k * 14) / L.h * 100 + "%";
      stage.append(sheet);
      const out = 60 + Math.random() * 130, up = -60 - Math.random() * 150, turn = 180 + Math.random() * 360;
      sheet.animate([
        { transform: "translate(-50%, 0) rotate(0)", opacity: 1 },
        { transform: `translate(${out * 0.6}px, ${up}px) rotate(${turn * 0.6}deg)`, opacity: 1, offset: 0.55 },
        { transform: `translate(${out}px, ${up * 0.5}px) rotate(${turn}deg) scale(0.2)`, opacity: 0 },
      ], { duration: 700 + Math.random() * 350, easing: "cubic-bezier(0.2, 0.7, 0.4, 1)" }).finished.then(() => sheet.remove(), () => sheet.remove());
    }
  }

  function tell(i) {
    open = i;
    bubble.hidden = i < 0;
    if (i < 0) return;
    const person = CREW[i];
    bubble.replaceChildren();
    const title = document.createElement("b");
    title.textContent = awake[i] ? person.name : person.pile;
    const words = document.createElement("p");
    words.textContent = awake[i] ? person.caught : person.todo;
    bubble.append(title, words);
    if (awake[i]) {
      const more = document.createElement("a");
      more.href = "#" + person.id;
      more.textContent = "See its résumé";
      more.addEventListener("click", () => document.querySelector(`#${person.id} .tab`)?.click());
      bubble.append(more);
    }
    const [x, y] = L.at[i];
    const w = desk.clientWidth, h = desk.clientHeight, half = bubble.offsetWidth / 2;
    const mid = x / L.w * w;
    const at = Math.max(half + 8, Math.min(w - half - 8, mid));
    const head = (awake[i] ? 172 : Math.min(260, CREW[i].sheets * L.tall * 10.5 + 30)) / L.h * h;
    const foot = y / L.h * h - head;
    const above = foot - bubble.offsetHeight > 6;
    bubble.classList.toggle("under", !above);
    bubble.style.left = at + "px";
    bubble.style.top = (above ? foot - bubble.offsetHeight - 12 : y / L.h * h + 62) + "px";
    bubble.style.setProperty("--tail", mid - at + half + "px");
    if (!still.matches) bubble.animate([{ transform: "translateX(-50%) scale(0.85)", opacity: 0 }, { transform: "translateX(-50%)", opacity: 1 }], { duration: 300, easing: spring });
  }

  function sweep(to, time = 1700) {
    cancelAnimationFrame(frame);
    if (still.matches) return set(to);
    const from = line, start = performance.now();
    const step = (now) => {
      const part = Math.min(1, (now - start) / time);
      set(from + (to - from) * (part < 0.5 ? 2 * part * part : 1 - (2 - 2 * part) ** 2 / 2));
      if (part < 1) frame = requestAnimationFrame(step);
    };
    frame = requestAnimationFrame(step);
  }

  /* Drag from anywhere on the picture. A press that does not move is a tap. */
  let from = null, dragged = false;
  const where = (event) => { const box = desk.getBoundingClientRect(); return (event.clientX - box.left) / box.width * 100; };
  const touch = () => { touched = true; desk.classList.add("touched"); cancelAnimationFrame(frame); };
  desk.addEventListener("pointerdown", (event) => { if (event.button || event.target.closest(".bubble, .hold")) return; from = event.clientX; dragged = false; });
  addEventListener("pointermove", (event) => {
    if (from === null) return;
    if (!dragged && Math.abs(event.clientX - from) < 6) return;
    if (!dragged) { dragged = true; touch(); tell(-1); desk.classList.add("dragging"); }
    set(where(event));
  });
  const drop = (event) => {
    if (from === null) return;
    if (!dragged && event.type === "pointerup" && !event.target.closest(".tap, .bubble, .hold")) { touch(); tell(-1); sweep(where(event), 700); }
    from = null;
    desk.classList.remove("dragging");
  };
  addEventListener("pointerup", drop);
  addEventListener("pointercancel", drop);
  cut.addEventListener("input", () => { touch(); set(+cut.value); });
  go.addEventListener("click", () => { touch(); tell(-1); sweep(line > 4 ? 0 : 100, 2200); });
  document.addEventListener("keydown", (event) => { if (event.key === "Escape" && open >= 0) { const tap = taps[open]; tell(-1); tap.focus(); } });
  hold.addEventListener("click", () => {
    const paused = desk.classList.toggle("paused");
    hold.setAttribute("aria-label", paused ? "Play the background motion" : "Pause the background motion");
  });

  /* The same worker, for other parts of the page. */
  for (const spot of document.querySelectorAll("[data-worker]")) {
    const i = +spot.dataset.worker;
    spot.innerHTML = `<svg viewBox="-74 -136 148 146" aria-hidden="true">${worker([0, 0], CREW[i], i, { size: 1, text: 1 }).replace(/<g transform="translate\([^"]*"><rect[^>]*fill="#fff"\/><text.*$/, "")}</svg>`;
  }

  section.hidden = false;
  build();
  narrow.addEventListener("change", build);
  addEventListener("resize", () => tell(-1));
  if (still.matches) { hold.hidden = true; set(L.rest, false); }
  new IntersectionObserver((entries) => {
    const seen = entries[0].intersectionRatio;
    desk.classList.toggle("away", seen === 0);
    if (seen > 0.5 && !touched && line === 100) sweep(L.rest, 1500);
  }, { threshold: [0, 0.55] }).observe(desk);
}
