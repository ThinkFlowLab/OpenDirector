const SUMMARY_MAX_TOKENS = 4096;
const SUMMARY_CHARS_PER_TOKEN = 0.75;
const PREVIOUS_SUMMARY_MAX_CHARS = 16000;
const CONVERSATION_MAX_CHARS = 60000;
const TOOL_RESULT_MAX_CHARS = 2000;
const MESSAGE_TEXT_MAX_CHARS = 8000;

function clip(text, maxChars) {
  const value = String(text ?? "");
  if (value.length <= maxChars) return value;
  const suffix = `\n[... ${value.length - maxChars} more characters truncated]`;
  return `${value.slice(0, Math.max(0, maxChars - suffix.length))}${suffix}`;
}

function summaryBudget(modelMaxTokens) {
  const maxTokens = Math.max(
    256,
    Math.min(SUMMARY_MAX_TOKENS, Number(modelMaxTokens) || SUMMARY_MAX_TOKENS),
  );
  return {
    maxTokens,
    maxChars: Math.max(128, Math.floor(maxTokens * SUMMARY_CHARS_PER_TOKEN)),
    targetTokens: Math.max(128, Math.floor(maxTokens / 2)),
  };
}

function contentText(content) {
  if (typeof content === "string") return content;
  if (!Array.isArray(content)) return "";
  return content
    .filter((block) => block && block.type === "text" && typeof block.text === "string")
    .map((block) => block.text)
    .join("\n");
}

function serializeMessages(messages) {
  const parts = [];
  for (const message of messages ?? []) {
    if (!message || typeof message !== "object") continue;
    if (message.role === "user") {
      const text = contentText(message.content).trim();
      if (text) parts.push(`[User]: ${clip(text, MESSAGE_TEXT_MAX_CHARS)}`);
    } else if (message.role === "assistant") {
      const blocks = Array.isArray(message.content) ? message.content : [];
      const text = contentText(blocks).trim();
      if (text) parts.push(`[Assistant]: ${clip(text, MESSAGE_TEXT_MAX_CHARS)}`);
      const toolCalls = blocks
        .filter((block) => block && block.type === "toolCall")
        .map((block) => {
          const args = Object.entries(block.arguments ?? {})
            .map(([key, value]) => `${key}=${JSON.stringify(value)}`)
            .join(", ");
          return `${block.name}(${args})`;
        });
      if (toolCalls.length) parts.push(`[Assistant tool calls]: ${clip(toolCalls.join("; "), MESSAGE_TEXT_MAX_CHARS)}`);
    } else if (message.role === "toolResult") {
      const text = contentText(message.content).trim();
      if (text) parts.push(`[Tool result]: ${clip(text, TOOL_RESULT_MAX_CHARS)}`);
    }
  }
  return parts.join("\n\n");
}

function fileLists(fileOps) {
  const read = new Set(fileOps?.read ?? []);
  const modified = new Set([...(fileOps?.edited ?? []), ...(fileOps?.written ?? [])]);
  return {
    readFiles: [...read].filter((path) => !modified.has(path)).sort(),
    modifiedFiles: [...modified].sort(),
  };
}

function formatFileOperations(readFiles, modifiedFiles) {
  const sections = [];
  if (readFiles.length) sections.push(`<read-files>\n${readFiles.join("\n")}\n</read-files>`);
  if (modifiedFiles.length) sections.push(`<modified-files>\n${modifiedFiles.join("\n")}\n</modified-files>`);
  return sections.length ? `\n\n${sections.join("\n\n")}` : "";
}

export function buildSummaryPrompt(
  preparation,
  customInstructions,
  budget = summaryBudget(SUMMARY_MAX_TOKENS),
) {
  const messages = [...(preparation.messagesToSummarize ?? []), ...(preparation.turnPrefixMessages ?? [])];
  const conversation = clip(serializeMessages(messages), CONVERSATION_MAX_CHARS);
  const previous = String(preparation.previousSummary ?? "").trim();
  const parts = [];
  if (previous) {
    parts.push(`<previous-summary>\n${clip(previous, PREVIOUS_SUMMARY_MAX_CHARS)}\n</previous-summary>`);
  }
  parts.push(`<conversation>\n${conversation}\n</conversation>`);
  parts.push(
    "You are a context summarization assistant for a long running agent task. " +
    "Rewrite and compress the optional previous summary plus the new conversation into one fresh, compact checkpoint. " +
    "Do NOT preserve every detail from the previous summary: drop superseded details, resolved blockers, old logs, " +
    "repeated tool output, and any information no longer needed to continue the task. " +
    "Keep only the goal, constraints, current state, key decisions, blockers, next steps, and exact file paths, " +
    "function names, and error messages still needed. " +
    `Keep the entire summary under roughly ${budget.targetTokens} tokens and at most ${budget.maxChars} characters. ` +
    "Use this exact structure:\n\n" +
    "## Goal\n## Constraints & Preferences\n## Progress\n### Done\n### In Progress\n### Blocked\n" +
    "## Key Decisions\n## Next Steps\n## Critical Context\n\n" +
    "Do NOT continue the conversation and do NOT call tools. Output only the summary.",
  );
  if (customInstructions) parts.push(`Additional focus: ${customInstructions}`);
  return parts.join("\n\n");
}

export default function piCompactionExtension(pi) {
  pi.on("session_before_compact", async (event, ctx) => {
    const preparation = event?.preparation;
    const model = ctx?.model;
    const complete = ctx?.modelRegistry?.complete;
    if (!preparation || !model || typeof complete !== "function") return undefined;
    const budget = summaryBudget(model.maxTokens);
    const prompt = buildSummaryPrompt(preparation, event.customInstructions, budget);
    let response;
    try {
      response = await complete.call(
        ctx.modelRegistry,
        model,
        {
          messages: [
            {
              role: "user",
              content: [{ type: "text", text: prompt }],
              timestamp: Date.now(),
            },
          ],
        },
        {
          maxTokens: budget.maxTokens,
          reasoning: "off",
          signal: event.signal,
          cacheRetention: "none",
          sessionId: event.sessionId,
        },
      );
    } catch {
      return undefined;
    }
    if (!response || ["error", "length", "aborted"].includes(response.stopReason)) return undefined;
    if (response.errorMessage) return undefined;
    const summaryText = contentText(response.content).trim();
    if (!summaryText) return undefined;
    const { readFiles, modifiedFiles } = fileLists(preparation.fileOps);
    const summary = clip(summaryText + formatFileOperations(readFiles, modifiedFiles), budget.maxChars);
    return {
      compaction: {
        summary,
        firstKeptEntryId: preparation.firstKeptEntryId,
        tokensBefore: preparation.tokensBefore,
        usage: response.usage,
        details: { readFiles, modifiedFiles },
      },
    };
  });
}
