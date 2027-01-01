/** Quit and explicit-restart coordination without importing Electron. */
export const RESTART_RESULTS = Object.freeze({
  RESTARTED: 'restarted',
  CANCELLED: 'cancelled',
  FAILED: 'failed',
});

export function createQuitController({
  app,
  dialog,
  getHost,
  getMigration,
  destroyMainWindow,
  text,
  isExporting,
  isQuitting,
  setQuitting,
  isTrusted,
  onError = () => {},
}) {
  let quitPending = false;
  let restartPending = false;
  let pendingRestart = null;

  function settle(result) {
    const pending = pendingRestart;
    pendingRestart = null;
    pending?.resolve(result);
  }

  async function restart(event) {
    if (!isTrusted(event) || isQuitting()) return RESTART_RESULTS.FAILED;
    if (pendingRestart) return pendingRestart.promise;
    if (quitPending) return RESTART_RESULTS.FAILED;
    let resolve;
    const promise = new Promise(value => { resolve = value; });
    pendingRestart = { promise, resolve };
    restartPending = true;
    try {
      app.quit();
    } catch (error) {
      onError(error);
      restartPending = false;
      settle(RESTART_RESULTS.FAILED);
    }
    return promise;
  }

  function beforeQuit(event) {
    if (isQuitting()) return Promise.resolve();
    event.preventDefault();
    if (quitPending) return Promise.resolve();
    quitPending = true;
    return (async () => {
      let cancelled = false;
      try {
        const host = getHost();
        const state = await host?.inspect();
        if (isExporting() || state === null || state && (state.agents || state.generations || state.tools || state.imports)) {
          const { response } = await dialog.showMessageBox({
            type: 'warning', message: text().running,
            ...(state?.imports ? { detail: text().unfinishedImports } : {}),
            buttons: [text().cancel, text().quit], defaultId: 0, cancelId: 0,
          });
          if (response !== 1) {
            cancelled = true;
            return;
          }
        }
        const restart = restartPending;
        restartPending = false;
        if (restart) {
          let stopped;
          try {
            stopped = await host?.stop();
          } catch (error) {
            onError(error);
            settle(RESTART_RESULTS.FAILED);
            return;
          }
          if (stopped === false) {
            onError(new Error('Host shutdown was not confirmed'));
            settle(RESTART_RESULTS.FAILED);
            return;
          }
          getMigration()?.destroy();
          try {
            app.relaunch();
          } catch (error) {
            onError(error);
            settle(RESTART_RESULTS.FAILED);
            return;
          }
          setQuitting(true);
          destroyMainWindow();
          app.quit();
          settle(RESTART_RESULTS.RESTARTED);
          return;
        }
        setQuitting(true);
        getMigration()?.destroy();
        destroyMainWindow();
        await host?.stop();
        app.quit();
      } catch (error) {
        onError(error);
      } finally {
        quitPending = false;
        if (restartPending) restartPending = false;
        if (pendingRestart) settle(cancelled ? RESTART_RESULTS.CANCELLED : RESTART_RESULTS.FAILED);
      }
    })();
  }

  return { restart, beforeQuit };
}
