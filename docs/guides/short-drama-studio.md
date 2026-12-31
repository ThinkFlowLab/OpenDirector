# Short Drama Studio

Open **Drama Studio** on the canvas toolbar in an editable project. Paste the script, drag a file from your computer into the script box, or choose **Upload File** to browse local files. Scene headings and one speaker per line make the source easier to check.

- **Rule-Based Fast Parse** uses a local parser. **AI Director Breakdown** sends the script to the selected text model. The provider may charge for that request.
- Choose **Break down script**. Review the assets and shots, then select **Place Draft Only** to save the drafts and references on the canvas. Open **Options** to switch between **Compact draft** (default for direct multi-reference video models without a required opening frame), **Full Drama Workbench Workflow** (default when image or opening-frame video models are configured), and **Text-Only Storyboard Nodes** (default when no image or video models are configured). Resolve any blocking issues first. Placement submits no media jobs.
- Check the asset list, speaker names, order of silent actions, and clip durations. The opening frame describes what is visible before the action. The shot describes the change. Appearance references and the final position or holder of a prop are separate.
- Review references on the canvas before generation. A connection describes an input. It does not prove that a file has been generated or approved. Reopen the project to inspect saved edits.

## Project API

Use the active project's creation API under `/api/creation/projects/{project_id}/storyboard`. Keep the source asset and the draft in the same project.

1. POST to `/draft` with a registered `assetId` and `parseMode` set to `rule` for local parsing. Passing `text` instead creates a text asset. Keep the returned `storyboard` object.
2. POST that object under `storyboard` to `/preview`. Choose `text_only` for text cards, `workbench_workflow` for anchor, opening-frame, and video generation drafts, or `progressive_workflow` for compact anchor and packed clip drafts. Inspect the checklist and the proposed operations.
3. After confirmation, POST the same plan and mode to `/place` with the preview's `version` as `confirmedVersion`. Preview again after changing the plan or project. Check the placement receipt before requesting any generation.

Before plan confirmation the assistant can only break down registered assets with explicit `parseMode: rule` (`--parse-mode rule` in Agent Shell). Pasted text and model-assisted breakdown require confirmation.

The assistant tools `storyboard_draft`, `storyboard_preview` and `storyboard_place` support all three preview and placement modes. A confirmed workbench or progressive placement saves the plan and returns a readback check. Reuse the same operation ID with the same input to recover the original receipt. The CLI exposes the corresponding `canvas storyboard-draft`, `canvas storyboard-preview` and `canvas storyboard-place` commands. Save the complete CLI preview with `--save` before placing it.
