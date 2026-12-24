/* Home page: one quote that pulls apart into its pages. Without this file the pages simply sit side by side. */
{
  const pages = document.querySelector(".pages");
  const pull = document.querySelector(".pull");
  const button = pull.querySelector("button");
  const slide = pull.querySelector("input");
  const still = matchMedia("(prefers-reduced-motion: reduce)");
  let now = 1, frame = 0, used = false;

  function set(value) {
    now = value;
    pages.style.setProperty("--s", value.toFixed(4));
    pages.classList.toggle("settled", value === 1);
    slide.value = value * 100;
    button.textContent = value > 0.5 ? "Put it back together" : "Pull it apart";
  }

  function glide(to) {
    cancelAnimationFrame(frame);
    if (still.matches) return set(to);
    const from = now, start = performance.now();
    pages.classList.remove("settled");
    const step = (time) => {
      const part = Math.min(1, (time - start) / 950);
      /* Overshoots a little on the way out, so the pages feel like they were let go. */
      const ease = to > from ? 1 + 2.1 * (part - 1) ** 3 + 1.1 * (part - 1) ** 2 : 1 - (1 - part) ** 3;
      set(part < 1 ? Math.max(0, from + (to - from) * ease) : to);
      if (part < 1) frame = requestAnimationFrame(step);
    };
    frame = requestAnimationFrame(step);
  }

  pull.hidden = false;
  slide.addEventListener("input", () => { used = true; cancelAnimationFrame(frame); set(slide.value / 100); });
  button.addEventListener("click", () => { used = true; pages.scrollTo({ left: 0, behavior: "smooth" }); glide(now > 0.5 ? 0 : 1); });

  if (!still.matches) {
    set(0);
    const seen = new IntersectionObserver((entries) => {
      if (!entries[0].isIntersecting) return;
      seen.disconnect();
      setTimeout(() => { if (!used) glide(1); }, 350);
    }, { threshold: 0.7 });
    seen.observe(pages);
  } else set(1);
}
