import { existsSync, readFileSync } from "node:fs";
import { registerHooks } from "node:module";
import { pathToFileURL } from "node:url";
import ts from "typescript";

export function registerDramaHooks() {
  return registerHooks({
    resolve(specifier, context, nextResolve) {
      if (
        (specifier.startsWith("./") || specifier.startsWith("../")) &&
        !/\.[a-z0-9]+$/i.test(specifier) &&
        context.parentURL
      ) {
        for (const ext of [".ts", ".tsx"]) {
          const candidateUrl = new URL(`${specifier}${ext}`, context.parentURL);
          if (existsSync(candidateUrl)) {
            return {
              shortCircuit: true,
              url: candidateUrl.href,
            };
          }
        }
      }
      return nextResolve(specifier, context);
    },
    load(url, context, nextLoad) {
      if (
        url.endsWith("/NodeComposer.tsx") ||
        url.endsWith("/workspaceChrome.tsx")
      ) {
        return {
          format: "module",
          shortCircuit: true,
          source:
            "export let getNodeGenerationSettings, toolOutputKind, jobTime, incomingNodes;",
        };
      }
      if (url.endsWith(".css")) {
        return { format: "module", shortCircuit: true, source: "" };
      }
      if (!url.endsWith(".tsx")) return nextLoad(url, context);
      return {
        format: "module",
        shortCircuit: true,
        source: ts.transpileModule(readFileSync(new URL(url), "utf8"), {
          compilerOptions: {
            jsx: ts.JsxEmit.ReactJSX,
            module: ts.ModuleKind.ESNext,
            target: ts.ScriptTarget.ESNext,
          },
        }).outputText,
      };
    },
  });
}

export class FakeDomNode {
  nodeType: number;
  nodeName: string;
  tagName: string;
  namespaceURI = "http://www.w3.org/1999/xhtml";
  childNodes: FakeDomNode[] = [];
  parentNode: FakeDomNode | null = null;
  attributes = new Map<string, string>();
  listeners = new Map<string, Set<(ev: unknown) => void>>();
  style: Record<string, string> = {};
  dataset: Record<string, string> = {};
  title = "";
  _value = "";
  _selected = false;
  checked = false;
  defaultChecked = false;
  defaultSelected = false;
  disabled = false;
  isConnected = true;
  nodeValue = "";

  constructor(nodeType: number, tagName = "") {
    this.nodeType = nodeType;
    this.nodeName = tagName.toUpperCase();
    this.tagName = tagName.toUpperCase();
  }
  focus() {}
  blur() {}
  click() {}
  contains(other: FakeDomNode | null): boolean {
    let cur = other;
    while (cur) {
      if (cur === this) return true;
      cur = cur.parentNode;
    }
    return false;
  }
  get ownerDocument() {
    return globalThis.document;
  }
  get firstChild(): FakeDomNode | null {
    return this.childNodes[0] ?? null;
  }
  get nextSibling(): FakeDomNode | null {
    if (!this.parentNode) return null;
    const i = this.parentNode.childNodes.indexOf(this);
    return i >= 0 ? (this.parentNode.childNodes[i + 1] ?? null) : null;
  }
  get value(): string {
    if (this.tagName === "SELECT") {
      const opt = this.options.find((o) => o.selected);
      if (opt) return opt.getAttribute("value") ?? opt._value ?? "";
    }
    return this._value;
  }
  set value(v: string) {
    this._value = String(v);
  }
  get defaultValue(): string {
    return this._value;
  }
  set defaultValue(v: string) {
    this._value = String(v);
  }
  get selected(): boolean {
    return this._selected;
  }
  set selected(v: boolean) {
    this._selected = Boolean(v);
  }
  get options(): FakeDomNode[] {
    return this.queryAll((n) => n !== this && n.tagName === "OPTION");
  }
  get textContent(): string {
    if (this.nodeType === 3) return this.nodeValue;
    return this.childNodes.map((c) => c.textContent).join("");
  }
  set textContent(v: string) {
    for (const c of this.childNodes) c.parentNode = null;
    if (v) {
      const text = new FakeDomNode(3, "#text");
      text.nodeValue = String(v);
      text.parentNode = this;
      this.childNodes = [text];
    } else {
      this.childNodes = [];
    }
  }
  appendChild(child: FakeDomNode) {
    if (child.parentNode) child.parentNode.removeChild(child);
    child.parentNode = this;
    this.childNodes.push(child);
    return child;
  }
  insertBefore(child: FakeDomNode, ref: FakeDomNode | null) {
    if (!ref) return this.appendChild(child);
    if (child.parentNode) child.parentNode.removeChild(child);
    const idx = this.childNodes.indexOf(ref);
    child.parentNode = this;
    if (idx === -1) this.childNodes.push(child);
    else this.childNodes.splice(idx, 0, child);
    return child;
  }
  removeChild(child: FakeDomNode) {
    const idx = this.childNodes.indexOf(child);
    if (idx >= 0) {
      this.childNodes.splice(idx, 1);
      child.parentNode = null;
    }
    return child;
  }
  setAttribute(k: string, v: string) {
    this.attributes.set(k, String(v));
    if (k === "value") this._value = String(v);
    if (k === "disabled") this.disabled = true;
  }
  removeAttribute(k: string) {
    this.attributes.delete(k);
    if (k === "disabled") this.disabled = false;
  }
  getAttribute(k: string) {
    return this.attributes.get(k) ?? null;
  }
  addEventListener(type: string, fn: (ev: unknown) => void) {
    if (!this.listeners.has(type)) this.listeners.set(type, new Set());
    this.listeners.get(type)!.add(fn);
  }
  removeEventListener(type: string, fn: (ev: unknown) => void) {
    this.listeners.get(type)?.delete(fn);
  }
  querySelector(): FakeDomNode | null {
    return null;
  }
  querySelectorAll(): FakeDomNode[] {
    return [];
  }
  queryAll(predicate: (n: FakeDomNode) => boolean): FakeDomNode[] {
    const out: FakeDomNode[] = [];
    const visit = (node: FakeDomNode) => {
      if (node.nodeType === 1 && predicate(node)) out.push(node);
      for (const child of node.childNodes) visit(child);
    };
    visit(this);
    return out;
  }
}

