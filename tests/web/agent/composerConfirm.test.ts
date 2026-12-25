import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import path from "node:path";
import {
  composerEditorLocked,
  confirmInsertCaret,
  confirmRestoreCaret,
  pendingConfirmStillValid,
  shouldRestoreEditorFocus,
} from "../../../apps/web/src/features/assistant/composerConfirm.ts";
import {
  referenceInsertion,
  CHAT_REFERENCE_RULES,
} from "../../../apps/web/src/features/assistant/chatReferenceInsertion.ts";
import { editContent, editingText } from "../../../apps/web/src/features/assistant/chatReferenceDOM.ts";
import type { ReferenceAsset, ReferenceContent } from "../../../apps/web/src/features/assistant/chatReferenceContent.ts";

const root = path.dirname(fileURLToPath(import.meta.url));
const panelSource = readFileSync(
  path.join(root, "../../../apps/web/src/features/assistant/AssistantPanel.tsx"),
  "utf8",
);
const editorSource = readFileSync(
  path.join(root, "../../../apps/web/src/features/assistant/ChatReferenceEditor.tsx"),
  "utf8",
);

const asset: ReferenceAsset = {
  id: "note-1",
  name: "note.txt",
  type: "text/plain",
  fingerprint: "fp-note",
  size: 12,
};

/** Reproduce concurrent typing during async reference prepare, then insert. */
function insertWithConcurrentTyping(
  before: ReferenceContent,
  clickEnd: number,
  typed: string,
) {
  const at = confirmInsertCaret({ start: clickEnd, end: clickEnd }, editingText(before).length);
  const draft = typed
    ? editContent(before, at, [{ type: "text", text: typed }])
    : before;
  const liveCaret = {
    start: at.end + typed.length,
    end: at.end + typed.length,
  };
  const inserted = referenceInsertion(
    draft,
    at,
    [asset],
    [],
    CHAT_REFERENCE_RULES,
  );
  const restore = confirmRestoreCaret(
    at.end,
    1,
    liveCaret,
    inserted.caret,
  );
  return { ...inserted, restore, draft };
}

test("composerEditorLocked — preparing or adding references must not lock typing (#949)", () => {
  assert.equal(
    composerEditorLocked({
      readOnly: false,
      browsing: false,
      loaded: true,
      sending: false,
      started: false,
    }),
    false,
  );
  assert.equal(
    composerEditorLocked({
      readOnly: true,
      browsing: false,
      loaded: true,
      sending: false,
      started: false,
    }),
    true,
  );
  assert.equal(
    composerEditorLocked({
      readOnly: false,
      browsing: true,
      loaded: true,
      sending: false,
      started: false,
    }),
    true,
  );
  assert.equal(
    composerEditorLocked({
      readOnly: false,
      browsing: false,
      loaded: false,
      sending: false,
      started: false,
    }),
    true,
  );
  assert.equal(
    composerEditorLocked({
      readOnly: false,
      browsing: false,
      loaded: true,
      sending: true,
      started: false,
    }),
    true,
  );
  assert.equal(
    composerEditorLocked({
      readOnly: false,
      browsing: false,
      loaded: true,
      sending: true,
      started: true,
    }),
    false,
  );
});

test("pendingConfirmStillValid — concurrent draft typing does not cancel confirmation (#949)", () => {
  assert.equal(
    pendingConfirmStillValid({
      aborted: false,
      open: true,
      isCurrentBatch: true,
      adaptLocked: false,
      sameStaged: true,
    }),
    true,
  );
  for (const state of [
    { aborted: true, open: true, isCurrentBatch: true, adaptLocked: false, sameStaged: true },
    { aborted: false, open: false, isCurrentBatch: true, adaptLocked: false, sameStaged: true },
    { aborted: false, open: true, isCurrentBatch: false, adaptLocked: false, sameStaged: true },
    { aborted: false, open: true, isCurrentBatch: true, adaptLocked: true, sameStaged: true },
    { aborted: false, open: true, isCurrentBatch: true, adaptLocked: false, sameStaged: false },
  ]) {
    assert.equal(pendingConfirmStillValid(state), false, JSON.stringify(state));
  }
});

test("confirmInsertCaret — clamps the pending-confirm click caret into a shortened draft", () => {
  assert.deepEqual(confirmInsertCaret({ start: 0, end: 0 }, 0), { start: 0, end: 0 });
  assert.deepEqual(confirmInsertCaret({ start: 5, end: 5 }, 3), { start: 3, end: 3 });
  assert.deepEqual(confirmInsertCaret({ start: 2, end: 2 }, 10), { start: 2, end: 2 });
  assert.deepEqual(confirmInsertCaret({ start: -1, end: 4 }, 4), { start: 0, end: 4 });
});

test("confirmRestoreCaret — keeps the live typing caret after the inserted reference", () => {
  assert.deepEqual(
    confirmRestoreCaret(0, 1, { start: 5, end: 5 }, { start: 1, end: 1 }),
    { start: 6, end: 6 },
  );
  assert.deepEqual(
    confirmRestoreCaret(3, 2, { start: 3, end: 3 }, { start: 5, end: 5 }),
    { start: 5, end: 5 },
  );
});

