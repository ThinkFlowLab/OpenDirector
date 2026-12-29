import { existsSync, readdirSync, readFileSync } from "node:fs";
import path from "node:path";
import type { Plugin } from "vite";

export const COMMUNITY_LOCALE_PLACEHOLDER = "/*__OPENDIRECTOR_COMMUNITY_LOCALES__*/[]";

function compareLocaleCodes(left: string, right: string): number {
  const leftKey = left.toLowerCase();
  const rightKey = right.toLowerCase();
  if (leftKey !== rightKey) return leftKey < rightKey ? -1 : 1;
  if (left === right) return 0;
  return left < right ? -1 : 1;
}

export type CommunityLocaleBootMeta = {
  locale: string;
  direction: "ltr" | "rtl";
  displayName?: string;
  title?: string;
  description?: string;
};

export function readCommunityLocaleBootMeta(localesDir: string): CommunityLocaleBootMeta[] {
  if (!existsSync(localesDir)) return [];
  const meta: CommunityLocaleBootMeta[] = [];
  for (const name of readdirSync(localesDir).filter((entry) => entry.endsWith(".json")).sort()) {
    try {
      const data = JSON.parse(readFileSync(path.join(localesDir, name), "utf8"));
      if (typeof data.locale !== "string" || !data.locale) continue;
      meta.push({
        locale: data.locale,
        direction: data.direction === "rtl" ? "rtl" : "ltr",
        displayName: data.displayName,
        title: data.title,
        description: data.description,
      });
    } catch {
    }
  }
  return meta.sort((left, right) => compareLocaleCodes(left.locale, right.locale));
}

export function injectCommunityLocaleBootMeta(
  html: string,
  meta: CommunityLocaleBootMeta[],
): string {
  const sorted = [...meta].sort((left, right) => compareLocaleCodes(left.locale, right.locale));
  const serialized = JSON.stringify(sorted).replace(/</g, "\\u003c");
  return html.replace(COMMUNITY_LOCALE_PLACEHOLDER, () => serialized);
}

export function communityLocaleMetaPlugin(localesDir: string): Plugin {
  return {
    name: "opendirector-community-locale-meta",
    transformIndexHtml: {
      order: "pre",
      handler(html) {
        return injectCommunityLocaleBootMeta(html, readCommunityLocaleBootMeta(localesDir));
      },
    },
  };
}