class FakeIFrameNode extends FakeDomNode {}

export function withFakeDom<T>(
  fn: (container: FakeDomNode) => Promise<T> | T,
): Promise<T> {
  const doc = new FakeDomNode(9, "#document") as FakeDomNode & {
    documentElement: FakeDomNode;
    body: FakeDomNode;
    activeElement: FakeDomNode;
    defaultView: unknown;
  };
  doc.documentElement = new FakeDomNode(1, "html");
  doc.body = new FakeDomNode(1, "body");
  doc.activeElement = doc.body;
  (doc as unknown as Record<string, unknown>).createElement = (tag: string) =>
    new FakeDomNode(1, tag);
  (doc as unknown as Record<string, unknown>).createElementNS = (
    _ns: string,
    tag: string,
  ) => new FakeDomNode(1, tag);
  (doc as unknown as Record<string, unknown>).createTextNode = (
    text: string,
  ) => {
    const n = new FakeDomNode(3, "#text");
    n.nodeValue = String(text);
    return n;
  };
  (doc as unknown as Record<string, unknown>).createComment = (
    text: string,
  ) => {
    const n = new FakeDomNode(8, "#comment");
    n.nodeValue = String(text);
    return n;
  };
  const makeStorage = () => {
    const store = new Map<string, string>();
    return {
      getItem: (k: string) => store.get(k) ?? null,
      setItem: (k: string, v: string) => {
        store.set(k, v);
      },
      removeItem: (k: string) => {
        store.delete(k);
      },
      clear: () => store.clear(),
    } as Storage;
  };
  const localStore = makeStorage();
  const sessionStore = makeStorage();
  localStore.setItem("opendirector.locale", "zh-CN");
  const activeTimers = new Set<ReturnType<typeof setTimeout>>();
  const win = {
    setTimeout: ((cb: (...args: unknown[]) => void, ms?: number) => {
      const id = setTimeout(() => {
        activeTimers.delete(id);
        cb();
      }, ms);
      activeTimers.add(id);
      return id;
    }) as typeof setTimeout,
    clearTimeout: ((id: ReturnType<typeof setTimeout>) => {
      activeTimers.delete(id);
      clearTimeout(id);
    }) as typeof clearTimeout,
    event: undefined,
    addEventListener: () => {},
    removeEventListener: () => {},
    navigator: { language: "zh-CN" },
    localStorage: localStore,
    sessionStorage: sessionStore,
    HTMLIFrameElement: FakeIFrameNode,
    HTMLElement: FakeDomNode,
    Node: FakeDomNode,
    document: doc,
    location: pathToFileURL("/").href,
  };
  doc.defaultView = win;
  const globals = {
    document: doc,
    window: win,
    localStorage: localStore,
    sessionStorage: sessionStore,
    HTMLIFrameElement: FakeIFrameNode,
    HTMLElement: FakeDomNode,
    IS_REACT_ACT_ENVIRONMENT: true,
  };
  const previous = new Map(
    Object.keys(globals).map((key) => [
      key,
      Object.getOwnPropertyDescriptor(globalThis, key),
    ]),
  );
  Object.assign(globalThis, globals);
  const container = new FakeDomNode(1, "div");
  doc.body.appendChild(container);

  return Promise.resolve()
    .then(() => fn(container))
    .finally(async () => {
      for (const id of activeTimers) clearTimeout(id);
      activeTimers.clear();
      await new Promise((r) => setTimeout(r, 0));
      for (const [key, value] of previous) {
        if (value) Object.defineProperty(globalThis, key, value);
        else Reflect.deleteProperty(globalThis, key);
      }
    });
}

export function invokeReactProp(
  node: FakeDomNode,
  propName: string,
  event: unknown,
) {
  for (const [key, val] of Object.entries(node)) {
    if (key.startsWith("__reactProps$") && val && typeof val === "object") {
      const handler = (val as Record<string, unknown>)[propName];
      if (typeof handler === "function") {
        return handler(event);
      }
    }
  }
  throw new Error(`React prop ${propName} not found on <${node.tagName}>`);
}
