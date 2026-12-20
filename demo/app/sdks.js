// Stand-in SDK clients for the demo. Each one talks to the real vendor's
// collection host so ConsentProof recognises it, but the demo harness answers
// every third-party call locally: nothing leaves the machine.

async function sha256(text) {
  const buf = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(text));
  return [...new Uint8Array(buf)].map(b => b.toString(16).padStart(2, "0")).join("");
}

function uuid() {
  return crypto.randomUUID();
}

function post(url, body, type = "application/json") {
  return fetch(url, { method: "POST", body, headers: { "content-type": type }, keepalive: true })
    .catch(() => {});
}

const Device = {
  installId: uuid().replace(/-/g, "").slice(0, 16),   // like an Android app instance ID
  advertisingId: uuid(),                                // like a Google Advertising ID
};

// Google Analytics for Firebase (stand-in)
const FirebaseAnalytics = {
  enabled: false,
  setAnalyticsCollectionEnabled(on) { this.enabled = on; },
  logEvent(name, params = {}) {
    if (!this.enabled) return;
    post("https://app-measurement.com/a", JSON.stringify({
      app_instance_id: Device.installId,
      platform: "android",
      events: [{ name, params, ts: Date.now() }],
    }));
  },
};

// AppsFlyer attribution (stand-in)
const AppsFlyer = {
  started: false,
  start() {
    this.started = true;
    post("https://launches.appsflyer.com/api/v6.13/androidevent?app_id=in.bazaarly.demo", JSON.stringify({
      advertising_id: Device.advertisingId, af_id: Device.installId, event: "af_install",
    }));
  },
  stop() { this.started = false; },
  logEvent(name) {
    if (!this.started) return;
    post("https://inapps.appsflyer.com/api/v6.13/androidevent?app_id=in.bazaarly.demo", JSON.stringify({
      advertising_id: Device.advertisingId, af_id: Device.installId, eventName: name,
    }));
  },
};

// Meta SDK / Conversions (stand-in): sends hashed email and phone, as real
// advanced matching does.
const MetaSdk = {
  async trackRegistration(email, phone) {
    const em = await sha256(email.trim().toLowerCase());
    const ph = await sha256(phone.replace(/\D/g, "").replace(/^(?!91)(\d{10})$/, "91$1"));
    fetch(`https://graph.facebook.com/v19.0/1234567890/activities?event=CompleteRegistration` +
          `&advertiser_id=${Device.advertisingId}&ud[em]=${em}&ud[ph]=${ph}`).catch(() => {});
  },
};

// CleverTap (stand-in): an engagement SDK added by the growth team and never
// declared in the consent notice.
const CleverTap = {
  onUserLogin(profile) {
    post("https://in1.clevertap-prod.com/a1?t=96", JSON.stringify([{
      type: "profile", profile: { Name: profile.name, Email: profile.email, Phone: profile.phone },
      clevertap_id: Device.installId,
    }]));
  },
};

// Sentry crash reporting (stand-in). sendDefaultPii controls whether user
// identity is attached to events.
const Sentry = {
  sendDefaultPii: true,
  user: null,
  setUser(u) { this.user = u; },
  captureMessage(message) {
    const user = this.sendDefaultPii && this.user ? { email: this.user.email } : {};
    const header = JSON.stringify({ event_id: uuid().replace(/-/g, ""), sent_at: new Date().toISOString() });
    const itemHeader = JSON.stringify({ type: "event" });
    const event = JSON.stringify({ message, level: "warning", user, contexts: { device: { device_id: Device.installId } } });
    post("https://o450123.ingest.sentry.io/api/450123/envelope/", [header, itemHeader, event].join("\n"),
         "application/x-sentry-envelope");
  },
};

// Razorpay checkout (stand-in): essential payment processing.
const Razorpay = {
  createPayment({ amount, email, phone, vpa }) {
    post("https://api.razorpay.com/v1/payments/create/ajax", new URLSearchParams({
      amount: String(amount), currency: "INR", email, contact: phone, method: "upi", vpa,
    }).toString(), "application/x-www-form-urlencoded");
  },
};
