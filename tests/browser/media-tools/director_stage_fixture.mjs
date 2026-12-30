import { execFileSync } from "node:child_process";
import { Buffer } from "node:buffer";
import { fileURLToPath } from "node:url";
import { writeFileSync } from "node:fs";
import { deflateSync } from "node:zlib";

export function makeSubjectStageFile({
  cameraName = "Camera 1",
  subjectName = "Subject",
  position = { x: 0, y: 0, z: 0 },
  rotation = { x: 0, y: 0, z: 0 },
  scale = { x: 1, y: 1, z: 1 },
} = {}) {
  const stage = {
    format: "opendirector-local-stage",
    version: 2,
    background: "#151923",
    grid: true,
    duration: 6,
    fps: 30,
    aspectRatio: "16:9",
    activeCameraId: "camera-1",
    cameraSource: "camera",
    shots: [],
    cameras: [
      {
        id: "camera-1",
        name: cameraName,
        pose: {
          position: { x: 5, y: 3.5, z: 7 },
          target: { x: 0, y: 1, z: 0 },
          fov: 45,
        },
        keyframes: [],
      },
    ],
    objects: [
      {
        id: "seed-subject",
        kind: "person",
        name: subjectName,
        color: "#a09af9",
        position,
        rotation,
        scale,
        visible: true,
        locked: false,
        opacity: 1,
        keyframes: [],
        motionClips: [],
      },
    ],
  };
  return {
    name: "seed.stage.json",
    mimeType: "application/json",
    buffer: Buffer.from(JSON.stringify(stage)),
  };
}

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

export function makeCorruptGlb() {
  const json = Buffer.from("not json at all");
  const jsonChunk = Buffer.concat([
    json,
    Buffer.alloc((4 - (json.length % 4)) % 4, 0x20),
  ]);
  const body = chunk(0x4e4f534a, jsonChunk);
  const header = Buffer.alloc(12);
  header.writeUInt32LE(0x46546c67, 0);
  header.writeUInt32LE(2, 4);
  header.writeUInt32LE(12 + body.length, 8);
  return Buffer.concat([header, body]);
}

export function makeAnimatedGlb() {
  const base = baseDocument();
  const document = {
    ...base,
    buffers: [{ byteLength: 84 }],
    bufferViews: [
      ...base.bufferViews,
      { buffer: 0, byteOffset: 44, byteLength: 8 },
      { buffer: 0, byteOffset: 52, byteLength: 32 },
    ],
    accessors: [
      ...base.accessors,
      {
        bufferView: 2,
        componentType: 5126,
        count: 2,
        type: "SCALAR",
        min: [0],
        max: [1],
      },
      { bufferView: 3, componentType: 5126, count: 2, type: "VEC4" },
    ],
    animations: [
      {
        name: "Walk",
        channels: [{ sampler: 0, target: { node: 0, path: "rotation" } }],
        samplers: [{ input: 2, output: 3, interpolation: "LINEAR" }],
      },
    ],
  };
  const binary = Buffer.alloc(84);
  baseBinary().copy(binary, 0);
  binary.writeFloatLE(0, 44);
  binary.writeFloatLE(1, 48);
  const half = Math.SQRT1_2;
  binary.writeFloatLE(0, 52);
  binary.writeFloatLE(0, 56);
  binary.writeFloatLE(0, 60);
  binary.writeFloatLE(1, 64);
  binary.writeFloatLE(0, 68);
  binary.writeFloatLE(0, 72);
  binary.writeFloatLE(half, 76);
  binary.writeFloatLE(half, 80);
  return glbOf(document, binary);
}

export function makePanelGlb(size = 3, colour = [0.8, 0.05, 0.05]) {
  const half = size / 2;
  const positions = [-half, -half, 0, half, -half, 0, half, half, 0, -half, half, 0];
  const [positionsAt, normalsAt, indicesAt] = [0, 48, 96];
  const binary = Buffer.alloc(indicesAt + 12);
  positions.forEach((value, index) => binary.writeFloatLE(value, positionsAt + index * 4));
  for (let vertex = 0; vertex < 4; vertex += 1)
    binary.writeFloatLE(1, normalsAt + vertex * 12 + 8);
  [0, 1, 2, 0, 2, 3].forEach((vertex, index) =>
    binary.writeUInt16LE(vertex, indicesAt + index * 2),
  );
  return glbOf(
    {
      ...baseDocument(),
      buffers: [{ byteLength: binary.length }],
      bufferViews: [
        { buffer: 0, byteOffset: positionsAt, byteLength: 48, target: 34962 },
        { buffer: 0, byteOffset: normalsAt, byteLength: 48, target: 34962 },
        { buffer: 0, byteOffset: indicesAt, byteLength: 12, target: 34963 },
      ],
      accessors: [
        {
          bufferView: 0,
          componentType: 5126,
          count: 4,
          type: "VEC3",
          min: [-half, -half, 0],
          max: [half, half, 0],
        },
        { bufferView: 1, componentType: 5126, count: 4, type: "VEC3" },
        { bufferView: 2, componentType: 5123, count: 6, type: "SCALAR" },
      ],
      materials: [
        {
          pbrMetallicRoughness: {
            baseColorFactor: [...colour, 1],
            metallicFactor: 0,
            roughnessFactor: 1,
          },
          doubleSided: true,
        },
      ],
      meshes: [
        {
          primitives: [
            { attributes: { POSITION: 0, NORMAL: 1 }, indices: 2, material: 0 },
          ],
        },
      ],
    },
    binary,
  );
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

export function probeMp4(path) {
  const probe = JSON.parse(execFileSync("ffprobe", [
    "-v", "error", "-count_frames", "-show_streams", "-show_format",
    "-of", "json", path,
  ]));
  const pixels = execFileSync("ffmpeg", [
    "-v", "error", "-i", path, "-vf", "scale=1:1",
    "-fps_mode", "passthrough", "-pix_fmt", "rgb24", "-f", "rawvideo", "-",
  ]);
  return {
    duration: Number(probe.format.duration),
    stream: probe.streams[0],
    colors: Array.from({ length: pixels.length / 3 }, (_, index) =>
      [...pixels.subarray(index * 3, index * 3 + 3)]),
  };
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  const destination = process.argv[2];
  if (!destination) throw new Error("Usage: node director_stage_fixture.mjs <path> [--animated]");
  writeFileSync(
    destination,
    process.argv.includes("--animated") ? makeAnimatedGlb() : makeGlb(),
  );
  console.log(destination);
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
