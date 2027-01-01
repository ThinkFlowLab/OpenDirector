import { lazy, Suspense, useState } from "react";
import "./styles/base.css";
import { useT } from "./i18n/I18nProvider";

import { ProjectSession, replaceProjectLocation, useProjectSession } from "./features/home/projectSession";
import type { HomeEntry } from "./features/home/Home";

const Home = lazy(() => import("./features/home/Home"));
const CanvasWorkspace = lazy(() => import("./features/canvas/CanvasWorkspace"));

function LoadingScreen() {
  const t = useT();
  return (
    <div className="canvas-loading-screen" role="status">
      <span className="canvas-loading-message"><span className="canvas-loading-spinner" aria-hidden="true" />{t("app.loading")}</span>
    </div>
  );
}

export default function App({ home = false }: { home?: boolean }) {
  const [entry, setEntry] = useState<HomeEntry | "home" | undefined>(home ? "home" : undefined);
  const session = useProjectSession(() => {
    replaceProjectLocation("/?home");
    setEntry("home");
  });
  return (
    <Suspense fallback={<LoadingScreen />}>
      <ProjectSession.Provider value={session}>
        {entry === "home" ? <Home onEnter={setEntry} /> : <CanvasWorkspace entry={entry} />}
      </ProjectSession.Provider>
    </Suspense>
  );
}
