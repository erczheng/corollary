# Durable, redacted application logging for the app process

Status: approved by the owner 2026-12-08 (design below is the owner's
proposal; deviations are recorded with a reason). **Done 2026-12-08**
*(marked 2026-12-23)*: both steps of *Order of work* merged in PR #44
(`72b1817`).

## Problem

- Nothing under `corollary/` configures logging. The root logger has no
  handler, so Python's last-resort handler prints WARNING+ to stderr and
  every `.info(` record (~87 call sites, including U4's not-yet-due FRED
  records and U5's ineligible-name count) is dropped.
- The unattended launchers, `scripts/weekday_session.py` and
  `scripts/weekly_audit.py`, start `uvicorn corollary.api:headless_app` with
  stdout and stderr on `DEVNULL`, on purpose (rule 6: tracebacks render
  unscrubbed, and an httpx transport error can name a URL with a key in its
  query string). So in unattended runs **every** app record is discarded.
- Rule 8 ("the rule, the inputs, the timestamp") and post-mortems of a failed
  context job (U4's 11:15 `fred_macro`, U5's after-close `composite_prices`)
  therefore have no record outside DB rows and Discord.

## Decisions

### D1. Opt-in is uvicorn's `--log-config`, not a lifespan env var

The configuration is a dictConfig JSON file, `corollary/logconfig.json`,
passed as `--log-config corollary/logconfig.json`. It references the
formatter and handler in `corollary/logsetup.py` by dotted path.

Why this over "the lifespan configures logging when `COROLLARY_LOG_FILE` is
set":
- It is applied at the launcher, before the app is imported, exactly as
  `.env` loading is kept at the launcher. Nothing in `create_app()`'s import
  path or lifespan touches logging, so tests and `caplog` are unaffected by
  construction rather than by an env var happening to be unset.
- One flag, identical in PowerShell and bash. An env-var opt-in needs shell
  specific syntax on an interactive command line, and putting it in `.env`
  would turn it on silently for every run.
- It also covers records emitted before the lifespan starts (app import,
  uvicorn's own startup), which a lifespan hook would miss.

Interactive opt-in: append `--log-config corollary/logconfig.json` to either
`uvicorn` command in CLAUDE.md.

### D2. Destination, format, rotation

- `logs/app.log` (`logs/` is gitignored, verified), resolved **relative to
  the repo root**, not the process cwd, and the directory is created if
  missing.
- **A bad destination never stops the server starting.** `dictConfig`
  turns a handler constructor that raises into a `ValueError`, and uvicorn
  then exits, which under the unattended launchers means no session. So the
  directory is created best-effort (an `OSError` from `mkdir` is swallowed)
  and the file is opened lazily (`delay=True`). A `logs` that is a regular
  file, a read-only `app.log`, or one another process holds exclusively
  fails inside `emit`, and the record is **held, not lost** (D5); the stderr
  handler keeps working beside it.
- One JSON object per line, INFO and above, on the root logger and
  `uvicorn.error`. `httpx` and `httpcore` are pinned at WARNING: httpx logs
  every request URL at INFO, query string included, which is both a rule 6
  vector and noise. `watchfiles` is pinned at WARNING too: under `--reload`
  it logs every detected change at INFO, one line per save. `uvicorn.access` is pinned at WARNING with
  `propagate: false` (and the same two handlers, so a warning on it is
  redacted rather than reaching Python's last-resort handler raw) for the
  same reason: an access line names the request URL, and an interactive
  run without `--no-access-log` would otherwise write one per request.
  uvicorn's `color_message` record attribute, an ANSI copy of the message,
  is not an extra and is not written. `disable_existing_loggers: false`.
- Each line: `ts` (UTC ISO-8601, `Z`), `level`, `logger`, `message`, and
  every non-standard `LogRecord` attribute the call site passed via `extra`
  (`event`, `rule`, `inputs`, `correlation_id`, ...). Values that are not
  JSON-native fall back to `str` (Decimal, datetime -> isoformat, anything
  else -> `str`), recursively for dicts/lists/tuples, with a depth bound.
- Size rotation: 10 MB per file, 5 backups (`app.log.1` .. `app.log.5`),
  so the total is bounded at ~60 MB **for a single-process run**, which is
  what both launchers are. Size, not daily, because a runaway loop can fill
  a disk within a day and a daily rotation bounds only the file count.
  Every line carries a UTC timestamp, so "today" is a filter.
- A failed rollover (on Windows, another process holding the file, e.g. the
  `--reload` parent) must not drop records: the handler keeps appending to
  the current file and retries rollover later -- **once the file has grown
  by 1 MB more** (`ROLLOVER_RETRY_BYTES`) past where it stood at the
  failure, not on every record. Growth rather than 60 s because the size is
  already read per record and a test drives it without a clock.
- **A reader holding `app.log` without share-delete defers rotation.**
  Python's own `open()`, most editors and a script tailing the file all hold
  it without `FILE_SHARE_DELETE`, so the rename fails exactly as under
  `--reload`, for as long as the reader holds it.
- **Known limit: `--reload` disables rotation.** The reloader parent emits
  records of its own, so it opens `app.log` and holds it all session;
  every rollover in the child then fails, and the live file grows past
  10 MB until the server is restarted. Nothing is lost, but the ~60 MB
  bound does not hold. Accepted: `--reload` is the interactive editing
  entry point (`dev_app`), never a launcher's.
- A stderr handler at WARNING with the same redacting formatter, so an
  interactive run still shows warnings on its console, now scrubbed. Under
  the launchers that stream is `DEVNULL` and goes nowhere.

### D3. Redaction (rule 6) -- one redactor, the one in `corollary/wire.py`

- The rendered message, every string anywhere in the extras (keys and
  values), and all exception and stack text go through the existing wire
  scrubber: `CREDENTIAL_SHAPES`, the paper account-number shape, and literal
  substitution of secrets (with `url_secrets` expansion for URL-valued ones,
  as `operator_text` does). No second redactor.
- Literal secrets are the **current** values of the credential env vars,
  read at format time (uvicorn configures logging *before* it loads
  `--env-file`, so values captured at construction would be empty). The
  names are the one existing list, `SECRET_ENV_VARS` (today in
  `corollary/api/app.py`); it moves to a module `logsetup` can import
  without importing `corollary.api`, and `app.py` keeps re-exporting it. A
  test pins that every credential-named key in `.env.example` is in it.
- Additionally, the values of credential-ish names (`api_key`, `apikey`,
  `token`, `key`, `secret`, `access_token`, ..., case-insensitive) are
  redacted, passed to the wire redactor as extra patterns. Reason: a
  Finnhub/FRED-style key is ~20-32 lowercase characters, which
  `CREDENTIAL_SHAPES` does not catch below 32, and a key that is not this
  process's current value (rotated, another machine) has no literal to
  match. Five patterns, one per form, case-insensitive:
  - a query parameter after `?`, `&` or `;` (`;` also covers an HTML-escaped
    `&amp;api_key=`), the name optionally with its `_`/`-` percent-encoded
    (`api%5Fkey=`);
  - the same URL-encoded inside another URL's query, after `%3F` or `%26`
    and before `%3D`;
  - a quoted key in a JSON body or a Python repr, `"api_key": "..."` or
    `'X-Finnhub-Token':'...'`, for those names and the credential header
    names (`APCA-API-KEY-ID`, `APCA-API-SECRET-KEY`, `X-Finnhub-Token`,
    `X-OPENFIGI-APIKEY`, `x-api-key`);
  - a header line, `X-Finnhub-Token: ...`, header names only;
  - a `Bearer` token of 8+ characters (Massive's `Authorization`), the
    length so that "the bearer of bad news" is prose.

  Never after a space or at the start of text, so `cache key=AAPL` and
  `key: AAPL` are prose. Over-redaction is the accepted cost: `"key":
  "AAPL"` in a logged body reads `<redacted>`. Each pattern tests one
  character before its lookbehinds, so the five together cost less than
  the sixteen single-name patterns they replaced (1 MB: ~0.3 s, was ~0.56 s).
  **Not caught, accepted** (each needs a rotated or foreign key *and* a
  producer that writes it this way, and none does): a form body or bare
  string that starts with `api_key=` (no separator before it), double
  encoding (`api_key%253D`), an unquoted `api_key: value` outside a header
  line, and a credential header not in the list.
- **Exceptions: type name plus a scrubbed traceback**, scrubbed line by line
  so it stays readable (`exc_type`, `exc_traceback` as a list of lines).
  Chosen over type-only because the job post-mortems this unit exists for
  need the failing frame; standard tracebacks carry source lines and the
  exception message but no locals, and the message is the part scrubbed.
- A record that fails to format (bad `%` args, an extra whose `__str__`
  raises, anything) must not crash the app or leak raw text: it is replaced
  by a minimal line (`ts`, `level`, `logger`, `event: "log_format_failed"`,
  the failure's type name) and nothing from the record's message or args.
  So that the broken line still says which decision it belonged to (rule
  8), it also carries the call site's `event` (as `original_event`), `rule`
  and `correlation_id` when each is a string, through the same exempt scrub
  as a normal line, each in its own `try` and left out if it fails. Never
  `inputs` or any other extra.
- The handler's `handleError` is overridden: the stdlib default prints the
  raw record's message and args to stderr.
- **Whitespace in secret values.** The wire scrubber collapses the text's
  whitespace before substituting, so a secret holding a run of it (a
  double-spaced `SEC_USER_AGENT`) could never match. `vendor_detail`
  normalises each secret the same way, `" ".join(value.split())`, before
  substitution, so every caller gets it; a secret that is only whitespace is
  skipped as an empty one is. Normal secrets are unaffected.
- **Field-scoped exemptions from the shapes, never from the literal pass.**
  `CREDENTIAL_SHAPES`' 32+ run takes every canonical UUID, every sha256
  digest and every long snake_case name, which made every correlation id
  and every long `event` read `<redacted>`. Each pattern is matched against
  the **whole** value (`fullmatch`), and chosen by the **name** of the field
  the value sits under:
  - the id fields that carry a UUID this codebase mints or Alpaca issues,
    at any depth, list and tuple elements included (a set's take none):
    every key ending `correlation_id` or `correlation_ids`, and exactly
    `order_id`, `client_order_id`, `activity_id`, `position_id`, `group_id`
    (both an mleg order id) and `notification_id`, each also plural
    (`UUID_ID_FIELDS`). **Not any `*_id`**: some vendors issue API keys as
    UUIDs, so a rotated one logged as `vendor_id` would have been written
    verbatim, a residual beside the one D3 already closed. `vendor_id`,
    `article_id`, `series_id`, `audit_run_id` and the rest carry ints or
    short strings, which no shape touches anyway. A new producer that logs a
    UUID under a new name adds it here, and only then. The shape: a canonical UUID,
    `[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}`
    (lowercase, as `str(uuid4())` and Alpaca write it), or Alpaca's
    activity form `[0-9]{17}::<that UUID>`, either with an optional
    `#replan-[0-9]{1,9}` suffix (`AlpacaProvider` mints `<uuid>#replan-N`;
    the counter bound is a tightening, it counts re-plans). This covers
    `previous_correlation_id`, `activity_ids` lists and `activity_id` /
    `order_id` nested in `inputs`;
  - `fingerprint`, exactly that key: 64 lowercase hex, a sha256 digest
    (`ingest._fingerprint`);
  - the top-level `event` and `rule` values, and every extra name and
    mapping key at any depth: lowercase snake_case, at least one underscore,
    **every segment 1-19 characters**,
    `[a-z][a-z0-9]{0,18}(?:_[a-z0-9]{1,19})+`. The underscore because a
    FRED key is 32 lowercase hex and has none; the segment bound because 20
    characters is the shortest key shape in play, so a key glued to a word
    (`key_<32 hex>`) is not a name. Every `VoidRule`, `IngestRule` and
    `RejectionRule` value passes; `not_latest_non_voided_terminal_run` (34)
    was the one redacted before;
  - free text -- the message and each traceback or stack line: the literal
    pass runs over the whole text first, then a maximal 32+ run that is
    wholly that snake_case rule and that **no other shape touches** (a
    credential-named query value, a webhook URL's tail) is held out of the
    full scrub and put back, so a constraint name survives beside a key
    that does not. Text already holding the placeholder, or past
    `FIELD_MAX` once restored, gets the plain full scrub.

  There is no general "looks like an identifier" exemption. A value of an
  exempt shape is written whole only if the literal pass (`vendor_detail`
  over `wire.secret_literals`, the same expansion `operator_text` uses)
  leaves it unchanged. If it holds a current secret, it gets the full scrub.
  Anything else in those fields gets the full scrub too: unhyphenated hex,
  an uppercase UUID, a key. So does every other
  field, e.g. a UUID under `detail`, `id` or `symbol`. Correlation-id
  producers were moved from `uuid4().hex` to `str(uuid4())` so the general
  id rule never has to cover unhyphenated hex. `notification.id` stays
  `uuid4().hex`, because its column is `String(32)`, and its log lines write
  it through `runtime.notification_log_id`, hyphenated; `uuid.UUID(logged).hex`
  is the stored id.

  *Decided 2026-12-08 (owner: "whatever makes the most sense").* An earlier
  draft let exactly `notification_id` take `uuid4().hex` in uuid4's layout.
  A FRED key is 32 lowercase hex and one in 64 random ones fits that layout,
  so a rotated key logged there would have been written. Hyphenating at the
  call sites removes that residual, so no field takes unhyphenated hex.
- **Mapping keys that collide once scrubbed** (two secrets both reading
  `<redacted>`, or `7` beside `"7"`) keep every value: a later one is
  prefixed `extra_` until free, the top level's own mechanism.
- **`route` takes no exemption.** A test formats every path registered on
  `dev_app` as `route=` and requires each verbatim: the `{param}` braces
  break every run below 32.
- **Known limit, not addressed in this unit: excepthooks.** No
  `sys.excepthook` or `threading.excepthook` is installed. An uncaught
  exception in a non-asyncio thread, and anything `sys.excepthook` prints,
  go to raw stderr, which is `DEVNULL` under the launchers, so they are not
  captured anywhere. **Python warnings likewise**: nothing calls
  `logging.captureWarnings(True)` (it must be called from code, not from
  `dictConfig`, so it would be the launcher's), and uvicorn does not, so
  `warnings.warn` output -- `RuntimeWarning: coroutine ... was never
  awaited` among it -- goes to raw stderr too.

### D4. Launchers

Both scripts keep `DEVNULL` for raw stdout/stderr (uvicorn's non-logging
output stays discarded) and add `--log-config <repo>/corollary/logconfig.json`.
`--no-access-log` stays. Docstrings updated to say app records go to
`logs/app.log`, redacted. Their source-pinning tests are updated
deliberately.

### D5. An unwritable log heals itself; nobody is notified (owner, 2026-12-08)

PR #44's review asked how an unattended run would ever learn that
`logs/app.log` could not be written, or that the config did not load: both
were reported only on stderr, which the launchers send to `DEVNULL`. The
owner's answer: it must fix itself, with no notification.

- **Records are held, never dropped.** The first `OSError` writing the live
  file degrades `AppLogFileHandler`. Records go to a per-process fallback
  file under `%LOCALAPPDATA%\Corollary\log-fallback\<hash of the log's
  path>\` (outside the repository, so whatever broke `logs/` does not break
  it; keyed by path, so a worktree's or a test's records only merge back
  into their own log), headed by `app_log_unwritable`. If that fails too
  (a full disk), they wait in memory up to 16 MB, oldest dropped and
  counted past that. They are already formatted, so already redacted.
- **It retries by itself**, at most every 30 s, on the next record (no
  timer, no thread), recreating `logs/` if it went. On success it writes
  the fallback file and then the memory buffer into `app.log`, in order,
  then `app_log_recovered` (when, why, how many held, how many dropped),
  and deletes the fallback file.
- **A run that ends degraded is healed by the next one.** The first open of
  `app.log` merges any fallback file an ended process left, under
  `app_log_recovered_from_earlier_run`. A file a live process still holds
  is skipped (Windows refuses the rename) and merged by its owner.
- **A config that cannot load no longer costs the session.** Both
  launchers ask `corollary.logpreflight` first: `dictConfig` on the file in
  a child interpreter (never the launcher's own process, and the module
  imports only the stdlib, so a broken `logsetup` cannot crash the
  launcher). On a definite no they launch without `--log-config` -- the
  app's records are not captured that run, as before this unit -- and log
  `app_log_config_unloadable` in their own log. A check that cannot run or
  times out keeps the flag. The next launch checks again.
- *Accepted:* a failure part-way through copying held records back can
  duplicate lines (they are deleted only after a complete copy); it never
  loses them. The copy runs on the event loop, once per recovery, bounded
  by the 60 MB fallback cap. On POSIX a live process's fallback file can be
  claimed by another's merge; the app runs on Windows.

## What the rule 6 tests cover

- An httpx-style error whose URL carries a key-shaped query param
  (`...?series_id=X&api_key=<20 lowercase chars>`), raised and logged with
  `logger.exception`: the value appears nowhere in the written line.
- A 20-character lowercase value set as a credential env var (the
  FeedConfigError case U7 hit) and echoed in a message, an extra, a nested
  extra, and an exception message: redacted everywhere.
- Env values set **after** the formatter was constructed are redacted.
- A credential shape (`PK...`, `sk-ant-...`, a Discord webhook URL, a 32+
  run) in each field kind.
- A secret with a double space (`SEC_USER_AGENT`) is redacted through the
  formatter, and in a `wire.vendor_detail` unit test; a whitespace-only
  secret blanks nothing.
- The exemptions: a canonical UUID, the activity form and a `#replan-N`
  suffix, in every UUID id field (`previous_correlation_id`,
  `shutdown_correlation_id`, `position_id`, ...),
  nested in `inputs`, and in `*_ids` lists and tuples, are written
  verbatim; a set is not. A notification id logs hyphenated and reads back
  to the stored hex (64 freshly minted ones); its bare `uuid4().hex` is
  redacted under every key. A sha256 under `fingerprint` only. A long
  snake_case `event`, `rule`, extra name and nested key, and every refusal
  enum value as `rule`. Near misses get the full scrub (unhyphenated hex,
  uppercase, a suffix, a malformed or 10-digit re-plan counter, 16 or 18
  digits, a single `:`, no underscore), and so does a UUID under any other
  name.
- The snake_case segment bound at its edge: two 19-character segments are
  kept; a 20-character segment, `key_<32 hex>` and a 20-character key
  inside a name are redacted -- as `event`, `rule`, a top-level and a
  nested key name, and in free text.
- Every literal `"event": "..."` and `event="..."` under `corollary/` passes
  the snake_case rule (the scan must find at least 300).
- Free text: a long constraint name survives in the message and the
  traceback beside each of the four keys below, which do not. A snake_case
  run inside a credential-named query value or a webhook URL's tail is
  redacted with it; text holding the placeholder character gets the full
  scrub; text past `FIELD_MAX` is bounded and redacted. The spared shape is
  pinned to `wire.CREDENTIAL_SHAPES`' own 32+ run.
- In **every** exempt place (each id field, `fingerprint`, `event`, `rule`,
  the nested and list/tuple id positions, a top-level and a nested key
  name, the message, a traceback, a stack), a key-shaped value is still
  redacted: a 20-character lowercase key and a 20-character snake_case key,
  both set as credential env vars (literal pass), a 32-hex FRED-shaped key
  set nowhere (shape), an `sk-ant-` key and a `PK...` key id. An exempt
  shape that **is** a current credential -- a UUID in each id field, the
  activity and re-plan forms, a uuid4 hex, a sha256, a snake_case `event`,
  `rule` and free-text name -- is redacted.
- Mapping keys colliding after scrubbing keep both values.
- `color_message` is not written.
- Every route path on `dev_app`, as `route=`, renders verbatim.
- Format failure: bad `%` args and a raising `__str__` produce the fallback
  line, with neither the raw message nor the secret in it, and no exception
  escapes. It keeps `event` (as `original_event`), `rule` and
  `correlation_id`, scrubbed, and never `inputs`.
- A UUID under an id field that mints none (`vendor_id`, `other_id`,
  `api_key_id`, ...) is redacted, at the top level and nested.
- A rotated key short of every shape is redacted in each written form:
  `&amp;`, `;`, an encoded name, a URL encoded inside another, a JSON body
  (spaced and compact), a repr of headers, a header line, `Bearer`; prose
  naming `key`, `token` or `bearer` is left alone.
- `handleError` writes nothing containing the record.
- The file handler formats each record once, though the stdlib size test
  measures it first.
- Rotation and a failed rollover keep writing, without eating a backup;
  after a failure the next attempt waits until the file has grown by
  `retryBytes` more (never one attempt per record), and once released the
  next attempt rotates.
- Loading `corollary/logconfig.json` through `logging.config.dictConfig`
  wires the file handler, formatter, levels and the `httpx`, `httpcore`,
  `watchfiles` and `uvicorn.access` pins as specified.
- A bad destination (read-only `app.log`, `app.log` held with share mode 0
  by another handle on Windows, `logs` a regular file): `dictConfig`
  succeeds in a fresh interpreter, both records are held in the fallback
  file with nothing on stderr but the stderr handler's own line, and once
  the cause is fixed the next start writes them into `app.log`, in order,
  under `app_log_recovered_from_earlier_run`, and leaves nothing held (D5).
- `create_app()` import adds no handler to the root logger.

## Order of work

1. `corollary/logsetup.py`, `corollary/logconfig.json`, the
   `SECRET_ENV_VARS` move, tests.
2. The two launchers, their docstrings and pins; CLAUDE.md *Commands*.

Both steps go to one implementer dispatch; they are queued as two commits.
