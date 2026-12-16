# OpenTool Browser Use

[English](README.md) | [简体中文](README-zh_CN.md)

This service exposes browser-use sessions as the OpenTool named `browser`. It requires Python 3.11 or newer and a local Chrome or Chromium installation.

```sh
python3 -m venv .venv
source .venv/bin/activate
pip install -e .
browser-use install
opentool-server-browser-use
```

The server listens on `127.0.0.1:17001` by default. The SDK CLI accepts
`--opentoolServerHost`, `--opentoolServerPort` and `--opentoolServerApiKeys`.
Use API keys when allowing remote callers, since the service can navigate and
execute JavaScript in a browser running on the host.

Discover functions at `GET /opentool/load`. The client can present these as
`browser.start`, `browser.getState`, and so on. Send only the function name as
the JSON-RPC method:

```sh
curl -s http://127.0.0.1:17001/opentool/call \
  -H 'Content-Type: application/json' \
  -d '{"jsonrpc":"2.0","id":"1","method":"navigate","params":{"url":"http://localhost:8000/index.html"}}'
```

`navigate` automatically creates a headless browser when the session does not
exist. No `start` call is needed. Omit `sessionId` on all calls to use the
shared `default` session, or pass a stable custom name such as `agentos2` to
create and reuse an isolated session. Navigation returns `sessionId` alongside
the page state. After stop, idle expiry, or a server restart, navigating with
the same name creates a fresh browser; previous page state is not restored.

The service has no caller identity, so callers omitting `sessionId` share the
same browser. Concurrent agents should use distinct session names. Reusing a
name intentionally shares a browser and serializes operations on it.

`start` remains available for explicit creation with `headless` or `profile`
settings. It returns a generated ID and does not change the default session.
Use that returned `sessionId` for `navigate`, `getState`, `click`, `type`,
`scroll`, `screenshot`, `evaluate`, and `stop`. Page state contains the DOM
text and interactive elements. Match a DOM index to the corresponding
element's `index` field and pass its `elementId` to `click` or `type`.
Read a new snapshot after actions that can change the page.

Sessions default to headless mode and a temporary browser profile. To use
named profiles, set `BROWSER_PROFILE_ROOT` to a directory containing one
browser user data directory per profile name. A named profile can have one
active session at a time. Sessions are kept in process memory and expire
after 15 minutes of inactivity. Repeat calls to stop a closed session are
accepted for up to 15 minutes.

Expected errors are returned as structured tool results, rather than SDK 500
errors. Check for `error` before reading success fields:

```json
{
  "error": {
    "code": "SESSION_NOT_FOUND",
    "message": "SESSION_NOT_FOUND",
    "retryable": false,
    "recovery": "Call navigate with the same sessionId to create a session, or call start and use its returned sessionId."
  }
}
```

Only `navigate` creates missing sessions. Other operations return
`SESSION_NOT_FOUND` when no session exists. For `STALE_ELEMENT`, call `getState`
and use a fresh element ID. After `TIMEOUT`, stop the session and navigate again,
or use a new session name. Unexpected browser failures still use SDK errors.
Screenshots return a Base64 PNG and JavaScript results return JSON text in
`valueJson`.

Run regression tests with `python -m unittest discover -s tests -v` after
installing the project dependencies.

To build a macOS arm64 installation package, install `pyinstaller` in the same
environment, then run `python scripts/build_macos.py`. Import the resulting
`local-opentool-server-browser-use-0.1.2-macos-arm64.ots` into OpenTool and use
the new tool instance in your client. An already running 0.1.0 instance will
continue using the old behavior until it is replaced.
