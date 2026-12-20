# Rules

Every request to a host outside `first_party_domains` is judged at the moment it was sent.
Each personal-data category found in it is checked against the notice:

1. Is the recipient named in the notice? If not: **CP-003**, or **CP-006** for an unknown host.
2. Is this data category declared for a purpose that names this recipient? If not: **CP-004**.
3. Is one of those purposes a legitimate use, or currently granted? Then it is allowed.
4. Otherwise the purposes' state decides: withdrawn beyond the grace window gives **CP-005**,
   refused gives **CP-002**, not yet decided gives **CP-001**.

Findings are grouped by rule and recipient. Section numbers refer to the Digital Personal
Data Protection Act, 2023. They are indicative and are not legal advice.

## CP-001 Personal data shared before consent (high)

**Section 6(1).** Consent must be a clear affirmative action, given before processing.

Typical cause: SDK auto-initialisation at app start.
Fix: disable auto-init (manifest meta-data or Info.plist) and start the SDK from the consent
callback.

## CP-002 Personal data shared after the user refused (critical)

**Section 6(1).** A refusal must be honoured.

Typical cause: consent stored but not checked at each call site, or an SDK started before
the banner and never stopped.

## CP-003 Recipient not named in the consent notice (high; critical for direct identifiers)

**Section 5(1).** The notice must describe the personal data and the purpose of processing.

Typical cause: an SDK added by another team. Medium when the SDK was contacted but no
personal data was seen.

## CP-004 Data category not declared for this recipient (high)

**Sections 5(1) and 6(1).** Consent covers only the data and purpose described in the notice.

Typical cause: crash reporters attaching user email (Sentry `sendDefaultPii`), or analytics
events carrying profile fields.

## CP-005 Personal data shared after consent was withdrawn (critical)

**Section 6(6).** On withdrawal, the fiduciary must cease processing, and cause its
processors to cease, within a reasonable time.

`withdrawal_grace_seconds` in the notice sets how long in-flight requests are tolerated.
Fix: call each SDK's opt-out or stop API and clear its queued events.

## CP-006 Personal data sent to an unknown third party (high)

**Sections 5(1) and 8(2).** Processors must be engaged under a valid contract, and the
notice must cover the processing.

Add in-house or niche vendors to `custom_recipients` in the notice so they are recognised.

## CP-007 Tracking or ad profiling of a child (critical)

**Section 9(3).** No tracking, behavioural monitoring or targeted advertising directed at
children. Applies when the session is marked as a child user, whatever consent was given.

## CP-008 SDK contacted without consent, no personal data seen (low)

The connection itself exposes the device IP address and SDK fingerprint. Review the request
body by hand: encrypted or binary payloads can hide personal data from the detectors.
