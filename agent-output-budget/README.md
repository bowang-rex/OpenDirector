# Assistant output budget: captures on the base and the head commit

Screenshots and request logs for the change that gives the assistant's model
requests room for reasoning tokens and reports an exhausted budget. The change
consists of the 14 commits on top of the default branch commit `57774732`; the
head commit is `ca842943`. The base already contains the cancel-first turn
teardown from #904, so the Stop captures and the gateway probes below measure
that order on both the base and the head commit.
Each capture sends one message from the assistant panel of the web app and
keeps three views of the same turn: what the user saw, what the API stored for
the turn and what the model service received. A separate probe measures the
model gateway alone: the wait after "Stop", the read timeout and the total
wait.

## Layout

| Path | Content |
| --- | --- |
| `capture.sh` | Starts Vite, an isolated creation API and the model double, then runs one capture per mode and interface language. |
| `capture.mjs` | Drives the page for one capture and writes the screenshot and the JSON receipts. |
| `mock_model_server.py` | OpenAI-compatible `/v1/chat/completions` service with four modes. It logs the output budget of every request and the reason the answer ended with. |
| `gateway_probe.py` | Starts the checkout's model gateway in front of a second local double and measures one request in four situations. See "At the gateway" below. |
| `<label>/environment.json` | Commit, OpenCode version, Node version and platform of the captures under that label. It records no path, host name or user name. |
| `<label>/<mode>/assistant-<locale>.png` | Full page, 2880 x 1800. |
| `<label>/<mode>/assistant-panel-<locale>.png` | Assistant panel only, 904 x 1616. |
| `<label>/<mode>/reply-<locale>.json` | The stored assistant message: status, error code, error text, reply text and duration. Also the number of turn requests the capture needed and the browser version. For a capture with `--stop-after`, the timings of the click on Stop are in its `stop` object. |
| `<label>/<mode>/requests-<locale>.jsonl` | The model double's log, one line per request: `maxTokens`, HTTP status and `finishReason`. A request whose stream the client closed early has a second line with `event: "clientClosedDuringStream"`. |
| `<label>/<mode>/gateway-trace-<locale>.json` | Trace events of the app's model gateway for the run, without message content: `model.request` with the budget sent, `model.budget_retried`, `model.response`, `model.reasoning`, `model.completed`, `model.cancelled`, `model.error` and `turn.usage`. |
| `<label>/gateway-probe.json` | Results of the four probes of `gateway_probe.py`: what the client received, when the request ended and when the double saw its connection close. `gateway-probe-<probe>.trace.jsonl` holds the gateway's trace events of each probe. |
| `<label>/<mode>/console-<locale>.json` | Console errors of the page and the event types the OpenCode program printed for the turn. |

`<label>` is the short commit of the checkout the capture ran on, `<mode>` is
one of the four modes below and `<locale>` is `zh-CN` or `en-US`.

The stop request of these commits carries a `?conversationId=` query parameter
from #904. `capture.mjs` matches the stop URL with or without that query
parameter. `gateway_probe.py` repeats the teardown statement order of
`native.py` on these commits: set the gateway closed, close the listening
socket, cancel the running requests, wait for them to finish, wait for the
listening socket to close, then write the usage summary. It does not run the
turn code of `native.py`.

## The modes of the model double

The model double decides by the `max_tokens` of the request. Every answer
starts with a reasoning part. An answer with text ends with
`finish_reason: "stop"`, an answer with reasoning only ends with
`finish_reason: "length"`.

| Mode | `max_tokens` up to 8192 | `max_tokens` above 8192 |
| --- | --- | --- |
| `budget-sensitive` | reasoning only, ends with `length` | reasoning, then a text reply, ends with `stop` |
| `always-exhausts` | reasoning only, ends with `length` | reasoning only, ends with `length` |
| `refuses-larger-budget` | text reply, ends with `stop` | HTTP 400 |
| `slow-reasoning` | reasoning for 25 seconds, then a text reply, ends with `stop` | the same |

`budget-sensitive` stands for the behaviour of a self-hosted endpoint where a
budget of 8192 was spent on reasoning and a budget of 32768 was enough for a
reply. The other three modes are test conditions. None of them is a statement
about a real model service. `slow-reasoning` exists for the Stop captures
below; its answer does not depend on the budget.

## What a capture runs through

- **Page**: the web app of the checkout, served by Vite on 127.0.0.1 and
  proxied to the isolated API.
