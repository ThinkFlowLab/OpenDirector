import assert from "node:assert/strict";
import test from "node:test";
import * as THREE from "three";
import { defaultTranslate } from "../../../apps/web/src/features/assistant/assistantTranslate.ts";
import { createDirectorStageViewState } from "../../../apps/web/src/features/media-tools/directorStageViewState.ts";
import {
  createLocalStage,
  sampleStageEditingViewport,
} from "../../../apps/web/src/features/media-tools/stageDocument.ts";
import { stageObjectDefaults } from "../../../apps/web/src/features/media-tools/stageObjectDefaults.ts";
import { projectStageEnvironment } from "../../../apps/web/src/features/media-tools/stageEnvironment.ts";
import { mountStageViewportRuntime } from "../../../apps/web/src/features/media-tools/stageViewportRuntime.ts";
import type {
  StageViewportRuntimeHost,
  StageViewportLiveInputs,
} from "../../../apps/web/src/features/media-tools/stageViewportRuntimeTypes.ts";

function fixture() {
  const calls: string[] = [];
  const doc = new EventTarget();
  class Element extends EventTarget {
    style: Record<string, string> = {};
    ownerDocument = doc;
    children: Element[] = [];
    parent: Element | null = null;
    className = "";
    textContent = "";
    type = "";
    width = 640;
    height = 360;
    offsetLeft = 10;
    offsetTop = 12;
    offsetWidth = 160;
    offsetHeight = 90;
    rect = { left: 0, top: 0, width: 640, height: 360 };
    append(...els: Element[]) {
      for (const el of els) {
        el.parent = this;
        this.children.push(el);
      }
    }
    remove() {
      calls.push(`remove:${this.className}`);
      if (this.parent)
        this.parent.children = this.parent.children.filter((x) => x !== this);
    }
    setAttribute() {}
    getRootNode() {
      return doc;
    }
    getBoundingClientRect() {
      return this.rect;
    }
    getContext() {
      return { drawImage: () => calls.push("copy"), clearRect() {} };
    }
    toDataURL() {
      return "data:image/png;base64,fixture";
    }
  }
  const win = new EventTarget() as EventTarget & { devicePixelRatio: number };
  win.devicePixelRatio = 1;
  const frames = new Map<number, FrameRequestCallback>();
  let next = 0;
  let resize: (() => void) | undefined;
  const globals = {
    window: win,
    document: Object.assign(doc, {
      createElement: () => new Element(),
      createElementNS: () => new Element(),
      activeElement: null,
    }),
    ResizeObserver: class {
      constructor(callback: () => void) {
        resize = callback;
      }
      observe() {
        calls.push("observe");
      }
      disconnect() {
        calls.push("disconnect");
      }
    },
    requestAnimationFrame: (callback: FrameRequestCallback) => {
      const id = ++next;
      frames.set(id, callback);
      return id;
    },
    cancelAnimationFrame: (id: number) => {
      calls.push("cancel");
      frames.delete(id);
    },
  };
  const previous = new Map<string, PropertyDescriptor | undefined>();
  for (const [key, value] of Object.entries(globals)) {
    previous.set(key, Object.getOwnPropertyDescriptor(globalThis, key));
    Object.defineProperty(globalThis, key, {
      configurable: true,
      writable: true,
      value,
    });
  }
  let ratio = 1;
  const size = new THREE.Vector2(640, 360);
  const viewport = new THREE.Vector4();
  const scissor = new THREE.Vector4();
  let scissorTest = false;
  const canvas = new Element();
  let onRender = () => {};
  const renderer = {
    domElement: canvas,
    shadowMap: {},
    setPixelRatio(value: number) {
      ratio = value;
    },
    getPixelRatio: () => ratio,
    setSize(w: number, h: number) {
      calls.push("size");
      size.set(w, h);
      canvas.width = w * ratio;
      canvas.height = h * ratio;
    },
    getSize: (out: THREE.Vector2) => out.copy(size),
    setViewport(...values: [THREE.Vector4] | [number, number, number, number]) {
      if (values[0] instanceof THREE.Vector4) viewport.copy(values[0]);
      else viewport.set(...(values as [number, number, number, number]));
    },
    getViewport: (out: THREE.Vector4) => out.copy(viewport),
    setScissor(...values: [THREE.Vector4] | [number, number, number, number]) {
      if (values[0] instanceof THREE.Vector4) scissor.copy(values[0]);
      else scissor.set(...(values as [number, number, number, number]));
    },
    getScissor: (out: THREE.Vector4) => out.copy(scissor),
    setScissorTest(value: boolean) {
      scissorTest = value;
    },
    getScissorTest: () => scissorTest,
    clearDepth() {
      calls.push("clearDepth");
    },
    render() {
      calls.push("render");
      onRender();
    },
    forceContextLoss() {
      calls.push("lose");
      canvas.dispatchEvent(new Event("webglcontextlost", { cancelable: true }));
    },
    dispose() {
      calls.push("dispose");
    },
  } as unknown as THREE.WebGLRenderer;
  const stage = createLocalStage();
  stage.objects.push({
    ...stageObjectDefaults(),
    id: "subject",
    kind: "box",
    name: "Subject",
    color: "#cccccc",
    position: { x: 2, y: 1, z: 3 },
  });
  let live: StageViewportLiveInputs = {
    movementPreviewOpen: false,
    selectedId: null,
    pendingPlacement: null,
    flags: createDirectorStageViewState(null, { kind: "storyboard" }).viewFlags,
    translate: defaultTranslate,
    renderProgress: null,
    cameraPreview: false,
    viewfinder: false,
    time: 0,
    previewStage: stage,
    editingSample: sampleStageEditingViewport(stage, { kind: "storyboard" }, 0),
    environment: projectStageEnvironment(stage),
    commands: { edit() {}, place() {}, placeCamera() {} },
  };
  const ref = <T>(current: T) => ({ current });
  const container = new Element();
  const host: StageViewportRuntimeHost = {
    surfaces: {
      mount: ref(container as unknown as HTMLDivElement),
      pipFrameRef: ref(null),
      actionBarRef: ref(null),
    },
    bindings: {
      active: ref(false),
      runtime: ref(null),
      exporting: ref(null),
      ownedAssetUrls: ref(new Set()),
      pendingCameraPresetRef: ref(null),
      liveFovRef: ref(null),
      storyboardThumbnail: ref(null),
      viewHudRef: ref(null),
    },
    readLive: () => live,
    draft: { stage, previewSource: { kind: "storyboard" } },
    editingSampleNow: () => live.editingSample,
    effects: {
      t: defaultTranslate,
      setError: () => calls.push("error"),
      setPlaying: () => calls.push("playing"),
      setReady: (value) => calls.push(`ready:${value}`),
      setSelected() {},
      selectCameraEndpoint() {},
    },
  };
  return {
    host,
    renderer,
    calls,
    frames,
    container,
    canvas,
    Element,
    win,
    get live() {
      return live;
    },
    set live(value) {
      live = value;
    },
    set onRender(callback: () => void) {
      onRender = callback;
    },
    resize: () => resize?.(),
    frame() {
      const [id, callback] = [...frames].at(-1)!;
      frames.delete(id);
      callback(0);
    },
    restore() {
      for (const [key, value] of previous) {
        if (value) Object.defineProperty(globalThis, key, value);
        else Reflect.deleteProperty(globalThis, key);
      }
    },
  };
}

