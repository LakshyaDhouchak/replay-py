# Privacy

Replay stores data about failing requests, so it redacts first and stores
second. Nothing is sent anywhere.

## What is redacted

Redaction runs inside the capture path, before anything is written.

| Where | Rule |
| --- | --- |
| Headers | Names in `redact_headers` (default `authorization`, `proxy-authorization`, `cookie`, `set-cookie`, `x-api-key`), **and** any header whose name contains `token`, `secret`, `password`, `passwd`, `credential`, `api_key` or `private_key` (so `X-Auth-Token` is covered) |
| Cookies | Always whole-header; cookie values are never stored |
| Query parameters | Names in `redact_query_parameters` (default `token`, `access_token`, `refresh_token`, `api_key`, `password`, `secret`); `-` and `_` are equivalent, case ignored |
| JSON body fields | At any depth: names in `redact_body_fields`, a built-in list (`password`, `secret`, `token`, `api_key`, `client_secret`, `private_key`, `authorization`, `credential(s)`, `session`, `session_id`, `ssn`, `credit_card`, `card_number`, `cvv`, ...), and any name containing `password`, `passwd`, `secret`, `token`, `credential`, `api_key` or `private_key` |
| Free text (text/XML/form bodies, non-JSON text) | `password=...`, `secret: ...`, `api_key=...`, `access_token=...` assignments and `Authorization: Bearer ...` |
| Binary / unknown content types | Not stored at all |

Replaced values become `[REDACTED]` (`redact_replacement`). Matching is
deliberately broad: a field called `tokenizer` is redacted too. A fail-closed
false positive costs a little test fidelity; a miss costs a leak.

## Final check before anything is written

After capture, the finished snapshot is checked once more with the same rules:
sensitive header names, query parameters, body fields (at any depth) and secret
patterns in every text value. If anything still looks unredacted, the
snapshot is **rejected**: nothing is written, the outcome is counted as
`privacy_rejected` and logged. The message names the location (for example
`request.body.value.user.password`), never the value. Free-text values are also
redacted for secret patterns before this check, so a note such as
`password=abc` is stored as `password=[REDACTED]`.

## Tracebacks

Tracebacks hold frames only: no source lines (which may contain literals), no
absolute paths, and the exception message is redacted like any other text.
The message is still free text, so keep secrets out of exception messages.

## What is not redacted

Redaction works on **names and known patterns**. It cannot know that a
free-form `notes` field holds a home address, that an `id` is a national ID, or
that a URL path contains an email. Such values are stored as sent. Also not
covered: credentials in a URL's `user:password@host` part inside free text, and
secrets in custom header names that do not contain a credential word. Add
those names to `replay.toml`:

```toml
[privacy]
redact_headers = ["authorization", "cookie", "x-session-blob"]
redact_body_fields = ["password", "token", "date_of_birth", "address"]
```

Setting a list **replaces** the default list, so repeat the defaults you want
to keep.

## Generated tests

Authentication and cookie headers are never copied into generated tests.
Redacted values appear as the placeholder, and the candidate says so in its
assumptions. Captured values are written into tests only as validated Python
literals, never as code.

## Your responsibilities

- Keep `.replay/` out of git, CI artifacts and backups.
- Review each candidate before approving: an approved test is committed code.
- Lower `retention_days` and run `replay clean --delete` on a schedule if
  snapshots should not linger.
- Test redaction against *your* payloads (capture a failure with fake secrets
  and `grep` the snapshot) before enabling capture in production.
