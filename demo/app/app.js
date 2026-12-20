// Bazaarly demo app. Two builds:
//   ?build=buggy  (default) has five common consent bugs
//   ?build=fixed  gates every SDK on the user's consent
// The bugs are marked BUG below; the fixed build shows the correct pattern.

const BUILD = new URLSearchParams(location.search).get("build") === "fixed" ? "fixed" : "buggy";
const FIXED = BUILD === "fixed";
document.getElementById("build-label").textContent = FIXED ? "fixed build" : "buggy build";

const consent = { analytics: null, marketing: null };   // null = not decided yet
let user = null;
let cart = [];

const PRODUCTS = [
  { id: 1, name: "Masala chai sampler", price: 349, color: "#f4d9b8" },
  { id: 2, name: "Handloom cotton stole", price: 899, color: "#cfe3d6" },
  { id: 3, name: "Brass diya set", price: 1199, color: "#f1e2a8" },
  { id: 4, name: "Jaipur blue mug", price: 499, color: "#cbdcf2" },
];

// ---------------------------------------------------------------- SDK startup

if (!FIXED) {
  // BUG 1: analytics and attribution start at launch, before any consent.
  FirebaseAnalytics.setAnalyticsCollectionEnabled(true);
  FirebaseAnalytics.logEvent("app_open");
  AppsFlyer.start();
}

function applyConsent() {
  if (FIXED) {
    FirebaseAnalytics.setAnalyticsCollectionEnabled(consent.analytics === true);
    Sentry.sendDefaultPii = false;
    if (consent.marketing === true && !AppsFlyer.started) AppsFlyer.start();
    if (consent.marketing !== true && AppsFlyer.started) AppsFlyer.stop();
    if (consent.analytics) FirebaseAnalytics.logEvent("app_open");
  }
  // BUG 2 (buggy build): consent choices are stored but never applied to SDKs.
  document.getElementById("consent-banner").classList.add("hidden");
}

function withdrawAll() {
  consent.analytics = false;
  consent.marketing = false;
  if (FIXED) {
    FirebaseAnalytics.setAnalyticsCollectionEnabled(false);
    AppsFlyer.stop();
  } else {
    // BUG 3: only the ad SDK is stopped; analytics keeps collecting after withdrawal.
    AppsFlyer.stop();
  }
  renderPrivacy();
}

// ---------------------------------------------------------------- UI

function renderProducts() {
  const grid = document.getElementById("products");
  grid.innerHTML = "";
  for (const p of PRODUCTS) {
    const card = document.createElement("div");
    card.className = "product";
    card.innerHTML = `<div class="img" style="background:${p.color}"></div>
      <div>${p.name}</div><div class="price">₹${p.price}</div>
      <button class="add-to-cart">Add to cart</button>`;
    card.addEventListener("click", (e) => {
      if (e.target.classList.contains("add-to-cart")) {
        cart.push(p);
        document.getElementById("cart-count").textContent = String(cart.length);
        FirebaseAnalytics.logEvent("add_to_cart", { item_id: p.id, value: p.price });
        AppsFlyer.logEvent("af_add_to_cart");
      } else {
        FirebaseAnalytics.logEvent("view_item", { item_id: p.id });
      }
    });
    grid.appendChild(card);
  }
}

function renderPrivacy() {
  const fmt = (v) => (v === true ? "granted" : v === false ? "off" : "not decided");
  document.getElementById("privacy-state").textContent =
    `Analytics: ${fmt(consent.analytics)}. Ads and attribution: ${fmt(consent.marketing)}.`;
}

document.getElementById("consent-accept").onclick = () => {
  consent.analytics = true; consent.marketing = true; applyConsent();
};
document.getElementById("consent-reject").onclick = () => {
  consent.analytics = false; consent.marketing = false; applyConsent();
};
document.getElementById("consent-customize").onclick = () => {
  document.getElementById("consent-choices").classList.remove("hidden");
  document.getElementById("consent-save").classList.remove("hidden");
  document.getElementById("consent-customize").classList.add("hidden");
};
document.getElementById("consent-save").onclick = () => {
  consent.analytics = document.getElementById("purpose-analytics").checked;
  consent.marketing = document.getElementById("purpose-marketing").checked;
  applyConsent();
};

document.getElementById("signup-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  user = {
    name: document.getElementById("name").value,
    email: document.getElementById("email").value,
    phone: document.getElementById("phone").value,
  };
  await fetch("/api/signup", { method: "POST", body: JSON.stringify(user),
                               headers: { "content-type": "application/json" } }).catch(() => {});
  Sentry.setUser(user);
  FirebaseAnalytics.logEvent("sign_up", { method: "email" });
  if (!FIXED || consent.marketing === true) {
    // BUG 4 (buggy build): hashed email and phone go to Meta even when ads consent was refused.
    MetaSdk.trackRegistration(user.email, user.phone);
    AppsFlyer.logEvent("af_complete_registration");
  }
  if (!FIXED) {
    // BUG 5: an engagement SDK the notice never mentions receives the raw profile.
    CleverTap.onUserLogin(user);
  }
  document.getElementById("signup-ok").classList.remove("hidden");
});

document.getElementById("checkout").onclick = () => {
  const amount = cart.reduce((s, p) => s + p.price, 0) * 100;
  Razorpay.createPayment({
    amount, email: user ? user.email : "", phone: user ? user.phone : "",
    vpa: document.getElementById("upi").value,
  });
  // A slow-network warning is reported to Sentry. The buggy build attaches the email
  // (sendDefaultPii left on), which the notice does not declare for crash reports.
  if (!FIXED || consent.analytics === true) Sentry.captureMessage("checkout latency above 3s");
  FirebaseAnalytics.logEvent("begin_checkout", { value: amount / 100 });
  document.getElementById("paid").classList.remove("hidden");
};

document.getElementById("open-privacy").onclick = () => {
  renderPrivacy();
  document.getElementById("privacy-modal").classList.remove("hidden");
};
document.getElementById("privacy-close").onclick = () =>
  document.getElementById("privacy-modal").classList.add("hidden");
document.getElementById("withdraw-all").onclick = () => {
  withdrawAll();
  document.getElementById("privacy-modal").classList.add("hidden");
};

renderProducts();
