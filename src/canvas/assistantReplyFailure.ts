import type { ChatMessage } from "../backend/chat";
import type { Translate } from "../i18n/I18nProvider.tsx";

/** Visible reason for a failed assistant turn, or null when the empty-reply placeholder applies. */
export function assistantReplyFailure(message: ChatMessage, t: Translate): string | null {
  if (message.errorCode === "authentication_failed") {
    return t("assistant.reply.authenticationFailed");
  }
  if (message.error && message.status !== "streaming") return message.error;
  return null;
}

export function isAuthenticationFailure(message: ChatMessage): boolean {
  return message.errorCode === "authentication_failed" || message.status === "failed";
}
