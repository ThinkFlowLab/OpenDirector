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
  shouldReplayPendingConfirmFocus,
  shouldRestoreEditorFocus,
} from "../../../apps/web/src/features/assistant/composerConfirm.ts";
import {
  referenceInsertion,
  CHAT_REFERENCE_RULES,
} from "../../../apps/web/src/features/assistant/chatReferenceInsertion.ts";
import {
  editContent,
  editingText,
  readDOM,
  select,
  selection,
  type Caret,
} from "../../../apps/web/src/features/assistant/chatReferenceDOM.ts";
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

function withEditorDOM<T>(run: (env: {
  rootEl: HTMLElement;
  bodyEl: HTMLElement;
  otherEl: HTMLElement;
  setActive: (el: Element | null) => void;
  getActive: () => Element | null;
  paintContent: (content: ReferenceContent, at: Caret) => void;
  typeTextAtSelection: (text: string) => { content: ReferenceContent; caret: Caret };
  moveCaret: (at: Caret) => Caret;
  schedulePendingConfirmRaf: (
    publishedContent: ReferenceContent,
    restore: Caret,
    getCurrentContent: () => ReferenceContent,
    getSavedCaret: () => Caret,
  ) => void;
  flushRaf: () => void;
  focusCalls: Caret[];
}) => T): T {
  class FakeNode {
    nodeType: number;
    nodeName: string;
    parentNode: FakeNode | null = null;
    childNodes: FakeNode[] = [];
    textContent: string | null = null;
    ownerDocument: FakeDocument;
    constructor(nodeType: number, nodeName: string, doc: FakeDocument) {
      this.nodeType = nodeType;
      this.nodeName = nodeName;
      this.ownerDocument = doc;
    }
    get firstChild(): FakeNode | null {
      return this.childNodes[0] ?? null;
    }
    append(...nodes: FakeNode[]) {
      for (const node of nodes) {
        if (node.nodeType === 11) {
          this.append(...node.childNodes);
          node.childNodes = [];
          continue;
        }
        node.parentNode = this;
        this.childNodes.push(node);
      }
    }
    replaceChildren(...nodes: FakeNode[]) {
      for (const child of this.childNodes) child.parentNode = null;
      this.childNodes = [];
      this.append(...nodes);
    }
    contains(target: FakeNode | null): boolean {
      let cur: FakeNode | null = target;
      while (cur) {
        if (cur === this) return true;
        cur = cur.parentNode;
      }
      return false;
    }
    cloneNode(deep = false): FakeNode {
      if (this.nodeType === 3) {
        return new FakeText(this.textContent ?? "", this.ownerDocument);
      }
      const copy = new FakeElement(this.nodeName, this.ownerDocument);
      if (this instanceof FakeElement) {
        copy.dataset = { ...this.dataset };
      }
      if (deep) {
        for (const child of this.childNodes) {
          copy.append(child.cloneNode(true));
        }
      }
      return copy;
    }
  }

  class FakeText extends FakeNode {
    constructor(text: string, doc: FakeDocument) {
      super(3, "#text", doc);
      this.textContent = text;
    }
  }

  class FakeElement extends FakeNode {
    dataset: Record<string, string> = {};
    isContentEditable = true;
    constructor(tagName: string, doc: FakeDocument) {
      super(1, tagName.toUpperCase(), doc);
    }
    closest() {
      return null;
    }
    focus() {
      this.ownerDocument.activeElement = this;
    }
  }

  class FakeFragment extends FakeNode {
    constructor(doc: FakeDocument) {
      super(11, "#document-fragment", doc);
    }
  }

  class FakeRange {
    startContainer: FakeNode;
    startOffset = 0;
    endContainer: FakeNode;
    endOffset = 0;
    private doc: FakeDocument;
    constructor(doc: FakeDocument) {
      this.doc = doc;
      this.startContainer = doc.body;
      this.endContainer = doc.body;
    }
    selectNodeContents(node: FakeNode) {
      this.startContainer = node;
      this.startOffset = 0;
      this.endContainer = node;
      this.endOffset = node.childNodes.length;
    }
    setStart(node: FakeNode, offset: number) {
      this.startContainer = node;
      this.startOffset = offset;
    }
    setEnd(node: FakeNode, offset: number) {
      this.endContainer = node;
      this.endOffset = offset;
    }
    cloneContents(): FakeFragment {
      const fragment = new FakeFragment(this.doc);
      const rootNode = this.startContainer;
      let stopped = false;
      const clonePrefix = (node: FakeNode): FakeNode | null => {
        if (stopped) return null;
        if (node === this.endContainer) {
          stopped = true;
          if (node.nodeType === 3) {
            return new FakeText((node.textContent ?? "").slice(0, this.endOffset), this.doc);
          }
          const el = new FakeElement(node.nodeName, this.doc);
          if (node instanceof FakeElement) el.dataset = { ...node.dataset };
          for (let i = 0; i < this.endOffset && i < node.childNodes.length; i++) {
            el.append(node.childNodes[i].cloneNode(true));
          }
          return el;
        }
        if (node.nodeType === 3) {
          return node.cloneNode(false);
        }
        const el = new FakeElement(node.nodeName, this.doc);
        if (node instanceof FakeElement) el.dataset = { ...node.dataset };
        for (const child of node.childNodes) {
          const cloned = clonePrefix(child);
          if (cloned) el.append(cloned);
          if (stopped) break;
        }
        return el;
      };
      if (rootNode === this.endContainer) {
        for (let i = 0; i < this.endOffset && i < rootNode.childNodes.length; i++) {
          fragment.append(rootNode.childNodes[i].cloneNode(true));
        }
        return fragment;
      }
      for (const child of rootNode.childNodes) {
        const cloned = clonePrefix(child);
        if (cloned) fragment.append(cloned);
        if (stopped) break;
      }
      return fragment;
    }
  }

  class FakeDocument {
    body: FakeElement;
    activeElement: FakeElement | null = null;
    constructor() {
      this.body = new FakeElement("BODY", this);
      this.activeElement = this.body;
    }
    createElement(tag: string) {
      return new FakeElement(tag, this);
    }
    createTextNode(text: string) {
      return new FakeText(text, this);
    }
    createRange() {
      return new FakeRange(this);
    }
  }

  const doc = new FakeDocument();
  const rootEl = doc.createElement("DIV");
  const otherEl = doc.createElement("BUTTON");
  doc.body.append(rootEl, otherEl);

  let currentRange: FakeRange | null = null;
  const fakeSelection = {
    get rangeCount() {
      return currentRange ? 1 : 0;
    },
    getRangeAt(index: number) {
      if (index !== 0 || !currentRange) throw new Error("No range");
      return currentRange;
    },
    removeAllRanges() {
      currentRange = null;
    },
    addRange(range: FakeRange) {
      currentRange = range;
    },
  };

  const rafQueue: Array<() => void> = [];
  const previous = {
    HTMLElement: globalThis.HTMLElement,
    Node: globalThis.Node,
    document: globalThis.document,
    window: globalThis.window,
    requestAnimationFrame: globalThis.requestAnimationFrame,
  };

  globalThis.HTMLElement = FakeElement as unknown as typeof HTMLElement;
  globalThis.Node = { TEXT_NODE: 3 } as typeof Node;
  globalThis.document = doc as unknown as Document;
  globalThis.window = {
    getSelection: () => fakeSelection,
  } as unknown as Window & typeof globalThis;
  globalThis.requestAnimationFrame = ((cb: FrameRequestCallback) => {
    rafQueue.push(() => cb(0));
    return rafQueue.length;
  }) as typeof requestAnimationFrame;

  const focusCalls: Caret[] = [];
  const rootAsHtml = rootEl as unknown as HTMLElement;

  const paintContent = (content: ReferenceContent, at: Caret) => {
    const children: FakeNode[] = [];
    for (const part of content) {
      if (part.type === "text") {
        children.push(doc.createTextNode(part.text));
      } else if (part.type === "reference") {
        const chip = doc.createElement("SPAN");
        chip.dataset.reference = JSON.stringify(part);
        children.push(chip);
      }
    }
    children.push(doc.createTextNode("\u200b"));
    rootEl.replaceChildren(...children);
    select(rootAsHtml, at);
  };

  const typeTextAtSelection = (text: string) => {
    const current = selection(rootAsHtml);
    assert.ok(current, "selection must be inside root before typing");
    const before = readDOM(rootAsHtml);
    const nextContent = editContent(before, current, [{ type: "text", text }]);
    const nextPos = current.start + text.length;
    const nextCaret = { start: nextPos, end: nextPos };
    paintContent(nextContent, nextCaret);
    return { content: nextContent, caret: nextCaret };
  };

  const moveCaret = (at: Caret) => {
    select(rootAsHtml, at);
    const after = selection(rootAsHtml);
    assert.ok(after, "selection must be inside root after moving caret");
    return after;
  };

  const focusEditor = (at: Caret) => {
    focusCalls.push(at);
    rootEl.focus();
    select(rootAsHtml, at);
  };

  const schedulePendingConfirmRaf = (
    publishedContent: ReferenceContent,
    restore: Caret,
    getCurrentContent: () => ReferenceContent,
    getSavedCaret: () => Caret,
  ) => {
    requestAnimationFrame(() => {
      if (
        document.activeElement === rootAsHtml ||
        !shouldReplayPendingConfirmFocus({
          active: document.activeElement,
          editor: rootAsHtml,
          publishedContent,
          currentContent: getCurrentContent(),
          publishedCaret: restore,
          currentCaret: getSavedCaret(),
        })
      )
        return;
      focusEditor(restore);
    });
  };

  try {
    return run({
      rootEl: rootAsHtml,
      bodyEl: doc.body as unknown as HTMLElement,
      otherEl: otherEl as unknown as HTMLElement,
      setActive: (el) => {
        doc.activeElement = el as unknown as FakeElement | null;
      },
      getActive: () => doc.activeElement as unknown as Element | null,
      paintContent,
      typeTextAtSelection,
      moveCaret,
      schedulePendingConfirmRaf,
      flushRaf: () => {
        while (rafQueue.length) rafQueue.shift()!();
      },
      focusCalls,
    });
  } finally {
    globalThis.HTMLElement = previous.HTMLElement;
    globalThis.Node = previous.Node;
    globalThis.document = previous.document;
    globalThis.window = previous.window;
    globalThis.requestAnimationFrame = previous.requestAnimationFrame;
  }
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
  assert.equal(
    composerEditorLocked({
      readOnly: false,
      browsing: false,
      loaded: true,
      sending: false,
      started: false,
      submittingDecision: true,
    }),
    true,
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
  assert.match(
    panelSource,
    /const submitComposer = \(\) => \{\s*if \(confirming\.current \|\| locked\) return;/,
    "submitComposer must ignore sends while confirmation is in flight",
  );
  assert.match(
    panelSource,
    /onSubmit=\{\(event\) => \{\s*event\.preventDefault\(\);\s*submitComposer\(\);\s*\}\}/,
    "form submit must route through submitComposer",
  );
  assert.match(
    panelSource,
    /onSubmit=\{submitComposer\}/,
    "editor Enter submit must route through submitComposer",
  );
});

test("shouldRestoreEditorFocus — only restores when blurred to body/null, never when already focused or on another control", () => {
  const doc = { body: { id: "body" } } as unknown as Document;
  const editor = { ownerDocument: doc, id: "editor" } as unknown as Element;
  const other = { ownerDocument: doc, id: "other" } as unknown as Element;
  assert.equal(shouldRestoreEditorFocus(editor, editor), false);
  assert.equal(shouldRestoreEditorFocus(doc.body as unknown as Element, editor), true);
  assert.equal(shouldRestoreEditorFocus(null, editor), true);
  assert.equal(shouldRestoreEditorFocus(other, editor), false);
  assert.equal(shouldRestoreEditorFocus(editor, null), false);
});

test("DOM regression #949 — typing between publish() and RAF keeps the live caret and preserves keystroke order", () => {
  withEditorDOM((env) => {
    const inserted = insertWithConcurrentTyping([], 0, "hello");
    let currentContent = inserted.content;
    let savedCaret = inserted.restore;
    env.setActive(env.rootEl);
    env.paintContent(currentContent, savedCaret);
    assert.deepEqual(selection(env.rootEl), { start: 6, end: 6 });

    env.schedulePendingConfirmRaf(
      currentContent,
      savedCaret,
      () => currentContent,
      () => savedCaret,
    );
    const afterFirstKey = env.typeTextAtSelection("!");
    currentContent = afterFirstKey.content;
    savedCaret = afterFirstKey.caret;
    assert.deepEqual(selection(env.rootEl), { start: 7, end: 7 });
    env.flushRaf();
    assert.equal(env.focusCalls.length, 0);
    assert.deepEqual(selection(env.rootEl), { start: 7, end: 7 });
    const afterSecondKey = env.typeTextAtSelection("?");
    assert.equal(editingText(afterSecondKey.content), "\ufffchello!?");
    assert.deepEqual(selection(env.rootEl), { start: 8, end: 8 });
  });
});

test("DOM regression #949 — moving the caret between publish() and RAF is not snapped back", () => {
  withEditorDOM((env) => {
    const inserted = insertWithConcurrentTyping([], 0, "hello");
    const currentContent = inserted.content;
    let savedCaret = inserted.restore;

    env.setActive(env.rootEl);
    env.paintContent(currentContent, savedCaret);
    env.schedulePendingConfirmRaf(
      currentContent,
      savedCaret,
      () => currentContent,
      () => savedCaret,
    );
    savedCaret = env.moveCaret({ start: 2, end: 2 });
    assert.deepEqual(selection(env.rootEl), { start: 2, end: 2 });

    env.flushRaf();
    assert.equal(env.focusCalls.length, 0);
    assert.deepEqual(selection(env.rootEl), { start: 2, end: 2 });
  });
});

test("DOM regression #949 — blurred editor restores focus on RAF only when draft and selection are unchanged", () => {
  withEditorDOM((env) => {
    const inserted = insertWithConcurrentTyping([], 0, "hello");
    const currentContent = inserted.content;
    const savedCaret = inserted.restore;
    env.setActive(env.bodyEl);
    env.paintContent(currentContent, savedCaret);
    env.schedulePendingConfirmRaf(
      currentContent,
      savedCaret,
      () => currentContent,
      () => savedCaret,
    );

    env.flushRaf();
    assert.equal(env.focusCalls.length, 1);
    assert.equal(env.getActive(), env.rootEl);
    assert.deepEqual(selection(env.rootEl), { start: 6, end: 6 });
  });

  withEditorDOM((env) => {
    const inserted = insertWithConcurrentTyping([], 0, "hello");
    let currentContent = inserted.content;
    let savedCaret = inserted.restore;

    env.setActive(env.rootEl);
    env.paintContent(currentContent, savedCaret);
    env.schedulePendingConfirmRaf(
      currentContent,
      savedCaret,
      () => currentContent,
      () => savedCaret,
    );
    const edited = env.typeTextAtSelection("!");
    currentContent = edited.content;
    savedCaret = edited.caret;
    env.setActive(env.bodyEl);

    env.flushRaf();
    assert.equal(env.focusCalls.length, 0);
    assert.equal(env.getActive(), env.bodyEl);
  });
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
    /disabled=\{\(editorLocked \|\| !!chat\.draftConflict\) && !canStage\}/,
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

test("ChatReferenceEditor skips focused caret replay and restores focus only when safe (#949)", () => {
  assert.match(
    editorSource,
    /document\.activeElement === root\.current/,
    "pending-confirm RAF must skip caret replay when the editor is already focused",
  );
  assert.match(
    editorSource,
    /shouldReplayPendingConfirmFocus/,
    "pending-confirm RAF must verify blur and unchanged draft+selection before replaying focus",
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
