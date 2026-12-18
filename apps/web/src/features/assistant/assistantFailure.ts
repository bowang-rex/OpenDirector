import type { ChatMessage } from "../../backend/chat";
import type { Translate } from "../../i18n/I18nProvider.tsx";
import type { MessageKey } from "../../i18n/types.ts";
import { defaultTranslate } from "./assistantTranslate.ts";

const BY_CODE: Record<string, MessageKey> = {
  agent_cli_login: "assistant.failure.login",
  agent_cli_cleanup_failed: "assistant.failure.cleanup",
  agent_cli_exit: "assistant.failure.exit",
  agent_cli_output_invalid: "assistant.failure.output",
  agent_output_limit: "assistant.failure.outputLimit",
  context_budget_exceeded: "assistant.failure.budget",
};

export function assistantFailureText(
  message: Pick<ChatMessage, "error" | "errorCode">,
  t: Translate = defaultTranslate,
): string {
  const key = message.errorCode ? BY_CODE[message.errorCode] : undefined;
  if (key) return t(key);
  return message.error ?? "";
}

export function assistantFailureVisible(
  message: Pick<ChatMessage, "error" | "errorCode" | "status" | "text" | "tools">,
): boolean {
  if (message.status === "streaming") return false;
  if (message.status === "interrupted" && (message.error || message.errorCode)) return true;
  return (!message.text || message.errorCode === "agent_cli_cleanup_failed") &&
    (!message.tools?.length || !!message.error);
}