- **API**: `tests/browser/creation_server.py --empty-models` with its own
  HOME and XDG directories. `--assistant-fixture` is not passed;
  `capture.mjs` reads `/api/creation-test-health` at the start of every
  capture and stops unless `isolated` is true and `assistantFixture` is false.
- **Model configuration**: one agent model registered through the API as a
  self-hosted OpenAI-compatible service with the model id
  `output-budget-fixture`, pointing at the model double on 127.0.0.1. The key
  is a fixed dummy value that the double never reads. The automatic capability
  check is off.
- **Runtime**: the OpenCode program from `node_modules/opencode-ai` of the
  checkout, at the version `package.json` pins.
- **Gateway**: the app's loopback model gateway inside the API process. It
  relays the request to the model double and writes the trace events.
- **Model service**: `mock_model_server.py` on 127.0.0.1, started fresh for
  every capture, so each request log holds that capture alone.

The message typed is `为一个产品视频规划分镜` in `zh-CN` and `Plan a short
product video` in `en-US`.

## How to capture

Capture all three modes in both languages on the head commit, then the first
mode in both languages on a second checkout at the base commit:

```sh
./capture.sh --checkout /path/to/OpenDirector --out /path/to/captures
./capture.sh --checkout /path/to/OpenDirector-base --out /path/to/captures \
    --mode budget-sensitive
```

The label defaults to the short commit of the checkout. Pass `--label`,
`--mode`, `--locale` and `--video` to change what is captured;
`--help` lists the arguments. `capture.mjs` stops when the output directory
already holds the capture, so a new run needs a new `--out` or `--label`.

To capture "Stop" during a pending model request, on the head commit and then
on the base commit:

```sh
./capture.sh --checkout /path/to/OpenDirector --out /path/to/captures \
    --mode slow-reasoning --stop-after 3000
./capture.sh --checkout /path/to/OpenDirector-base --out /path/to/captures \
    --mode slow-reasoning --stop-after 3000
```

`--stop-after MS` clicks `停止回复` / `Stop reply` `MS` milliseconds after the
model double received the turn's request. `--reasoning-seconds N` sets how long
the double streams reasoning before the answer (default 25). With `API_CPU=N`
in the environment the API process runs on CPU N alone. All captures of this
run used `API_CPU=5` (see the section on the catalog command).

Requirements:

- A checkout at the commit to capture, with its npm dependencies installed.
  Vite and, by default, `playwright-core` are taken from the checkout's
  `node_modules`; another Playwright install can be passed with
  `--playwright-module`. Chromium comes from Playwright's default lookup or
  from `--chromium-path`.
- `node_modules/opencode-ai` at the version `package.json` pins. When it is
  missing, the script installs that version into its work directory and links
  it into the checkout's `node_modules`.
- Python 3 with the dependencies of the API, plus `git`, `curl` and Node.
- Ports 8049 (API), 5279 (Vite) and 12345 (model double) free on 127.0.0.1.

The committed captures ran with Node 22.24.0, Chromium 156.0.8078.4, OpenCode
1.19.5 and Python 3.12.3 on Linux arm64.

The script leaves its work directory
`${TMPDIR:-/tmp}/opendirector-budget-evidence.XXXXXX` on the machine. It holds
the process logs and the HOME and XDG directories of the API. It is not part of
the evidence: the OpenCode program writes the host name into files there, so it
must not be copied into this branch.

## Results of the committed run

The screenshots were taken on 2026-12-17 between 11:19 and 11:28 (UTC+8).
Every turn has one step and no tool call.

| Capture | Turn requests | Stored status | The panel shows | Requests at the model double |
| --- | --- | --- | --- | --- |
| `57774732` / `budget-sensitive` / `zh-CN` | 1 | `complete`, empty text | `已完成 · 13.3 s`, then `本次回复未生成内容。` | 8192, 200, `length` |
| `57774732` / `budget-sensitive` / `en-US` | 1 | `complete`, empty text | `Completed · 13.8 s`, then `This reply produced no content.` | 8192, 200, `length` |
| `ca842943` / `budget-sensitive` / `zh-CN` | 1 | `complete` | `已完成 · 13.7 s` and a reply of three steps | 32768, 200, `stop` |
| `ca842943` / `budget-sensitive` / `en-US` | 1 | `complete` | `Completed · 14.8 s` and a reply of three steps | 32768, 200, `stop` |
| `ca842943` / `always-exhausts` / `zh-CN` | 2 | `interrupted`, `agent_output_limit` | `13.7 s` and the error `模型输出达到最大长度上限，未能生成回复，请调低思考程度或更换模型后重试。` as a red line and as a toast | 32768, 200, `length` |
| `ca842943` / `always-exhausts` / `en-US` | 1 | `interrupted`, `agent_output_limit` | `14.3 s` and the error `The model reached its output length limit without generating a reply. Lower the thinking level or switch to another model, then retry.` as a red line and as a toast | 32768, 200, `length` |
| `ca842943` / `refuses-larger-budget` / `zh-CN` | 1 | `complete` | `已完成 · 14.6 s` and a reply of three steps | 32768, 400; then 8192, 200, `stop` |
| `ca842943` / `refuses-larger-budget` / `en-US` | 1 | `complete` | `Completed · 15.1 s` and a reply of three steps | 32768, 400; then 8192, 200, `stop` |