test("mount publishes resources before the first draw and owns exactly one recurring frame", () => {
  const f = fixture();
  try {
    f.onRender = () => {
      assert.ok(f.host.bindings.runtime.current);
      assert.ok(f.host.bindings.viewHudRef.current);
      assert.equal(
        typeof f.host.bindings.storyboardThumbnail.current,
        "function",
      );
    };
    const stop = mountStageViewportRuntime(f.host, () => f.renderer)!;
    assert.equal(f.frames.size, 2);
    assert.equal(f.calls.at(-1), "ready:true");
    assert.equal(f.host.bindings.active.current, true);
    const count = f.calls.filter((x) => x === "render").length;
    f.live = { ...f.live, movementPreviewOpen: true };
    f.frame();
    assert.equal(f.calls.filter((x) => x === "render").length, count);
    assert.equal(f.frames.size, 2);
    stop();
    assert.equal(f.frames.size, 0);
    assert.equal(f.host.bindings.active.current, false);
    assert.ok(f.calls.indexOf("ready:false") < f.calls.indexOf("cancel"));
    assert.equal(f.host.bindings.runtime.current, null);
    assert.equal(f.host.bindings.storyboardThumbnail.current, null);
    assert.equal(f.host.bindings.viewHudRef.current, null);
    assert.equal(f.calls.includes("error"), false);
    assert.ok(f.calls.indexOf("disconnect") < f.calls.indexOf("lose"));
    assert.ok(f.calls.indexOf("lose") < f.calls.indexOf("dispose"));
  } finally {
    f.restore();
  }
});

