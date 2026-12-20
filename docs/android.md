# Testing an Android app

ConsentProof records an app's traffic through mitmproxy. Use an emulator image **without**
Google Play (a "Google APIs" image), because Play images do not let you install a system CA.

## 1. Start the recorder

```bash
mitmdump -p 8080 -s consentproof/capture/mitm_addon.py --set consentproof_out=out/android.jsonl
```

Add `--set consentproof_child_user=true` when testing a child account.

## 2. Start the emulator behind the proxy

```bash
emulator -avd Pixel_API_34 -writable-system -http-proxy 127.0.0.1:8080
```

## 3. Trust the mitmproxy certificate

Android 7 and later ignore user-installed CAs for apps, so install it as a system CA.
mitmproxy's own guide covers the steps for each Android version:
<https://docs.mitmproxy.org/stable/howto-install-system-trusted-ca-android/>

For a debug build of your own app, an easier route is a `network_security_config.xml` that
trusts user certificates in debug builds only.

## 4. Use the app and mark consent moments

Install a fresh copy of the app, so you see what happens before consent:

```bash
adb install -r app-debug.apk
```

Walk through the journey. Each time the user makes a consent choice, record it.

From a terminal:

```bash
consentproof mark out/android.jsonl consent --grant analytics --deny marketing
```

```bash
consentproof mark out/android.jsonl withdraw
```

Or from the device's browser, which the addon answers without going online:

- `http://consentproof.mark/consent?grant=analytics&deny=marketing`
- `http://consentproof.mark/withdraw`
- `http://consentproof.mark/note?label=Signed+up`

Hand-added markers land a second or two after the tap. Pass `--marker-skew 2` to `analyze`
so requests the app sends right after the tap are not counted as pre-consent.

## 5. Analyse

Use the same synthetic identity you typed into the app:

```bash
consentproof analyze out/android.jsonl --notice notice.yaml --identity identity.yaml --marker-skew 2 -o out
```

## Certificate pinning

Some SDKs pin certificates, so their traffic fails through the proxy. In a debug build you
control, turn pinning off for testing. For a third-party release build, Frida-based unpinning
is the usual approach and should only be used on apps you are authorised to test.

## iOS

The same addon works. Set the device's Wi-Fi proxy to your machine, open `mitm.it` on the
device to install the profile, then enable full trust for it in Settings, General, About,
Certificate Trust Settings.
