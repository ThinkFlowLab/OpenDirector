/** GLB and image fixtures for Director Stage browser checks. */
import { Buffer } from "node:buffer";
import { deflateSync } from "node:zlib";

function baseDocument() {
  return {
    asset: { version: "2.0" },
    scene: 0,
    scenes: [{ nodes: [0] }],
    nodes: [{ mesh: 0 }],
    meshes: [
      {
        primitives: [
          {
            attributes: { POSITION: 0 },
            indices: 1,
          },
        ],
      },
    ],
    buffers: [{ byteLength: 42 }],
    bufferViews: [
      { buffer: 0, byteOffset: 0, byteLength: 36 },
      { buffer: 0, byteOffset: 36, byteLength: 6 },
    ],
    accessors: [
      {
        bufferView: 0,
        componentType: 5126,
        count: 3,
        type: "VEC3",
        min: [0, 0, 0],
        max: [1, 1, 0],
      },
      { bufferView: 1, componentType: 5123, count: 3, type: "SCALAR" },
    ],
  };
}

function baseBinary() {
  const binary = Buffer.alloc(44);
  binary.writeFloatLE(0, 0);
  binary.writeFloatLE(0, 4);
  binary.writeFloatLE(0, 8);
  binary.writeFloatLE(1, 12);
  binary.writeFloatLE(0, 16);
  binary.writeFloatLE(0, 20);
  binary.writeFloatLE(0, 24);
  binary.writeFloatLE(1, 28);
  binary.writeFloatLE(0, 32);
  binary.writeUInt16LE(0, 36);
  binary.writeUInt16LE(1, 38);
  binary.writeUInt16LE(2, 40);
  return binary;
}

const chunk = (type, data) => {
  const header = Buffer.alloc(8);
  header.writeUInt32LE(data.length, 0);
  header.writeUInt32LE(type, 4);
  return Buffer.concat([header, data]);
};

function glbOf(document, binary) {
  const json = Buffer.from(JSON.stringify(document));
  const jsonChunk = Buffer.concat([
    json,
    Buffer.alloc((4 - (json.length % 4)) % 4, 0x20),
  ]);
  const body = Buffer.concat([
    chunk(0x4e4f534a, jsonChunk),
    chunk(0x004e4942, binary),
  ]);
  const header = Buffer.alloc(12);
  header.writeUInt32LE(0x46546c67, 0);
  header.writeUInt32LE(2, 4);
  header.writeUInt32LE(12 + body.length, 8);
  return Buffer.concat([header, body]);
}

export function makeGlb(overrides = {}) {
  return glbOf({ ...baseDocument(), ...overrides }, baseBinary());
}

export function makePng(width, height, [red, green, blue]) {
  const row = Buffer.alloc(1 + width * 3);
  for (let x = 0; x < width; x += 1) row.set([red, green, blue], 1 + x * 3);
  const crc = (bytes) => {
    let value = 0xffffffff;
    for (const byte of bytes) {
      value ^= byte;
      for (let bit = 0; bit < 8; bit += 1)
        value = (value >>> 1) ^ (0xedb88320 & -(value & 1));
    }
    return (value ^ 0xffffffff) >>> 0;
  };
  const section = (type, data) => {
    const head = Buffer.alloc(4);
    head.writeUInt32BE(data.length);
    const body = Buffer.concat([Buffer.from(type, "latin1"), data]);
    const tail = Buffer.alloc(4);
    tail.writeUInt32BE(crc(body));
    return Buffer.concat([head, body, tail]);
  };
  const header = Buffer.alloc(13);
  header.writeUInt32BE(width, 0);
  header.writeUInt32BE(height, 4);
  // Eight bits to a channel, three channels, no interlace.
  header[8] = 8;
  header[9] = 2;
  return Buffer.concat([
    Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]),
    section("IHDR", header),
    section(
      "IDAT",
      deflateSync(Buffer.concat(Array.from({ length: height }, () => row))),
    ),
    section("IEND", Buffer.alloc(0)),
  ]);
}

export function observeStageRender(page) {
  return page.evaluateHandle(() => {
    const state = { result: false };
    const root = document.querySelector(".cw-stage-console");
    const observer = new MutationObserver(() => {
      const progress = root.querySelector(".cw-render-status progress");
      if (!progress) return;
      observer.disconnect();
      const cancel = progress.parentElement.querySelector("button");
      const tab = new KeyboardEvent("keydown", { key: "Tab", bubbles: true, cancelable: true });
      cancel.dispatchEvent(tab);
      state.result = root.querySelector(".cw-stage-panels").inert &&
        cancel === document.activeElement && !cancel.disabled && tab.defaultPrevented;
    });
    observer.observe(root, { childList: true, subtree: true });
    return state;
  });
}
