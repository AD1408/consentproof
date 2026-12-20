// Shared helpers for the ConsentProof website.

export const SEV_RANK = { critical: 4, high: 3, medium: 2, low: 1, info: 0 };
export const SEV_COLOR = { critical: "#ff4d6d", high: "#ff9f43", medium: "#ffd166", low: "#8a96b3" };
export const CAT_COLOR = {
  analytics: "#5b8cff", advertising: "#ff3d7f", attribution: "#b48cff", engagement: "#ff8a3d",
  crash: "#ffd166", payments: "#2ee6a6", session_replay: "#ff6b6b", push: "#4dd4ff",
  support: "#9ae6b4", first_party: "#8a96b3", unknown: "#ff4d6d",
};
export const CAT_LABEL = {
  analytics: "Analytics", advertising: "Advertising", attribution: "Attribution", engagement: "Engagement",
  crash: "Crash reports", payments: "Payments", session_replay: "Session replay", push: "Push",
  support: "Support", first_party: "Your servers", unknown: "Unknown recipient",
};
const SHORT = {
  firebase_analytics: ["GA", "Firebase Analytics"], google_analytics: ["GA", "Google Analytics"],
  meta_sdk: ["META", "Meta"], appsflyer: ["AF", "AppsFlyer"], clevertap: ["CT", "CleverTap"],
  sentry: ["SEN", "Sentry"], razorpay: ["RZP", "Razorpay"], first_party: ["APP", "Your servers"],
  google_ads: ["ADS", "Google Ads"], crashlytics: ["CR", "Crashlytics"], mixpanel: ["MP", "Mixpanel"],
  amplitude: ["AMP", "Amplitude"], segment: ["SEG", "Segment"], moengage: ["MOE", "MoEngage"],
  webengage: ["WE", "WebEngage"], adjust: ["ADJ", "Adjust"], branch: ["BR", "Branch"],
  ms_clarity: ["CLR", "Clarity"], hotjar: ["HJ", "Hotjar"], tiktok: ["TT", "TikTok"],
};

export function shortName(id, name) {
  if (SHORT[id]) return SHORT[id];
  const clean = (name || id).replace(/^host:/, "");
  const words = clean.split(/[\s.\-_/()]+/).filter(Boolean);
  const abbr = (words.length > 1 ? words[0][0] + words[1][0] : clean.slice(0, 3)).toUpperCase();
  return [abbr, clean.length > 20 ? clean.slice(0, 19) + "…" : clean];
}

export function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

export function el(html) {
  const t = document.createElement("template");
  t.innerHTML = html.trim();
  return t.content.firstElementChild;
}

export function shortUrl(url, n = 56) {
  try {
    const u = new URL(url);
    const s = u.host + u.pathname;
    return s.length > n ? s.slice(0, n - 1) + "…" : s;
  } catch { return url; }
}

export function toast(msg, ms = 3800) {
  const box = document.getElementById("toasts");
  const t = el(`<div class="toast">${esc(msg)}</div>`);
  box.appendChild(t);
  setTimeout(() => t.remove(), ms);
}

export function tween(from, to, ms, fn) {
  const start = performance.now();
  const step = (now) => {
    const k = Math.min(1, (now - start) / ms);
    const e = 1 - Math.pow(1 - k, 3);
    fn(from + (to - from) * e);
    if (k < 1) requestAnimationFrame(step);
  };
  requestAnimationFrame(step);
}

export async function api(path, opts = {}) {
  const res = await fetch(path, {
    headers: { "content-type": "application/json" },
    ...opts,
    body: opts.body ? JSON.stringify(opts.body) : undefined,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || `Request failed (${res.status})`);
  return data;
}

export function gradeFor(score) {
  return score >= 90 ? "A" : score >= 75 ? "B" : score >= 60 ? "C" : score >= 40 ? "D" : "F";
}

export const PENALTY = { critical: 25, high: 15, medium: 7, low: 2 };
