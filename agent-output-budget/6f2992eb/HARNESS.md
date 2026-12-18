# Harness note for the captures under `6f2992eb`

These captures were taken on 2026-12-19 (UTC+8) on the checkout at commit
`6f2992eb3963914e3f17b33911ce7e8732a30e99`, with the tracked source tree of that commit unchanged
(`treeClean: true` in `environment.json`). The web application was served
from source with Vite on 127.0.0.1 and the isolated creation API of
`tests/browser/creation_server.py`, in Chromium, in `zh-CN` and in `en-US`.

## What was captured

- `connection-type/`: the connection type path through the settings form.
  A record saved as self-hosted by an earlier version (`connectionType:
  "self_hosted"`, no `selfHostedOptIn`) opens with the connection type shown
  as Provider API and the note of `models.service.connectionTypeUnchosen`;
  Self-hosted (vLLM / vLLM-Omni) is selected and saved; the reopened editor
  shows the self-hosted type with the general note; Provider API is selected
  and saved; the reopened editor shows Provider API again. The run then
  drives the model API: a PATCH that saves the choice, then a PATCH back to
  `api` without the field, leave no marker in the response, in the list and
  in the stored file.
- `connection-type-api/`: the switch back through the model API alone. The
  settings page is read three times: for the legacy record (`01`), after a
  PATCH that saves the choice (`02`), and after a PATCH back to `api` without
  the field (`03`); each read reloads the page, so the page shows what the
  API stored at that moment. After each of the two PATCH requests the stored
  record is read from the application's `models.json` and one request is sent
  through the checkout's `ModelGateway`, started on a loopback port in front
  of a local OpenAI-compatible double on the address of the stored record.
  `reverse-gateway-probe-<locale>-<state>.json` holds the stored row and the
  stored service entry of `models.json`, the connection type and the marker the
  application resolves from them, the `max_tokens` the double received, the
  gateway's wait and the gateway's trace events.

## What the receipts show

| Locale | State | Connection type the application resolves | Marker the application resolves | Marker in the stored file | `max_tokens` at the double | `max_tokens` in the gateway trace | Gateway wait | Trace events |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `zh-CN` | opt-in | `self_hosted` | true | True | 32768 | 32768 | 720.0 s | model.request, model.response, model.completed |
| `zh-CN` | api | `api` | absent | False | 8192 | 8192 | 180.0 s | model.request, model.response, model.completed |
| `en-US` | opt-in | `self_hosted` | true | True | 32768 | 32768 | 720.0 s | model.request, model.response, model.completed |
| `en-US` | api | `api` | absent | False | 8192 | 8192 | 180.0 s | model.request, model.response, model.completed |

A marker that is absent is reported as `selfHostedOptInPresent: false` with
`selfHostedOptIn: null`. The receipts carry the commit; `environment.json`
names the commit for the whole directory.

## What the captures do not show

- The model service address is a loopback URL. The form captures call no
  endpoint, and the gateway receipts call a local double that answers with a
  fixed reply. No real endpoint is involved.
- The driver scripts are not part of this branch; they are the working
  scripts of the session that took the captures and hold local paths.
- No assistant turn is sent, so the captures do not exercise the turn code
  of `native.py`. The page's skill catalog request was answered with HTTP 503
  6 time(s) in this run, the local behaviour of
  `opencode debug skill --pure` that the README of this branch describes; the
  settings page does not use that request.

## How the files were checked

- Every PNG holds only `IHDR`, `IDAT` and `IEND` chunks and no trailing bytes.
- The text files were searched for local paths, the host name, the user name
  and key-shaped strings: no match.
- Every PNG and WebM file passed the outbound media gate before it was added.
- `manifest.json` lists every file of this directory with its size and its
  SHA-256.
