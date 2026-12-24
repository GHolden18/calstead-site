/* Home page: the headline that tries on jobs, and the candidates you can open and test.
   The page reads fine without this file; every card is simply open. */
{
  const still = matchMedia("(prefers-reduced-motion: reduce)");
  const spring = "cubic-bezier(0.3, 1.5, 0.5, 1)";
  const wait = (ms) => new Promise((done) => setTimeout(done, still.matches ? 0 : ms));
  const move = (el, frames, options) => still.matches ? null : el.animate(frames, { fill: "backwards", ...options });

  /* Headline: three jobs, then "employee". Screen readers only ever get "employee". */
  const role = document.querySelector(".role");
  if (role && !still.matches) {
    const name = role.textContent;
    const h1 = role.closest("h1");
    const jobs = ["quote prepper", "claims clerk", "invoice matcher", name];
    (async () => {
      await wait(900);
      h1.setAttribute("aria-label", "Hire an AI " + name);
      for (const job of jobs) {
        await role.animate([{ transform: "none", opacity: 1 }, { transform: "translateY(-0.35em)", opacity: 0 }], { duration: 140, easing: "ease-in" }).finished;
        role.textContent = job;
        role.animate([{ transform: "translateY(0.45em) scale(0.96)", opacity: 0 }, { transform: "none", opacity: 1 }], { duration: 380, easing: spring });
        await wait(820);
      }
      h1.removeAttribute("aria-label");
    })();
  }

  const roster = document.querySelector(".roster");
  const cards = [...roster.querySelectorAll(".resume")].map(setUp);
  roster.classList.add("live");
  cards[0].open(false);

  /* The first card shows how it goes once, when it scrolls into view. */
  const seen = new IntersectionObserver((entries) => {
    if (!entries[0].isIntersecting) return;
    seen.disconnect();
    cards[0].demo();
  }, { threshold: 0.6 });
  seen.observe(cards[0].work);

  function setUp(card) {
    const work = card.querySelector(".work");
    const paper = work.querySelector(".sample");
    const panel = card.querySelector(".panel");
    const title = card.querySelector("h3");
    const spots = [...work.querySelectorAll("[data-spot]")];
    const flags = spots.filter((spot) => spot.classList.contains("flag"));
    const done = work.querySelector(".done");
    let run = 0;          // a newer run cancels an older one
    let touched = false;

    const tab = document.createElement("button");
    tab.type = "button";
    tab.className = "tab";
    tab.textContent = title.textContent;
    panel.id = card.id + "-panel";
    tab.setAttribute("aria-controls", panel.id);
    title.replaceChildren(tab);

    for (const spot of spots) {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "spot";
      const label = spot.querySelector("span, th");
      button.textContent = label.textContent;
      label.replaceChildren(button);
      const value = spot.querySelector("[data-before]");
      if (value) value.dataset.after = value.textContent;
      spot.addEventListener("click", () => guess(spot));
    }

    const play = document.createElement("div");
    play.className = "play";
    const check = document.createElement("button");
    check.type = "button";
    const say = document.createElement("p");
    say.setAttribute("role", "status");
    play.append(check, say);
    work.append(play);

    const left = () => flags.filter((spot) => !spot.classList.contains("caught")).length;

    function reset() {
      run++;
      work.classList.remove("checked");
      done.setAttribute("aria-hidden", "true");
      for (const spot of spots) {
        spot.classList.remove("caught", "fine");
        const value = spot.querySelector("[data-before]");
        if (value) value.textContent = value.dataset.before;
      }
      check.textContent = "Let it check";
      say.textContent = flags.length > 1 ? `Or tap the ${flags.length} problems yourself` : "Or tap the problem yourself";
    }

    function catchIt(spot) {
      spot.classList.add("caught");
      const value = spot.querySelector("[data-before]");
      if (value) value.textContent = value.dataset.after;
      move(spot, [{ transform: "scale(1)" }, { transform: "scale(1.06)" }, { transform: "scale(1)" }], { duration: 380, easing: "ease-out" });
    }

    function finish(message) {
      work.classList.add("checked");
      done.removeAttribute("aria-hidden");
      move(done, [{ transform: "translateY(10px)", opacity: 0 }, { transform: "none", opacity: 1 }], { duration: 380, easing: spring });
      check.textContent = "Try again";
      say.textContent = message;
    }

    function guess(spot) {
      touched = true;
      if (work.classList.contains("checked") || spot.classList.contains("caught")) return;
      run++;
      if (!spot.classList.contains("flag")) {
        spot.classList.add("fine");
        say.textContent = "That one’s fine. Keep looking.";
        move(spot, [0, -6, 6, -3, 0].map((x) => ({ transform: `translateX(${x}px)` })), { duration: 280 });
        return;
      }
      catchIt(spot);
      burst(spot);
      if (left()) say.textContent = `Good eye. ${left()} more to find.`;
      else finish("Good eye. You’re hired too.");
    }

    async function sweep() {
      const mine = ++run;
      say.textContent = "Checking…";
      const beam = document.createElement("span");
      beam.className = "beam";
      const height = paper.clientHeight;
      const top = paper.getBoundingClientRect().top;
      const time = 1400;
      if (!still.matches) {
        paper.append(beam);
        beam.animate([{ transform: "none" }, { transform: `translateY(${height - 4}px)` }], { duration: time, fill: "forwards" }).finished.then(() => beam.remove());
      }
      const order = flags.map((spot) => {
        const box = spot.getBoundingClientRect();
        return [spot, (box.top + box.height / 2 - top) / height * time];
      }).sort((a, b) => a[1] - b[1]);
      let past = 0;
      for (const [spot, at] of order) {
        await wait(at - past);
        past = at;
        if (mine !== run) return beam.remove();
        if (!spot.classList.contains("caught")) catchIt(spot);
      }
      await wait(time - past);
      if (mine === run) finish((flags.length > 1 ? "Caught both." : "Caught it."));
    }

    check.addEventListener("click", () => {
      touched = true;
      if (work.classList.contains("checked")) reset();
      else sweep();
    });

    function open(animate = true) {
      for (const other of roster.querySelectorAll(".resume")) {
        const on = other === card;
        other.classList.toggle("on", on);
        other.querySelector(".tab").setAttribute("aria-expanded", on);
      }
      reset();
      if (!animate) return;
      move(paper, [{ transform: "translateY(60px) rotate(4deg)", opacity: 0 }, { transform: "none", opacity: 1 }], { duration: 520, delay: 160, easing: spring });
      spots.forEach((spot, i) => move(spot, [{ opacity: 0 }, { opacity: 1 }], { duration: 200, delay: 420 + i * 90 }));
    }

    tab.addEventListener("click", () => {
      if (card.classList.contains("on")) return;
      const before = tab.getBoundingClientRect().top;
      open();
      /* Stacked on a phone: closing the card above must not push this one off the screen. */
      const shift = tab.getBoundingClientRect().top - before;
      if (Math.abs(shift) > 1) scrollBy({ top: shift, behavior: "instant" });
    });

    reset();
    return { open, work, demo: async () => { await wait(500); if (!touched && card.classList.contains("on")) sweep(); } };
  }

  /* Name your own job, and the email to us starts with it. */
  const job = document.getElementById("bottleneck");
  const ask = document.getElementById("ask");
  const chips = [...document.querySelectorAll(".chips button")];
  // What the job costs: hours a week × cost per hour × 50 weeks.
  const hours = document.getElementById("job-hours");
  const rate = document.getElementById("job-rate");
  const year = document.querySelector(".year");
  const amount = (el) => Math.min(Math.max(parseFloat(el.value) || 0, 0), Number(el.max));
  let own = false; // the email only quotes numbers the visitor typed, never our examples
  const write = () => {
    const what = job.value.trim();
    const picked = chips.some((chip) => chip.textContent === what);
    const cost = "$" + Math.round(amount(hours) * amount(rate) * 50).toLocaleString("en-US");
    year.querySelector("b").textContent = cost;
    year.querySelector("span").textContent = "a year on " + (picked ? what[0].toLowerCase() + what.slice(1) : what || "that job");
    for (const chip of chips) chip.setAttribute("aria-pressed", chip.textContent === what);
    const lines = [];
    if (what) lines.push(`The job that slows us down: ${what}`);
    if (own) lines.push(`It takes about ${amount(hours)} hours a week, or ${cost} a year.`);
    ask.href = "mailto:founder@calsteadstudios.com?subject=" + encodeURIComponent(what ? "A job for an AI employee: " + what : "A job for an AI employee")
      + (lines.length ? "&body=" + encodeURIComponent(`Hi Calstead,\n\n${lines.join("\n\n")}\n\nHow we do it today:\n`) : "");
  };
  document.querySelector(".price-it").hidden = false;
  year.hidden = false;
  for (const el of [hours, rate]) el.addEventListener("input", () => { own = true; write(); });
  document.querySelector(".pick").hidden = false;
  job.addEventListener("input", write);
  for (const chip of chips) chip.addEventListener("click", () => { job.value = chip.textContent; write(); });
  write();

  function burst(spot) {
    if (still.matches) return;
    const box = spot.getBoundingClientRect();
    const colors = ["#7A2BE8", "#B07CFF", "#FFB27A", "#C2410C"];
    for (let i = 0; i < 18; i++) {
      const bit = document.createElement("span");
      const turn = i / 18 * Math.PI * 2;
      const far = 60 + Math.random() * 70;
      bit.className = "bit";
      bit.style.cssText = `left:${box.left + box.width / 2}px;top:${box.top + box.height / 2}px;background:${colors[i % 4]}`;
      document.body.append(bit);
      bit.animate([{ transform: "scale(1)", opacity: 1 }, { transform: `translate(${Math.cos(turn) * far}px, ${Math.sin(turn) * far}px) scale(0.2)`, opacity: 0 }], { duration: 650, easing: "cubic-bezier(0.1, 0.8, 0.3, 1)" }).finished.then(() => bit.remove());
    }
  }
}
