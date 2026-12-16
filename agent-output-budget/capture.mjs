/**
 * Capture the assistant's reply for one mock model mode in one interface language.
 *
 * The page, the HTTP API, the OpenCode program and the loopback model gateway
 * are the real ones from the checkout under test; only the model service is the
 * local double started by capture.sh. The isolated creation API must run
 * WITHOUT --assistant-fixture: that flag replaces the runtime stream with a
 * scripted reply and would skip the path this evidence is about.
 *
 * Environment:
 *   CREATION_WEB_URL   Vite entry, proxying /api to the isolated API
 *   CREATION_API_URL   the isolated creation API
 *   OUT_DIR            directory for the screenshot and the JSON receipts
 *   LOCALE             zh-CN | en-US
 *   MOCK_MODEL_URL     base URL of the mock model service, ending in /v1
 *   MODEL_ID           model id registered for the agent
 *   PROMPT             text typed into the composer
 *   VIDEO              1 to record the page (webm) next to the screenshot
 *   STOP_AFTER_MS      choose "Stop" this long after the model double received
 *                      the turn's first request, and time how long the turn
 *                      takes to end from that click
 *   PLAYWRIGHT_MODULE  importable playwright-core module (path or package name)
 *   CHROMIUM_PATH      optional existing Chromium executable
 */
import assert from "node:assert/strict";
import { copyFileSync, existsSync, mkdirSync, readdirSync, readFileSync, writeFileSync } from "node:fs";
import path from "node:path";

const base = process.env.CREATION_WEB_URL ?? "http://127.0.0.1:5179";
const api = process.env.CREATION_API_URL ?? "http://127.0.0.1:8019";
const outDir = process.env.OUT_DIR;
const locale = process.env.LOCALE ?? "en-US";
const modelUrl = process.env.MOCK_MODEL_URL;
const modelId = process.env.MODEL_ID;
const prompt = process.env.PROMPT;
const video = process.env.VIDEO === "1";
const stopAfterMs = process.env.STOP_AFTER_MS ? Number(process.env.STOP_AFTER_MS) : null;
const zh = locale === "zh-CN";
assert.ok(outDir && modelUrl && modelId && prompt, "OUT_DIR, MOCK_MODEL_URL, MODEL_ID and PROMPT are required");
mkdirSync(outDir, { recursive: true });
assert.equal(existsSync(path.join(outDir, `assistant-${locale}.png`)), false, "OUT_DIR already holds this capture");
if (video) mkdirSync(path.join(outDir, "video-raw"), { recursive: true });

const headers = {
  "X-OpenDirector-Request": "1",
  "X-OpenDirector-Session": crypto.randomUUID(),
  "Content-Type": "application/json",
};
async function call(urlpath, value) {
  const response = await fetch(api + urlpath, {
    headers,
    ...(value ? { method: "POST", body: JSON.stringify(value) } : {}),
  });
  const text = await response.text();
  if (!response.ok) throw new Error(`${urlpath}: HTTP ${response.status} ${text}`);
  return text ? JSON.parse(text) : null;
}
async function until(read, matches, label, timeout = 30000) {
  const deadline = Date.now() + timeout;
  for (;;) {
    const value = await read();
    if (matches(value)) return value;
    if (Date.now() > deadline) throw new Error(`${label}: ${JSON.stringify(value).slice(0, 600)}`);
    await new Promise((resolve) => setTimeout(resolve, 200));
  }
}

const health = await call("/api/creation-test-health");
assert.equal(health.isolated, true, "Requires the isolated creation API");
assert.equal(health.assistantFixture, false, "Run creation_server.py without --assistant-fixture so the turn reaches the real runtime");
assert.equal(health.httpGenerationFixture, false);
const fixtureRoot = health.root;

// One agent model, pointing at the local double. The key is never checked there.
const config = await call("/api/model-configs", {
  kind: "agent",
  url: modelUrl,
  modelId,
  apiKey: "dummy-key",
  connectionType: "self_hosted",
  protocol: "openai",
  authMode: "bearer",
  capabilityAutoCheck: false,
});