test("later reads in the same draw see replaced live inputs and newly mounted PiP DOM", () => {
  const f = fixture();
  try {
    const stop = mountStageViewportRuntime(f.host, () => f.renderer)!;
    f.onRender = () => {
      f.host.surfaces.pipFrameRef.current =
        new f.Element() as unknown as HTMLDivElement;
      f.live = { ...f.live, cameraPreview: true };
    };
    f.frame();
    assert.ok(f.calls.includes("clearDepth"));
    assert.ok(f.calls.includes("copy"));
    stop();
  } finally {
    f.restore();
  }
});

test("resize reconciles rendered dimensions and skips unchanged boxes", () => {
  const f = fixture();
  try {
    const stop = mountStageViewportRuntime(f.host, () => f.renderer)!;
    const count = f.calls.filter((x) => x === "size").length;
    f.resize();
    assert.equal(f.calls.filter((x) => x === "size").length, count);
    f.container.rect.width = 800;
    f.resize();
    assert.equal(f.host.bindings.runtime.current!.camera.aspect, 800 / 360);
    assert.equal(f.calls.filter((x) => x === "size").length, count + 1);
    stop();
  } finally {
    f.restore();
  }
});

test("renderer retry preserves options and reports failure without ready publication", () => {
  const f = fixture();
  try {
    const options: THREE.WebGLRendererParameters[] = [];
    const debug = console.debug;
    console.debug = () => {};
    try {
      const stop = mountStageViewportRuntime(f.host, (value) => {
        options.push(value);
        if (options.length === 1) throw Error("first");
        return f.renderer;
      })!;
      assert.deepEqual(options, [
        { antialias: true, preserveDrawingBuffer: true },
        { antialias: false, preserveDrawingBuffer: true },
      ]);
      stop();
      const failedOptions: THREE.WebGLRendererParameters[] = [];
      f.calls.length = 0;
      assert.equal(
        mountStageViewportRuntime(f.host, (value) => {
          failedOptions.push(value);
          throw Error("both");
        }),
        undefined,
      );
      assert.equal(failedOptions.length, 2);
      assert.deepEqual(f.calls, ["error"]);
      assert.equal(f.host.bindings.runtime.current, null);
    } finally {
      console.debug = debug;
    }
  } finally {
    f.restore();
  }
});

