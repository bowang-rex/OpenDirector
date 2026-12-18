import assert from "node:assert/strict";
import test from "node:test";
import { getActiveLocale, setActiveLocale } from "../../../apps/web/src/i18n/messages.ts";
import { assistantFailureText, assistantFailureVisible } from "../../../apps/web/src/features/assistant/assistantFailure.ts";
import { defaultTranslate as tNow } from "../../../apps/web/src/features/assistant/assistantTranslate.ts";

const original = getActiveLocale();

function inLocale<T>(locale: typeof original, run: () => T): T {
  setActiveLocale(locale);
  try { return run(); } finally { setActiveLocale(original); }
}

test("translates a stored failure code in the language shown now", () => {
  const message = { error: "Claude Code 登录已过期…", errorCode: "agent_cli_login" };
  const chinese = inLocale("zh-CN", () => assistantFailureText(message, tNow));
  const english = inLocale("en-US", () => assistantFailureText(message, tNow));
  assert.equal(chinese, inLocale("zh-CN", () => tNow("assistant.failure.login")));
  assert.equal(english, inLocale("en-US", () => tNow("assistant.failure.login")));
  assert.notEqual(chinese, english);
});

test("translates the output limit failure code in the language shown now", () => {
  const message = { error: "模型输出达到最大长度上限，未能生成回复，请调低思考程度或更换模型后重试。",
    errorCode: "agent_output_limit" };
  const chinese = inLocale("zh-CN", () => assistantFailureText(message, tNow));
  const english = inLocale("en-US", () => assistantFailureText(message, tNow));
  assert.equal(chinese, inLocale("zh-CN", () => tNow("assistant.failure.outputLimit")));
  assert.equal(english, inLocale("en-US", () => tNow("assistant.failure.outputLimit")));
  assert.match(chinese, /模型输出达到最大长度上限/);
  assert.match(english, /output length limit/);
});

test("translates the context budget failure in the language shown now", () => {
  const message = { error: "本轮上下文超过请求预算。", errorCode: "context_budget_exceeded" };
  const chinese = inLocale("zh-CN", () => assistantFailureText(message, tNow));
  const english = inLocale("en-US", () => assistantFailureText(message, tNow));
  assert.equal(chinese, inLocale("zh-CN", () => tNow("assistant.failure.budget")));
  assert.equal(english, inLocale("en-US", () => tNow("assistant.failure.budget")));
  assert.match(english, /request budget/);
  assert.match(english, /Shorten the current message/);
  assert.match(english, /start a new conversation/);
  assert.match(english, /clear archived conversations/);
  assert.match(chinese, /精简当前消息/);
  assert.match(chinese, /新建对话/);
  assert.match(chinese, /清理已归档对话/);
  assert.notEqual(chinese, english);
});

test("keeps the stored reason for a code the interface does not translate", () => {
  assert.equal(assistantFailureText({ error: "Agent 执行失败，请检查后端日志。", errorCode: "operation_rejected" }, tNow),
    "Agent 执行失败，请检查后端日志。");
});

test("a turn without a stored failure has nothing to say", () => {
  assert.equal(assistantFailureText({}, tNow), "");
});

test("shows an interrupted error even when an earlier step produced text", () => {
  assert.equal(assistantFailureVisible({
    status: "interrupted", text: "Partial answer", error: "模型输出达到最大长度上限。",
    errorCode: "agent_output_limit",
  }), true);
  assert.equal(assistantFailureVisible({
    status: "interrupted", text: "Partial answer", error: "Agent 执行失败，请检查后端日志。",
  }), true);
  assert.equal(assistantFailureVisible({
    status: "interrupted", text: "Partial answer", errorCode: "agent_output_limit",
  }), true);
});

test("keeps partial text visible without a failure line when it has no error", () => {
  assert.equal(assistantFailureVisible({ status: "interrupted", text: "Partial answer" }), false);
  assert.equal(assistantFailureVisible({ status: "complete", text: "Answer" }), false);
  assert.equal(assistantFailureVisible({ status: "streaming", text: "", error: "…" }), false);
  assert.equal(assistantFailureVisible({ status: "complete", text: "" }), true);
  assert.equal(assistantFailureVisible({
    status: "complete", text: "Answer", error: "cleanup failed", errorCode: "agent_cli_cleanup_failed",
  }), true);
});
