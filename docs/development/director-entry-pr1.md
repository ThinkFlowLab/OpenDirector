# Local director entry acceptance

Scope: a blank canvas can create, name and move independent director cards, open them by double-click, and return to the canvas. Canvas navigation and card layout use the existing canvas commands. Each card binds to a stable `editor_document` ID; its 3D object coordinates belong to that director document. The server's local project directory is authoritative. No second project is stored in IndexedDB.

New director entries open a full-screen static workspace, empty with a ground grid, world axes and editor orbit controls. The asset panel includes an original procedural mannequin and two primitives; thumbnails render the actual local geometry. The object tree and inspector share selection with the viewport. Translate, rotate and scale handles commit through the existing director document edit path; Escape cancels a drag. The floating preview uses the output camera independently of editor navigation. The dynamic tab exposes the existing timeline. Existing sample stages keep their initial person. Add-subject labels use the active language. Orbit, pan and zoom are navigation; they do not write an output-camera key. Use **Use view as output camera** for an explicit undoable camera edit, and **Show output camera** to inspect it. Camera still capture restores the previous editor view and omits the editor axes. Returning without applying discards editor drafts; **Apply edits** returns only after the server acknowledges the save. Rejected saves retain the draft for an explicit retry.

## Reproduce

Use the isolated API in `tests/browser/creation_server.py` and Vite as described in [Validation](validation.md). Set `CREATION_WEB_URL`, `PLAYWRIGHT_MODULE` and `CHROMIUM_PATH` when they differ from the browser harness defaults. The script records video, so Playwright's ffmpeg must be installed. Each run creates a private directory with `mkdtemp` under the system temporary directory and prints its path. To collect artifacts, set `DIRECTOR_ENTRY_ARTIFACTS` to an explicit export directory; after closing the browser, the run copies its artifacts into a uniquely named child there. Parallel runs keep separate output names.

```sh
node tests/browser/director_entry.mjs
node --test tests/canvasStage.test.ts tests/canvasDomains.test.ts tests/creationProjection.test.ts tests/creationEditorSession.test.ts
python -m pytest tests/test_creation_canvas_service.py tests/test_creation_reference_editor.py tests/test_creation_history_service.py -q
npm test
npm run build
npm run check:i18n
npm run check:browser-locale
npm run check:browser-manifest
```

## Local evidence

Tested on macOS arm64, Node 26.10.0 and local Google Chrome, using isolated temporary project directories and no provider calls. The implementation was based on `e13920f4b0ba3270ef37d0c39bdfced9ca683d44`. The PR body pins the final reviewed head.

The same browser script fails on the earlier `83b142f0` baseline: the creation toolbar has no enabled Director Stage button. The completed scenario creates two named cards, pans and zooms, moves a card, undoes/redoes once, double-clicks into each scene, adds a person, rejects one save, retries it, reloads and verifies exact saved positions, names, scene associations and person identity. Both locales use actual UI input and read back server objects. Orbit changes rendered pixels without creating a camera undo entry; explicit camera adoption creates one reversible entry.

- [English workflow](../../feature-assets/director-entry/workflow-en-US.mp4), [Chinese workflow](../../feature-assets/director-entry/workflow-zh-CN.mp4)
- [English canvas](../../feature-assets/director-entry/canvas-en-US.png), [Chinese stage](../../feature-assets/director-entry/stage-zh-CN.png)
- [Same-size static workspace](../../feature-assets/director-entry/visual-final.png) and [reference comparison](../../feature-assets/director-entry/comparison.jpg)
- [Saved project identities](../../feature-assets/director-entry/results.json)

This acceptance covers the first entry/canvas milestone. It does not establish new trajectory, rigging, Agent orchestration, cloud generation or movie-export capabilities. The repository's existing stage features remain available; those later milestones require their own acceptance projects. Firefox, Safari, installed desktop packaging, process-crash recovery and remote CI are outside this local run.
