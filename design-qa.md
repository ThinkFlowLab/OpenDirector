# Director entry visual QA

Source: `feature-assets/director-entry/reference-static.png` (user-supplied desktop screenshot, 3838×1976 physical pixels). Remove the 84 physical pixel browser title bar and normalize at density 2 to 1919×946 CSS pixels. Implementation: `feature-assets/director-entry/visual-final.png`, rendered in local Chrome at 1919×946, density 1. Both views show static preview with one selected mannequin and position (0.358,0,1.204).

Full-view comparison: `feature-assets/director-entry/comparison.jpg` (reference above, implementation below). The same input was inspected for the header, three-column proportions, asset panel, object/property panel, dominant viewport, ground grid, selection controls and floating camera preview. These regions are visible at full size, so a separate crop is unnecessary.

Iteration history: the initial modal had a small fixed-aspect viewport, purple lighting and long form panels (P1); it was replaced with a full-screen neutral workspace, independent editor/output views, asset thumbnails from real 3D geometry, object search, a scrollable inspector and working transform handles. The final browser screenshots and bilingual workflow recordings show the correction.

Accepted scope: the first milestone provides one original procedural mannequin and two primitives. The reference's additional character presets, imported asset cards, pose tools and conversational director controls are later work. The user accepted the recreation direction and will have a separate design pass establish the product's own visual style. Exact character topology and the full reference asset catalogue are intentional differences.

Functional checks: both locales complete card creation, rename, canvas pan/zoom, drag undo/redo, double-click entry, independent scenes, real X-handle movement, Escape cancellation, one undo per drag, asset filtering, explicit output-camera adoption/undo, rejected save/retry and reload with stable IDs. The output preview remains visually unchanged during editor orbit (mean channel difference threshold 0.2/255). Page-error collection was empty.

Findings: no remaining P0/P1/P2 differences within this accepted entry/static-preview scope. P3 follow-up: the planned product-specific visual styling and replacement of the single procedural mannequin with licensed production rigs in a later milestone. No Safari, Firefox or packaged desktop certification is claimed.

final result: passed
