import { defineConfig, type Plugin, type ProxyOptions } from "vite";
import react from "@vitejs/plugin-react";
import { build as esbuild } from "esbuild";

const MOTION_THREE_ASSET_PATH = "assets/motion-templates/three.min.js";
let cachedThreeBundle: Promise<Uint8Array> | null = null;

function buildMotionThreeBundle(): Promise<Uint8Array> {
  if (!cachedThreeBundle) {
    cachedThreeBundle = esbuild({
      entryPoints: ["three"],
      bundle: true,
      minify: true,
      format: "iife",
      globalName: "THREE",
      platform: "browser",
      target: "es2020",
      legalComments: "inline",
      write: false,
    }).then((result) => {
      const file = result.outputFiles?.[0];
      if (!file) throw new Error("Failed to bundle Three.js for Motion Studio templates");
      return file.contents;
    });
  }
  return cachedThreeBundle;
}

function motionThreeBundlePlugin(): Plugin {
  const serveBundle = (
    req: { url?: string },
    res: { statusCode: number; setHeader: (k: string, v: string) => void; end: (b: Buffer) => void },
    next: (err?: unknown) => void,
  ) => {
    const pathname = (req.url ?? "").split("?", 1)[0];
    if (pathname.startsWith("/fonts/")) {
      res.setHeader("Access-Control-Allow-Origin", "*");
      next();
      return;
    }
    if (pathname !== `/${MOTION_THREE_ASSET_PATH}`) {
      next();
      return;
    }
    buildMotionThreeBundle()
      .then((bytes) => {
        res.statusCode = 200;
        res.setHeader("Content-Type", "application/javascript; charset=utf-8");
        res.setHeader("Cache-Control", "public, max-age=3600");
        res.end(Buffer.from(bytes));
      })
      .catch(next);
  };

  return {
    name: "opendirector-motion-three-bundle",
    configureServer(server) {
      server.middlewares.use(serveBundle);
    },
    configurePreviewServer(server) {
      server.middlewares.use(serveBundle);
    },
    async generateBundle() {
      const bytes = await buildMotionThreeBundle();
      this.emitFile({
        type: "asset",
        fileName: MOTION_THREE_ASSET_PATH,
        source: bytes,
      });
    },
  };
}

// The local API serves projects, model settings and generation tasks.
const api: Record<string, ProxyOptions> = {
  "/api": {
    target: process.env.OPENDIRECTOR_API_URL ?? "http://127.0.0.1:8000",
    changeOrigin: true,
    configure(proxy) {
      proxy.on("proxyReq", (upstream, _request, response) => {
        // Forward browser cancellation too: transient SAM previews should stop
        // inference when their editor closes, including behind the dev proxy.
        response.on("close", () => {
          if (!response.writableEnded) upstream.destroy();
        });
      });
    },
  },
};

// Machine-local toolchains and project data are not frontend source files.
const ignoredDirectories = [
  "**/.toolchain/**",
  "**/.venv/**",
  "**/projects/**",
  "**/.opendirector/**",
];

export default defineConfig({
  plugins: [react(), motionThreeBundlePlugin()],
  server: {
    host: "127.0.0.1",
    port: 5173,
    proxy: api,
    watch: { ignored: ignoredDirectories },
  },
  preview: { host: "127.0.0.1", proxy: api },
});
