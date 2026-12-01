// Step through a project's media: arrows, swipe, and the arrow keys on a focused picture. Videos play muted on a
// loop while shown, or wait for a press when the visitor turned motion off.
const still = matchMedia("(prefers-reduced-motion: reduce)").matches;
function show(box, n) {
  const slides = [...box.querySelectorAll(".slide")];
  if (slides.length < 2) return;
  const i = (n + slides.length) % slides.length;
  slides.forEach((s, k) => {
    s.classList.toggle("on", k === i);
    const v = s.querySelector("video");
    if (v) k === i && !still ? v.play().catch(() => {}) : v.pause();
  });
  box.dataset.at = i;
  const c = box.querySelector(".mcount");
  if (c) c.textContent = `${i + 1} of ${slides.length}`;
}
for (const box of document.querySelectorAll(".media")) {
  const at = () => Number(box.dataset.at || 0);
  box.querySelector(".prev")?.addEventListener("click", (e) => { e.preventDefault(); e.stopPropagation(); show(box, at() - 1); });
  box.querySelector(".next")?.addEventListener("click", (e) => { e.preventDefault(); e.stopPropagation(); show(box, at() + 1); });
  box.addEventListener("keydown", (e) => { if (e.key === "ArrowRight") show(box, at() + 1); if (e.key === "ArrowLeft") show(box, at() - 1); });
  let x = null;
  box.addEventListener("pointerdown", (e) => { x = e.clientX; });
  box.addEventListener("pointerup", (e) => { if (x != null && Math.abs(e.clientX - x) > 40) show(box, at() + (e.clientX < x ? 1 : -1)); x = null; });
  const v = box.querySelector(".slide.on video");
  if (v) { if (still) v.controls = true; else v.play().catch(() => {}); }
}

// The thanks page's "Copy the link" button, and a check on the waitlist email before the round trip.
for (const b of document.querySelectorAll("[data-copy]")) {
  b.addEventListener("click", async () => {
    try { await navigator.clipboard.writeText(b.dataset.copy); b.textContent = "Link copied"; }
    catch { b.textContent = b.dataset.copy; }
  });
}
const wl = document.querySelector(".wl-form");
if (wl) wl.addEventListener("submit", (e) => {
  const em = wl.querySelector("#wl-e");
  if (!em.value.trim() || !em.checkValidity()) {
    e.preventDefault();
    em.setAttribute("aria-invalid", "true");
    let msg = wl.querySelector(".wl-error");
    if (!msg) { msg = document.createElement("p"); msg.className = "wl-error"; msg.id = "wl-err"; msg.setAttribute("role", "alert"); wl.prepend(msg); }
    msg.textContent = em.value.trim() ? "That email address doesn't look right. Check it and try again." : "Enter your email to join the waitlist.";
    em.setAttribute("aria-describedby", "wl-err");
    em.focus();
  }
});

// The front page's turning Focus Timer holds still for anyone who has asked for less motion.
for (const v of document.querySelectorAll(".wl-video")) {
  if (still) { v.removeAttribute("autoplay"); v.pause(); v.controls = true; }
}
