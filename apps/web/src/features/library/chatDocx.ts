import { tNow } from "../../i18n/messages.ts";

export const DOCX_MAX_BYTES = 8 * 1024 * 1024;

export function isDocxName(name: string): boolean {
  return /\.docx$/i.test(name);
}

export async function assertChatDocx(
  file: Pick<File, "size">,
  signal?: AbortSignal,
): Promise<void> {
  signal?.throwIfAborted();
  if (file.size > DOCX_MAX_BYTES)
    throw new Error(tNow("errors.upload.docxSize"));
}