const projectId = crypto.randomUUID();
const projectPath = `/api/creation/projects/${projectId}`;
await call(`${projectPath}/commands`, {
  projectId,
  commandId: crypto.randomUUID(),
  type: "project.create",
  payload: { name: `Output budget ${projectId.slice(0, 8)}` },
});
const runtimes = await call(`${projectPath}/assistant/runtimes?probe=false`);
const defaultRuntime = runtimes.find((item) => item.id === "default");
assert.ok(defaultRuntime, "The default runtime must be listed");
const engineStatus = await until(
  () => call(`${projectPath}/assistant/runtimes/default/status`),
  (value) => value.status === "ready",
  "The default runtime (OpenCode) must be ready",
);
assert.equal(engineStatus.available, true);

const { launchBrowser } = await import(process.env.LAUNCH_MODULE);
const browser = await launchBrowser();
const consoleErrors = [];
try {
  const context = await browser.newContext({
    locale,
    viewport: { width: 1440, height: 900 },
    deviceScaleFactor: 2,
    ...(video ? { recordVideo: { dir: path.join(outDir, "video-raw"), size: { width: 1440, height: 900 } } } : {}),
  });
  const page = await context.newPage();
  page.on("pageerror", (error) => consoleErrors.push(error.message.slice(0, 300)));
  page.on("console", (message) => {
    if (message.type() === "error") consoleErrors.push(message.text().slice(0, 300));
  });
  const debug = async (stage) => {
    if (!process.env.DEBUG_DIR) return;
    mkdirSync(process.env.DEBUG_DIR, { recursive: true });
    await page.screenshot({ path: path.join(process.env.DEBUG_DIR, `${locale}-${stage}.png`) });
    writeFileSync(path.join(process.env.DEBUG_DIR, `${locale}-${stage}.txt`), (await page.locator("body").innerText()).slice(0, 20000));
  };
  // Two requests from the page run the OpenCode CLI: the skill picker loads its
  // catalog when the panel opens, and the panel probes the default runtime's
  // status. The turn submission runs the same catalog command on the server.
  // With OpenCode 1.19.5 on Linux the catalog command now and then prints only
  // the first 16 KiB of its output and still exits 0 when stdout is a pipe; the
  // API then answers 503 for the catalog and rejects the turn. Overlapping CLI
  // processes made this more likely in trial runs, so the page's two probes are
  // sent one at a time and none is sent while the turn request is pending. A
  // turn that is still rejected is sent again (see below); the rejected request
  // adds no message to the conversation.
  const waiters = [];
  const notify = () => { while (waiters.length) waiters.shift()(); };
  const idle = () => new Promise((resolve) => waiters.push(resolve));
  let probes = 0;
  let turnPending = false;
  await page.route(/\/assistant\/(skills|runtimes\/[^/]+\/status)$/, async (route) => {
    while (probes || turnPending) await idle();
    probes += 1;
    try {
      const answered = page
        .waitForResponse((response) => response.request() === route.request(), { timeout: 60000 })
        .catch(() => null);
      await route.continue();
      await answered;
    } catch {
      // The page dropped the request; nothing is left to wait for.
    } finally {
      probes -= 1;
      notify();
    }
  });
  const skillsLoaded = page
    .waitForResponse((response) => /\/assistant\/skills$/.test(response.url()) && response.request().method() === "GET", { timeout: 60000 })
    .catch(() => null);
  // A user who finished the first-run setup earlier and keeps the chosen language.
  await page.addInitScript(
    ({ locale, projectId }) => {
      localStorage.setItem("opendirector.locale.v1", locale);
      localStorage.setItem("opendirector.modelSetup.v1", "dismissed");
      localStorage.setItem("opendirector.lastUnifiedFilesystemProject", projectId);
      localStorage.removeItem("opendirector.workspaceMode.v1");
    },
    { locale, projectId },
  );
  page.setDefaultTimeout(30000);
  await page.goto(base);
  const panel = page.getByRole("complementary", { name: zh ? "AI 对话" : "AI chat", exact: true });
  const editor = panel.getByRole("textbox", { name: zh ? "消息内容" : "Message content", exact: true });
  try {
    // The docked assistant opens from the canvas toolbar when it is collapsed.
    for (let attempt = 0; attempt < 3 && !(await editor.isVisible()); attempt += 1) {
      const open = page.getByRole("button", { name: zh ? "与 AI 对话" : "Chat with AI", exact: true });
      if (await open.count()) await open.first().click();
      await editor.waitFor({ timeout: 15000 }).catch(() => {});
    }
    await editor.waitFor({ timeout: 60000 });
    await skillsLoaded;
    while (probes) await idle();
  } catch (error) {
    await debug("no-editor");
    throw error;
  }
  // The saved selection points at the registered model before a turn can start.
  const assistant = await until(
    () => call(`${projectPath}/assistant`),
    (value) => value.modelSelections?.agent === config.id,
    "The agent model must be selected",
  );
  const send = panel.getByRole("button", { name: zh ? "发送消息" : "Send message", exact: true });
  let attempts = 0;
  let acceptedAt = 0;
  for (;;) {
    if ((await editor.innerText()).trim() !== prompt) await editor.fill(prompt);
    await until(() => send.isEnabled(), (value) => value, "Send must be enabled");
    await page.waitForTimeout(800);
    turnPending = true;
    const turnRequest = page.waitForRequest(
      (request) => /\/assistant\/turns$/.test(request.url()) && request.method() === "POST",
    );
    await send.click();
    const turnResponse = await (await turnRequest).response();
    turnPending = false;
    notify();
    attempts += 1;
    const turnStatus = turnResponse?.status() ?? 0;
    if (turnStatus === 200) {
      acceptedAt = Date.now();
      break;
    }
    const detail = turnResponse ? (await turnResponse.text()).slice(0, 300) : "";
    // Only the catalog failure described above is retried; any other answer is final.
    if (turnStatus !== 503 || !detail.includes("operation_rejected") || attempts >= 40) {
      throw new Error(`the turn was rejected: HTTP ${turnStatus} ${detail}`);
    }
    await send.waitFor();
    await page.waitForTimeout(1500);
  }
  // Optional: choose "Stop" while the model is still answering, and time how long the
  // turn takes to end from that click. The stop request itself waits for the turn's end.
  let stop = null;
  let clickedAt = 0;
  if (stopAfterMs !== null) {
    const requestLog = path.join(outDir, `requests-${locale}.jsonl`);
    await until(
      () => (existsSync(requestLog) ? readFileSync(requestLog, "utf8") : ""),
      (text) => text.includes("\n"),
      "The model double must receive the turn's request",
      90000,
    );
    const modelRequestAfterTurnAcceptedMs = Date.now() - acceptedAt;
    await page.waitForTimeout(stopAfterMs);
    const stopButton = panel.getByRole("button", { name: zh ? "停止回复" : "Stop reply", exact: true });
    await stopButton.waitFor();
    const stopRequest = page.waitForRequest(
      (request) => /\/assistant\/turns\/[^/]+\/stop(?:\?|$)/.test(request.url()) && request.method() === "POST",
    );
    clickedAt = Date.now();
    await stopButton.click();
    const response = await (await stopRequest).response().catch(() => null);
    stop = {
      modelRequestAfterTurnAcceptedMs,
      clickedAfterModelRequestMs: stopAfterMs,
      stopHttpStatus: response?.status() ?? null,
      stopRequestMs: response ? Date.now() - clickedAt : null,
    };
  }
  const settled = () =>
    call(`${projectPath}/assistant`).then((value) => {
      const last = value.messages?.at(-1);
      return last && last.role === "assistant" && ["complete", "interrupted", "failed", "stopped"].includes(last.status)
        ? value
        : null;
    });
  const final = await until(settled, (value) => value !== null, "The assistant turn must finish", 180000);
  if (stop) stop.turnSettledMsAfterClick = Date.now() - clickedAt;
  // The reply's final status and the end of the active turn are separate facts.
  await panel.getByRole("button", { name: zh ? "发送消息" : "Send message", exact: true }).waitFor();
  await page.waitForTimeout(1500);
  await page.screenshot({ path: path.join(outDir, `assistant-${locale}.png`) });
  await panel.screenshot({ path: path.join(outDir, `assistant-panel-${locale}.png`) });

  const last = final.messages.at(-1);
  const receipt = {
    locale,
    capturedAt: new Date().toISOString(),
    browser: `Chromium ${browser.version()}`,
    projectId,
    model: { id: config.id, modelId: config.modelId, connectionType: config.connectionType, protocol: config.protocol },
    engine: { id: "default", status: engineStatus.status, version: engineStatus.version ?? null },
    conversationId: final.conversationId,
    turnRequests: attempts,
    ...(stop ? { stop } : {}),
    reply: {
      role: last.role,
      status: last.status,
      errorCode: last.errorCode ?? null,
      error: last.error ?? null,
      text: last.text ?? null,
      runtime: last.runtime ?? null,
      durationMs: last.durationMs ?? null,
      turnId: last.turnId ?? last.id ?? null,
    },
    messageCount: final.messages.length,
  };
  writeFileSync(path.join(outDir, `reply-${locale}.json`), JSON.stringify(receipt, null, 2) + "\n");

  // Gateway trace: budgets asked for, answers received and any retry, without message content.
  const trace = [];
  const projectsDir = path.join(fixtureRoot, "projects");
  const walk = (directory) => {
    for (const entry of readdirSync(directory, { withFileTypes: true })) {
      const full = path.join(directory, entry.name);
      if (entry.isDirectory()) walk(full);
      else if (entry.name.endsWith(".model.jsonl")) {
        for (const line of readFileSync(full, "utf8").split("\n")) {
          if (!line.trim()) continue;
          const event = JSON.parse(line);
          const item = { event: event.type ?? event.event, requestId: event.requestId ?? event.request_id ?? null };
          if (event.payload) {
            item.maxTokens = event.payload.max_tokens ?? event.payload.max_completion_tokens ?? null;
            item.model = event.payload.model ?? null;
            item.messageCount = Array.isArray(event.payload.messages) ? event.payload.messages.length : null;
            item.toolCount = Array.isArray(event.payload.tools) ? event.payload.tools.length : null;
            item.stream = event.payload.stream ?? null;
          }
          for (const key of ["status", "elapsedMs", "budget", "finishReason", "reason"]) if (key in event) item[key] = event[key];
          trace.push(item);
        }
      }
    }
  };
  walk(projectsDir);
  writeFileSync(path.join(outDir, `gateway-trace-${locale}.json`), JSON.stringify(trace, null, 2) + "\n");

  // Events the OpenCode program printed for the turn, kept as type and finish
  // reason. The API stores them next to the gateway trace of the same run.
  const steps = [];
  const walkRuns = (directory) => {
    for (const entry of readdirSync(directory, { withFileTypes: true })) {
      const full = path.join(directory, entry.name);
      if (entry.isDirectory()) {
        walkRuns(full);
        continue;
      }
      if (!entry.name.endsWith(".opencode.jsonl")) continue;
      for (const line of readFileSync(full, "utf8").split("\n")) {
        if (!line.trim()) continue;
        let event;
        try {
          event = JSON.parse(line);
        } catch {
          continue;
        }
        const native = event.native ?? event.event ?? event;
        const kind = native.type;
        if (typeof kind !== "string") continue;
        steps.push({ type: kind, reason: native.part?.reason ?? null });
      }
    }
  };
  walkRuns(projectsDir);

  await context.close();
  if (video) {
    const files = readdirSync(path.join(outDir, "video-raw")).filter((name) => name.endsWith(".webm"));
    copyFileSync(path.join(outDir, "video-raw", files[0]), path.join(outDir, `assistant-${locale}.webm`));
  }
  writeFileSync(
    path.join(outDir, `console-${locale}.json`),
    JSON.stringify({ consoleErrors, opencodeEvents: steps }, null, 2) + "\n",
  );
  console.log(JSON.stringify({ locale, reply: receipt.reply, gatewayEvents: trace.length, opencodeEvents: steps.length }));
} finally {
  await browser.close();
}
