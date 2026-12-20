// Visual effects: loading screen, cursor spotlight, count-ups, button ripples,
// sliding nav indicator, scroll progress, typewriter text and confetti.
// Everything here is decoration: the site works without it, and it steps
// aside when the user prefers reduced motion.

export const REDUCED = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

// ---------------------------------------------------------------- loader

const LOADER_MSGS = [
  "Loading the consent rules…",
  "Loading 24 SDK signatures…",
  "Arming the personal-data detectors…",
  "Preparing the live stage…",
];

export function startLoader() {
  const root = document.getElementById("loader");
  if (!root) return { done: async () => {} };
  const bar = root.querySelector(".loader-bar span");
  const msg = root.querySelector(".loader-msg");
  const t0 = performance.now();
  let i = 0, pct = 8, finished = false;
  bar.style.width = pct + "%";
  const tick = setInterval(() => {
    if (finished) return;
    pct = Math.min(88, pct + 7 + Math.random() * 10);
    bar.style.width = pct + "%";
    i = (i + 1) % LOADER_MSGS.length;
    msg.classList.remove("swap"); void msg.offsetWidth; msg.classList.add("swap");
    msg.textContent = LOADER_MSGS[i];
  }, 380);
  return {
    async done() {
      const min = REDUCED ? 0 : 1500;
      const wait = Math.max(0, min - (performance.now() - t0));
      await new Promise(r => setTimeout(r, wait));
      finished = true; clearInterval(tick);
      bar.style.width = "100%";
      msg.textContent = "Ready";
      root.classList.add("check");
      await new Promise(r => setTimeout(r, REDUCED ? 0 : 450));
      root.classList.add("out");
      document.body.classList.add("ready");
      setTimeout(() => root.remove(), 900);
    },
  };
}

// ---------------------------------------------------------------- spotlight

const SPOT = ".card, .how-card, .rule-card, .stat, .drop, .now, .results-hero, .cta-band, .fcard";

export function spotlight() {
  if (REDUCED || matchMedia("(hover: none)").matches) return;
  let last = null;
  document.addEventListener("pointermove", (e) => {
    const t = e.target.closest?.(SPOT);
    if (last && last !== t) last.classList.remove("lit");
    if (!t) { last = null; return; }
    const r = t.getBoundingClientRect();
    t.style.setProperty("--mx", `${e.clientX - r.left}px`);
    t.style.setProperty("--my", `${e.clientY - r.top}px`);
    t.classList.add("lit");
    last = t;
  }, { passive: true });
}

// ---------------------------------------------------------------- count-up

export function countUp(node) {
  const to = Number(node.dataset.count);
  if (!Number.isFinite(to)) return;
  if (REDUCED) { node.textContent = to; return; }
  const dur = 1200, start = performance.now();
  const step = (now) => {
    const k = Math.min(1, (now - start) / dur);
    node.textContent = Math.round(to * (1 - Math.pow(1 - k, 3)));
    if (k < 1) requestAnimationFrame(step);
  };
  requestAnimationFrame(step);
}

// ---------------------------------------------------------------- ripple

export function ripples() {
  document.addEventListener("pointerdown", (e) => {
    const b = e.target.closest?.(".btn, .seg button");
    if (!b || b.disabled || REDUCED) return;
    const r = b.getBoundingClientRect();
    const d = Math.max(r.width, r.height) * 2;
    const s = document.createElement("span");
    s.className = "ripple";
    s.style.cssText = `width:${d}px;height:${d}px;left:${e.clientX - r.left - d / 2}px;top:${e.clientY - r.top - d / 2}px`;
    b.appendChild(s);
    setTimeout(() => s.remove(), 650);
  });
}

// ---------------------------------------------------------------- nav

export function moveNavIndicator() {
  const wrap = document.querySelector(".nav-links");
  const ind = wrap?.querySelector(".nav-ind");
  const a = wrap?.querySelector("a.active");
  if (!ind) return;
  if (!a || !a.offsetWidth) { ind.style.opacity = 0; return; }
  ind.style.opacity = 1;
  ind.style.width = `${a.offsetWidth}px`;
  ind.style.transform = `translateX(${a.offsetLeft}px)`;
}

export function scrollProgress() {
  const bar = document.querySelector(".scroll-bar");
  if (!bar) return;
  const update = () => {
    const h = document.documentElement.scrollHeight - innerHeight;
    bar.style.transform = `scaleX(${h > 0 ? scrollY / h : 0})`;
  };
  addEventListener("scroll", update, { passive: true });
  addEventListener("resize", () => { update(); moveNavIndicator(); });
  update();
}

// ---------------------------------------------------------------- typewriter

export function typeInto(node, text, speed = 16) {
  if (node._typing) clearInterval(node._typing);
  if (REDUCED || !text) { node.textContent = text; return; }
  node.textContent = "";
  node.classList.add("typing");
  let i = 0;
  node._typing = setInterval(() => {
    i += text.length > 40 ? 2 : 1;
    node.textContent = text.slice(0, i);
    if (i >= text.length) { clearInterval(node._typing); node._typing = null; node.classList.remove("typing"); }
  }, speed);
}

// ---------------------------------------------------------------- confetti

export function confetti(count = 140) {
  if (REDUCED) return;
  const c = document.createElement("canvas");
  c.className = "confetti";
  const dpr = Math.min(2, devicePixelRatio || 1);
  c.width = innerWidth * dpr; c.height = innerHeight * dpr;
  document.body.appendChild(c);
  const ctx = c.getContext("2d");
  ctx.scale(dpr, dpr);
  const colors = ["#38bdf8", "#a78bfa", "#f472d0", "#2ee6a6", "#ffd166"];
  const parts = Array.from({ length: count }, () => ({
    x: innerWidth / 2 + (Math.random() - 0.5) * 200, y: innerHeight * 0.35,
    vx: (Math.random() - 0.5) * 14, vy: -Math.random() * 14 - 4,
    w: 6 + Math.random() * 6, h: 8 + Math.random() * 8,
    r: Math.random() * Math.PI, vr: (Math.random() - 0.5) * 0.3,
    color: colors[(Math.random() * colors.length) | 0],
  }));
  const start = performance.now();
  const frame = (now) => {
    const t = now - start;
    ctx.clearRect(0, 0, innerWidth, innerHeight);
    for (const p of parts) {
      p.vy += 0.32; p.vx *= 0.99; p.x += p.vx; p.y += p.vy; p.r += p.vr;
      ctx.save(); ctx.globalAlpha = Math.max(0, 1 - t / 3200);
      ctx.translate(p.x, p.y); ctx.rotate(p.r); ctx.fillStyle = p.color;
      ctx.fillRect(-p.w / 2, -p.h / 2, p.w, p.h * Math.abs(Math.cos(p.r * 2)));
      ctx.restore();
    }
    if (t < 3200) requestAnimationFrame(frame); else c.remove();
  };
  requestAnimationFrame(frame);
}