The gateway trace of the two `refuses-larger-budget` captures holds
`model.request` with `maxTokens: 32768`, then `model.budget_retried` with
`status: 400` and `budget: 8192`, then `model.response` with `status: 200`
under the same `requestId`.

"Turn requests" counts the POSTs to `/assistant/turns` that the capture
needed until one was accepted. Eleven of the twelve captures of this run
needed one turn request each. The capture `ca842943` / `always-exhausts` /
`zh-CN` needed two, because the API answered the first one with 503; the next
section explains why.

## A second defect that shows in local runs

The API reads the skill catalog with `opencode debug skill --pure`. With
OpenCode 1.19.5 on Linux, this command at times printed only the first 16384
bytes of its output and still exited with status 0 when its standard output
was a pipe. The API then answers 503 for `/assistant/skills` and rejects a
turn with 503 and the code `operation_rejected`. With a file as standard
output the output was complete in every run. The command shows the same
behaviour outside the app, and it did so on the base and on the head commit
alike, so it is not an effect of the change captured here. How often it
happens depends on how fast the reader drains the pipe, and that differed
between series on the capturing machine.

The 12 captures reported here ran with `API_CPU=5`. The binding is a
workaround for the capturing machine, not a fix. Local test runs of the new
head still met the 503 on both commits, for example in
`tests/python/agent/test_native_runtime.py`.

`capture.mjs` keeps this failure out of the result of a capture without
hiding it:

- The page's two requests that run the catalog command, the skill catalog
  request and the runtime status request, are sent one at a time, and none is
  sent while a turn request is pending.
- A turn that the API still rejects with this 503 is sent again, at most 40
  times. A rejected request leaves no message in the conversation. Any other
  answer ends the capture with an error.
- The number of turn requests is in `turnRequests` of
  `reply-<locale>.json`, and each 503 is a console error in
  `console-<locale>.json`. In this run the captures `ca842943` /
  `budget-sensitive` / `zh-CN` and `ca842943` / `always-exhausts` / `zh-CN`
  each hold one console error for a 503, and the second of them needed two
  turn requests. The other ten captures have `turnRequests: 1` and an empty
  `consoleErrors` list.

## Stop while the model is still answering

The change also touches the gateway wait and the turn teardown. This section
adds a page capture of "Stop", and a probe of the gateway for the read
timeout and the end of its total wait. They were measured on 2026-12-17
between 11:19 and 11:35 (UTC+8); the probes ran from 11:29 to 11:32 on the base
commit and from 11:32 to 11:35 on the head commit. The code of the two commits
was not changed for it.

### In the page: "Stop" during a pending model request

The message is sent as in the other captures. The model double streams
reasoning for 25 seconds, so the turn is still running when Stop is clicked
three seconds after the double received the request.

| Capture | Budget sent | Stop request answered | Turn ended | Gateway trace | Stored reply |
| --- | --- | --- | --- | --- | --- |
| `57774732` / `slow-reasoning` / `zh-CN` | 8192 | HTTP 200, 0.48 s after the click | 0.49 s after the click | `model.cancelled`, no `model.completed` | `stopped`, empty text, 14.5 s |
| `57774732` / `slow-reasoning` / `en-US` | 8192 | HTTP 200, 0.45 s after the click | 0.47 s after the click | `model.cancelled`, no `model.completed` | `stopped`, empty text, 15.1 s |
| `ca842943` / `slow-reasoning` / `zh-CN` | 32768 | HTTP 200, 0.44 s after the click | 0.45 s after the click | `model.cancelled`, no `model.completed` | `stopped`, empty text, 14.3 s |
| `ca842943` / `slow-reasoning` / `en-US` | 32768 | HTTP 200, 0.52 s after the click | 0.53 s after the click | `model.cancelled`, no `model.completed` | `stopped`, empty text, 14.8 s |

