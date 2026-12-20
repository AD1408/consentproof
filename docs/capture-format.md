# Capture format

A session is a JSON Lines file. Any tool can produce one, for example a HAR converter or a
custom proxy, as long as it writes these three record types.

```json
{"type": "session", "id": "4b9b76295a62", "started": 1797744446.52, "source": "browser",
 "meta": {"identity": {"email": "asha.verma.test@example.com"}, "child_user": false}}
{"type": "request", "ts": 1797744447.10, "method": "POST", "url": "https://app-measurement.com/a",
 "headers": {}, "body": "{\"app_instance_id\": \"f3a9c2e1b4d5a6c7\"}"}
{"type": "marker", "ts": 1797744448.00, "event": "consent", "purposes": {"analytics": true, "marketing": false}}
{"type": "marker", "ts": 1797744452.00, "event": "withdraw", "purposes": "all"}
{"type": "marker", "ts": 1797744453.00, "event": "note", "label": "Browses after withdrawal"}
```

- `ts` is Unix time in seconds. Records may appear in any order; they are sorted on load.
- `body` is text. Binary bodies should be decoded where possible; undecodable bytes are kept
  with replacement characters.
- `meta.identity` holds the synthetic identity used for canary matching. `--identity` on the
  command line overrides it.
- A `consent` marker with `false` for a purpose that was granted counts as a withdrawal of
  that purpose.