test("confirmRestoreCaret — a live caret before the insertion point stays where the user moved it", () => {
  assert.deepEqual(
    confirmRestoreCaret(3, 2, { start: 1, end: 1 }, { start: 5, end: 5 }),
    { start: 1, end: 1 },
  );
  assert.deepEqual(
    confirmRestoreCaret(3, 1, { start: 1, end: 4 }, { start: 4, end: 4 }),
    { start: 1, end: 5 },
  );
  assert.deepEqual(
    confirmRestoreCaret(3, 1, null, { start: 4, end: 4 }),
    { start: 4, end: 4 },
  );
});

test("regular insert keeps the @ mention range so choosing a mention replaces the @", () => {
  const typed: ReferenceContent = [{ type: "text", text: "@" }];
  const mentionRange = { start: 0, end: 1 };
  const inserted = referenceInsertion(typed, mentionRange, [asset], [], CHAT_REFERENCE_RULES);
  assert.equal(editingText(inserted.content), "￼");
  assert.match(
    editorSource,
    /const target = pendingConfirm\s*\? confirmInsertCaret\(at, editingText\(current\.current\)\.length\)\s*: at;/,
    "only pending canvas confirmation may clamp the click caret; regular inserts keep at.start",
  );
  assert.doesNotMatch(
    editorSource,
    /confirmInsertCaret\(at\.end,/,
    "insert must not collapse every range to at.end",
  );
});

test("regular insert over a selection replaces the selected text", () => {
  const draft: ReferenceContent = [{ type: "text", text: "hello world" }];
  const inserted = referenceInsertion(draft, { start: 6, end: 11 }, [asset], [], CHAT_REFERENCE_RULES);
  assert.equal(editingText(inserted.content), "hello ￼");
});

test("Enter and form submit do not cancel a pending canvas confirmation", () => {
  const guards = panelSource.match(
    /if \(confirming\.current \|\| checkingReferences \|\| chat\.adding\) return;/g,
  );
  assert.equal(guards?.length, 2, "both Enter onSubmit and form submit must ignore sends while confirmation is in flight");
});

test("shouldRestoreEditorFocus — does not steal focus from another control", () => {
  const doc = { body: { id: "body" } } as unknown as Document;
  const editor = { ownerDocument: doc, id: "editor" } as unknown as Element;
  const other = { ownerDocument: doc, id: "other" } as unknown as Element;
  assert.equal(shouldRestoreEditorFocus(editor, editor), true);
  assert.equal(shouldRestoreEditorFocus(doc.body as unknown as Element, editor), true);
  assert.equal(shouldRestoreEditorFocus(null, editor), true);
  assert.equal(shouldRestoreEditorFocus(other, editor), false);
  assert.equal(shouldRestoreEditorFocus(editor, null), false);
});

test("regression #949 — English typing during prepare keeps every character after the reference", () => {
  const result = insertWithConcurrentTyping([], 0, "Keep the ending.");
  assert.equal(editingText(result.content), "\ufffcKeep the ending.");
  assert.deepEqual(result.restore, { start: 17, end: 17 });
});

test("regression #949 — Chinese text typed during a delayed prepare stays after the reference", () => {
  const result = insertWithConcurrentTyping([], 0, "保留完整输入");
  assert.equal(editingText(result.content), "\ufffc保留完整输入");
  assert.deepEqual(result.restore, {
    start: 1 + "保留完整输入".length,
    end: 1 + "保留完整输入".length,
  });
});

test("regression #949 — inserting into an existing draft keeps surrounding text and concurrent typing", () => {
  const before: ReferenceContent = [{ type: "text", text: "hello world" }];
  const result = insertWithConcurrentTyping(before, 6, "X");
  assert.equal(editingText(result.content), "hello \ufffcXworld");
  assert.deepEqual(result.restore, { start: 8, end: 8 });
});

test("regression #949 — cancelled confirmation keeps the typed draft without inserting", () => {
  const typed = insertWithConcurrentTyping([], 0, "Keep the ending.");
  assert.equal(editingText(typed.draft), "Keep the ending.");
  assert.equal(
    pendingConfirmStillValid({
      aborted: true,
      open: true,
      isCurrentBatch: true,
      adaptLocked: false,
      sameStaged: true,
    }),
    false,
  );
});

test("AssistantPanel wires composerEditorLocked and allows draft edits during confirm (#949)", () => {
  assert.match(
    panelSource,
    /composerEditorLocked/,
    "AssistantPanel must use composerEditorLocked so checking/adding does not disable typing",
  );
  assert.match(
    panelSource,
    /disabled=\{editorLocked\}/,
    "ChatReferenceEditor disabled prop must use editorLocked, not the full locked flag",
  );
  assert.match(
    panelSource,
    /pendingConfirmStillValid/,
    "confirmPending must tolerate concurrent draft typing",
  );
  assert.doesNotMatch(
    panelSource,
    /latest\.current\.value\.draft === before\.draft/,
    "draft equality must not abort confirmation after concurrent typing",
  );
  assert.doesNotMatch(
    panelSource,
    /latest\.current\.value\.draftContent === before\.draftContent/,
    "draftContent equality must not abort confirmation after concurrent typing",
  );
});

test("ChatReferenceEditor restores focus only when the user did not move it (#949)", () => {
  assert.match(
    editorSource,
    /shouldRestoreEditorFocus/,
    "insert focus restore must consult shouldRestoreEditorFocus",
  );
  assert.match(
    editorSource,
    /whenNotComposing/,
    "confirmations must wait for IME composition to finish before painting",
  );
  assert.match(
    editorSource,
    /confirmRestoreCaret/,
    "insert must preserve the live caret across concurrent typing",
  );
});