In all four captures Stop cut the model request: the request log of the double
holds the request line and then a `clientClosedDuringStream` line, and the
gateway trace holds `model.cancelled`. The stop request was answered, and the
turn ended, about half a second after the click. The panel then shows
`本次回复未生成内容。` and `已停止回复`, or `This reply produced no content.` and
`Reply stopped`. The base and the head commit behave the same, because the
base already contains the cancel-first turn teardown from #904 and the head
commit keeps it.

### At the gateway: four probes

`gateway_probe.py` starts the checkout's `ModelGateway` on 127.0.0.1, the way
the assistant starts it for one turn, in front of a second local double, and
sends one request through it per probe. The gateway sent `max_tokens` 8192 on
the base commit and 32768 on the head commit, as in the page captures.

| Probe | `57774732` | `ca842943` |
| --- | --- | --- |
| `teardown`: the double streams for 30 s; after 3 s the gateway is shut down in the order `native.py` of these two commits uses when a turn ends | `model.cancelled` after 3.0 s; the connection closed at once | the same: 3.0 s and at once |
| `cancel`: the same double; after 3 s the running request is cancelled first | `model.cancelled` after 3.0 s; the connection closed at once | the same: 3.0 s and at once |
| `silence`: the double sends its response headers and one chunk, then nothing | `model.error` with `ReadTimeout` after 120.3 s | `model.error` with `ReadTimeout` after 120.3 s |
| `wait`: the double streams reasoning for 200 s, then the answer | `model.error` with `TimeoutError` after 180.0 s, no reply | `model.completed` after 200.5 s with the reply |

### What the Stop and wait results mean

On these commits `native.py` cancels the running model requests before it
awaits the listening socket's `wait_closed()`, both on the base and on the
head commit. The `teardown` probe repeats that order and cancels the request
after 3.0 s; the `cancel` probe shows the cancellation alone. A pending
request therefore stops as soon as the turn ends, and "Stop" no longer waits
for the endpoint to finish or time out. The page captures confirm it in both
interface languages.

The gateway's total wait follows the output budget. The base commit has a
wait of 180 s; the head commit has a wait of 720 s for a budget of 32768. The
`wait` probe shows the base timing out after 180.0 s and the head completing
the 200 s reasoning stream after 200.5 s. The change does not introduce the
read timeout of 120 s and does not change the cancel-first teardown. The
desktop app was not run; its build installs Python 3.12 with uv
(`apps/desktop/scripts/prepare-runtime.mjs`). The Linux source web app, not
the desktop shell, was used for the captures.

## What these captures show and what they do not

- They show the behaviour of the web app built from the two commits, with the
  API, the OpenCode program and the gateway of the same checkout, in both
  interface languages.
- The model service is the local double, not a real endpoint and not the
  self-hosted endpoint of the bug report. The error in `always-exhausts` is
  the error of a double that spends every budget on reasoning. It is not a
  result measured on a real endpoint.
- Every captured turn has one step and no tool call. The turns of the bug
  report ran one to five steps with up to seven tool calls and ended with the
  same `length` finish and no visible output.
- The double of the eight non-Stop captures answers within seconds. The longer
  gateway wait of the head commit is covered only by the `wait` probe of
  `gateway_probe.py`, not by a page capture.
- The Stop captures were taken after the turn had ended. They do not show the
  page during the wait.
- The desktop app shell and Windows are not part of the captures. The desktop
  app loads the same web app.

## How the committed captures were checked

- All 24 PNG files were viewed in two contact sheets (12 full pages and 12
  assistant panels) and also checked with OCR: the 8 mode captures and the 4 Stop
  captures, each with a full page and a panel image.
  No image shows a host name, a user name, a local path or a key. The project
  is named `Output budget` with eight hexadecimal characters, and the model
  is shown as `output-budget-fixture`.
- The text files, including the probe outputs, were searched for local paths,
  user names, host names and keys: no match. Each PNG file holds only the
  `IHDR`, `IDAT` and `IEND` chunks and carries no metadata and no trailing
  bytes.

## The connection type path on `6f2992eb`

`6f2992eb/` holds the captures of the connection type path of a model service,
taken on 2026-12-19 (UTC+8) on the commit `6f2992eb3963914e3f17b33911ce7e8732a30e99`: `connection-type/` for
the path through the settings form and `connection-type-api/` for the switch
back through the model API with the receipts of the model gateway.
`6f2992eb/HARNESS.md` describes both sets.
