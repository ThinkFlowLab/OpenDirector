/// <reference lib="es2023.intl" />
import type { ProviderUsage, SpendCall, SpendQuote, SpendRequest } from "../../contracts/generated.ts";
import { translate } from "../../i18n/messages.ts";
import type { Locale } from "../../i18n/types.ts";

export function pendingGenerationReviews(
  requests: readonly Pick<SpendRequest, "id" | "specId" | "status">[] = [],
) {
  const reviews = new Map<string, string>();
  for (const request of requests) {
    if (request.status === "pending" && request.specId) reviews.set(request.specId, request.id);
  }
  return reviews;
}

export function money(value: string, currency: string, locale: Locale): string {
  const parts = new Intl.NumberFormat(locale, { style: "currency", currency,
    currencyDisplay: locale === "zh-CN" ? "name" : "code", maximumFractionDigits: 24,
  }).formatToParts(value as `${number}`);
  return parts.map(part => locale === "zh-CN" && part.type === "currency" ? " " + part.value : part.value).join("");
}

export function usageDetails(
  { line, usage, usageSource, providerUsage }: Pick<SpendCall, "line" | "usage" | "usageSource" | "providerUsage">,
  locale: Locale,
) {
  const rows: (ProviderUsage & { source: NonNullable<SpendCall["usageSource"]> })[] = [];
  if (line.price && usage != null && usageSource && (usageSource !== "provider" || !providerUsage)) {
    rows.push({ source: usageSource, quantity: usage, unit: line.price.unit });
  }
  if (providerUsage) rows.push({ source: "provider", ...providerUsage });
  return rows.map(({ source, unit, quantity }) =>
    source === "provider" && unit === "input_character"
      ? translate(locale, "spend.reportedCharacters", { count: quantity })
      : `${translate(locale, `spend.usage.${source}`)} ${quantity} ${translate(locale, `spend.unit.${unit}`)}`,
  );
}

export function generationOutput(quote: SpendQuote) {
  const operation = quote.lines.at(-1)?.operation;
  if (quote.candidates != null && (quote.lines.length !== quote.candidates ||
      !quote.lines.every(line => line.operation === operation))) return "tasks";
  switch (operation) {
    case "image": case "video": case "music": case "speech": return operation;
    default: return "tasks";
  }
}

export function uniformOutputPrice(quote: SpendQuote) {
  const first = quote.lines[0];
  if (!first?.price || first.amount == null || quote.lines.length !== (quote.candidates ?? 1)) return;
  const { currency } = first.price;
  if (quote.lines.every(line => line.quantityBasis !== "maximum" && line.operation === first.operation &&
      line.modelId === first.modelId && line.price?.currency === currency && line.amount === first.amount)) {
    return {amount: first.amount, currency, model: first.modelId};
  }
}
