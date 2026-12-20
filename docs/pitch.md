# Three-minute demo script

**0:00 The problem (30 s).**
"Every Indian app now shows a consent banner. Almost none can prove the banner works. The SDKs
inside the app decide what leaves the phone, and the DPDP Act makes the app publisher liable.
Enforcement starts on 13 May 2027."

**0:30 Live run (45 s).** Run `consentproof demo -o out`. While it runs:
"This is Bazaarly, a fictional shop. A tester grants analytics, refuses ads, signs up, pays
with UPI, then withdraws all consent and keeps browsing. ConsentProof records every request."

**1:15 The buggy report (60 s).** Open `out/report-buggy.html`.
- Point at the timeline: orange and red dots in the "no consent yet" band. Analytics and
  attribution started before the user said anything.
- Meta finding: "The user refused ads. Their email and phone still went to Meta, hashed with
  SHA-256. Pattern scanners miss this; we match the planted identity in hashed form."
- CleverTap: "An SDK the notice never mentions received the raw profile."
- Withdrawal: "After the user withdrew, analytics kept sending. That is section 6(6)."

**2:15 The fix (30 s).** Open `out/report-fixed.html`. Grade A, every dot green or grey.
"Same journey, SDKs gated on consent. And it runs in CI: `consentproof check` fails the build
when a release breaks consent."

**2:45 Close (15 s).**
"Consent platforms record what users chose. ConsentProof proves what apps actually do."

## Likely judge questions

- **Mobile apps?** The mitmproxy addon records Android and iOS traffic in the same format.
- **False positives?** Aadhaar needs a valid Verhoeff checksum; phone numbers need a key hint
  or a +91 prefix; canary matching is exact.
- **What does it not catch?** Screens not visited, server-side sharing, pinned SDKs.