test("thumbnail borrows the renderer, restores object pose, and adds no animation frame", () => {
  const f = fixture();
  try {
    const querySample = {
      ...f.live.editingSample,
      objects: f.live.editingSample.objects.map((value) => ({
        ...value,
        position: { x: 7, y: 4, z: 6 },
      })),
    };
    f.host.editingSampleNow = () => querySample;
    const stop = mountStageViewportRuntime(f.host, () => f.renderer)!;
    const current = f.host.bindings.runtime.current!;
    const object = new THREE.Group();
    object.userData.objectId = f.live.editingSample.objects[0].id;
    current.root.add(object);
    const drawnPoses: number[][] = [];
    f.onRender = () => drawnPoses.push(object.position.toArray());
    const before = f.frames.size;
    const camera = f.host.draft.stage.cameras[0].id;
    assert.equal(
      f.host.bindings.storyboardThumbnail.current!(camera, 0).kind,
      "image",
    );
    assert.equal(f.frames.size, before);
    assert.deepEqual(
      object.position.toArray(),
      Object.values(querySample.objects[0].position),
    );
    assert.deepEqual(drawnPoses.at(-1), [7, 4, 6]);
    current.translate.dragging = true;
    assert.deepEqual(f.host.bindings.storyboardThumbnail.current!(camera, 0), {
      kind: "wait",
    });
    current.translate.dragging = false;
    assert.deepEqual(
      f.host.bindings.storyboardThumbnail.current!("missing", 0),
      { kind: "failed" },
    );
    stop();
  } finally {
    f.restore();
  }
});

test("context loss pauses playback, while teardown aborts the current export and current URL set", () => {
  const f = fixture();
  const revoke = URL.revokeObjectURL;
  const urls: string[] = [];
  URL.revokeObjectURL = (url) => urls.push(url);
  try {
    const stop = mountStageViewportRuntime(f.host, () => f.renderer)!;
    f.canvas.dispatchEvent(new Event("webglcontextlost", { cancelable: true }));
    assert.ok(f.calls.includes("playing"));
    assert.ok(f.calls.includes("error"));
    const abort = new AbortController();
    f.host.bindings.exporting.current = abort;
    const owned = new Set(["blob:current"]);
    f.host.bindings.ownedAssetUrls.current = owned;
    const errors = f.calls.filter((x) => x === "error").length;
    stop();
    assert.equal(abort.signal.aborted, true);
    assert.deepEqual(urls, ["blob:current"]);
    assert.equal(owned.size, 0);
    assert.equal(f.calls.filter((x) => x === "error").length, errors);
  } finally {
    URL.revokeObjectURL = revoke;
    f.restore();
  }
});

test("missing mount sets active before returning without GPU construction", () => {
  const f = fixture();
  try {
    f.host.surfaces.mount.current = null;
    assert.equal(
      mountStageViewportRuntime(f.host, () => {
        throw Error("unexpected renderer");
      }),
      undefined,
    );
    assert.equal(f.host.bindings.active.current, true);
    assert.equal(f.host.bindings.runtime.current, null);
    assert.deepEqual(f.calls, []);
    assert.equal(f.frames.size, 0);
  } finally {
    f.restore();
  }
});

test("cleanup disposes pending assets from the current runtime binding", async () => {
  const f = fixture();
  try {
    const stop = mountStageViewportRuntime(f.host, () => f.renderer)!;
    const original = f.host.bindings.runtime.current!;
    let release!: (value: {
      scene: THREE.Object3D;
      animations: THREE.AnimationClip[];
    }) => void;
    const pending = new Promise<{
      scene: THREE.Object3D;
      animations: THREE.AnimationClip[];
    }>((resolve) => {
      release = resolve;
    });
    f.host.bindings.runtime.current = {
      ...original,
      assetCache: new Map([["replacement", pending]]),
    };
    const mesh = new THREE.Mesh(
      new THREE.BoxGeometry(),
      new THREE.MeshStandardMaterial(),
    );
    let geometryDisposed = false,
      materialDisposed = false;
    mesh.geometry.addEventListener("dispose", () => {
      geometryDisposed = true;
    });
    mesh.material.addEventListener("dispose", () => {
      materialDisposed = true;
    });
    stop();
    assert.equal(geometryDisposed, false);
    release({ scene: mesh, animations: [] });
    await pending;
    assert.equal(geometryDisposed, true);
    assert.equal(materialDisposed, true);
  } finally {
    f.restore();
  }
});
