export const cameraMoves = {
  "cameraMove.geometryFit": "Fit scene",
  "cameraMove.geometryStale": "The draft is invalid. The pictures retain the last valid scene; use the controls to correct the draft before previewing or applying.",
  "cameraMove.geometryControls": "Draft camera geometry",
  "cameraMove.geometryEndpoint": "Draft geometry endpoint",
  "cameraMove.geometryCamera": "Move draft camera",
  "cameraMove.geometryTarget": "Move draft target",
  "cameraMove.geometryHint": "Select camera or target, then drag a world X/Y/Z arrow. Focus the view and use Left/Right for X, Up/Down for Y, Page Up/Down for Z (0.1 m; Shift: 0.01 m). Edits return to the movement start and stay temporary until Apply. Numeric fields edit the same endpoints.",

  "cameraMove.unit.m": "m",
  "cameraMove.unit.deg": "°",
  "cameraMove.parameterRange": "Allowed range: {min}–{max} {unit}.",
  "cameraMove.reviewClearsAlignment": "Review uses saved animation and clears pending neighbor alignments; explicitly align any remaining joins after replacement.",
  "cameraMove.seams": "Discontinuous camera joins",
  "cameraMove.alignDisclosure": "Alignment changes only the selected recipe’s owned starting composition, roll baseline up or dolly anchor/FOV. Apply validates all joins and saves all explicitly selected recipes together as one undoable edit. Neighbors and manual curves remain unchanged unless selected here.",
  "cameraMove.seamDetail": "{clip} · {time} s · {channel}: stored {actual}; required {expected} (tolerance 0.000001 per component).",
  "cameraMove.align": "Align {clip} to preceding pose",
  "cameraMove.transitionGuidance": "To keep both compositions, author a separate transition using editable camera keys. Remove the conflicting recipe or convert it to keys when conversion is available, then connect the endpoints deliberately. Moving or stretching alone never recaptures composition.",
  "cameraMove.alignedNeighbors": "Also applying explicitly aligned recipes: {clips}. Recheck every join before Apply.",
  "cameraMove.dolly-zoom": "Dolly zoom",
  "cameraMove.anchor": "Fixed framing anchor ({unit})",
  "cameraMove.dollyHint":
    "Owns position, target and vertical FOV. The fixed world anchor is the optical-axis starting target; changing the anchor also changes that target. Positive distance moves toward it, negative away. Coupled FOV preserves the apparent scale of the anchor plane; other depths change perspective. This is a fixed point, not subject tracking. Up and static roll remain independent.",
  "cameraMove.dollyRange":
    "Signed distance: {min} to −{minMagnitude} {unit} or {minMagnitude} to {max} {unit}. The full path must stay in front of the anchor, keep sufficient numeric separation and noncollinear up, and retain 1–179° vertical FOV. Duration and easing control both translation and lens together.",
  "cameraMove.coupledLens":
    "Coupled vertical FOV: {start}° → {end}° (stored focalLength values are degrees).",

  "cameraMove.roll": "Roll",
  "cameraMove.rollHint":
    "Owns up only. Angle {min}–{max}{unit} rotates captured up about the effective backward view axis; positive matches static roll. Static rig roll is applied afterward: 30° dynamic + 15° static = 45° with horizontal view. Position, target and lens stay independent. Duration and easing set progress. Zero/collinear or unproven view/up paths reject, including endpoint holds; simplify independent animation if needed.",
  "cameraMove.pan-left": "Pan left",
  "cameraMove.pan-right": "Pan right",
  "cameraMove.tilt": "Tilt",
  "cameraMove.angle": "Viewing angle ({unit})",
  "cameraMove.tiltDirection": "Tilt direction",
  "cameraMove.up": "Up",
  "cameraMove.down": "Down",
  "cameraMove.angularHint":
    "Owns target only. Pan left/right turns around world Y relative to the opening sightline; tilt turns up/down about its captured horizontal right axis. Position and lens remain independent: position edits translate the rotated target offset too. No subject tracking.",
  "cameraMove.angularUp":
    "The full rotation must avoid zero or collinear up/view vectors. Animated up is checked conservatively using its key-value cone; adjust up keys or the opening target if rejected.",

  "cameraMove.orientationHint":
    "Static up vectors are checked over the full sweep. Animated up is admitted conservatively: keep a common vertical sign and enough vertical component relative to the viewing elevation. Zero, collinear or unproven orientation paths reject; adjust the up channel or starting target.",
  "cameraMove.spiral-rise": "Spiral rise",
  "cameraMove.height": "Height change ({unit})",
  "cameraMove.spiralHint":
    "Spiral rise rotates and raises both camera and captured target equally along world Y. The world center stays fixed. No subject tracking.",

  "cameraMove.orbitDirection": "Orbit direction",
  "cameraMove.orbit": "Orbit",
  "cameraMove.half-arc": "Half arc",
  "cameraMove.center": "Fixed world center ({unit})",
  "cameraMove.clockwise": "Clockwise",
  "cameraMove.counterclockwise": "Counterclockwise",
  "cameraMove.sweep": "Sweep ({unit})",
  "cameraMove.orbitHint":
    "Rotate camera and starting target together around world Y. The center is captured once; changing the target does not change it. Clockwise moves +Z toward +X viewed from +Y. An offset target keeps its opening composition; lens and up remain independent.",

  "cameraMove.lateral": "Lateral",
  "cameraMove.rise": "Rise",
  "cameraMove.descend": "Descend",
  "cameraMove.viewingPolicy": "Viewing policy",
  "cameraMove.fixed-target": "Fixed world target",
  "cameraMove.parallel-sightline": "Parallel sightline",
  "cameraMove.direction": "Lateral direction",
  "cameraMove.left": "Left",
  "cameraMove.right": "Right",
  "cameraMove.translationHint":
    "Lateral movement follows the opening horizontal sightline’s right or left; rise and descend follow world Y. Fixed target holds the captured world point. Parallel sightline translates camera and target equally. Both own position and target; lens and up remain independent.",
  "cameraMove.amplitude": "Travel distance shortcuts",

  "cameraMove.push-in": "Push in",
  "cameraMove.pull-out": "Pull out",
  "cameraMove.title": "Camera movement",
  "cameraMove.choose": "Choose destination camera",
  "cameraMove.target": "Destination camera",
  "cameraMove.distance": "Travel distance ({unit})",
  "cameraMove.start": "Start (s)",
  "cameraMove.duration": "Duration (s)",
  "cameraMove.preview": "Temporary preview",
  "cameraMove.apply": "Apply movement",
  "cameraMove.cancel": "Cancel",
  "cameraMove.edit": "Edit movement",
  "cameraMove.convert": "Convert saved movement to keyframes",
  "cameraMove.convertDisclosure": "Converts the saved movement, including its owned-channel holds, to ordinary editable keys. Unsaved recipe changes are excluded. Undo restores the original movement.",
  "cameraMove.appliedDraftRetained": "Operation applied to the project; your local draft was retained. Download its stage JSON before closing. Closing discards this local draft; reopen the Director Stage to inspect the confirmed project.",
  "cameraMove.downloadDraft": "Download retained draft JSON",
  "cameraMove.inspectConfirmed": "Close to inspect confirmed project",
  "cameraMove.converted": "Movement converted; its ordinary channel keys are now editable.",
  "cameraMove.delete": "Delete movement",
  "cameraMove.easing": "Easing",
  "cameraMove.linear": "Linear",
  "cameraMove.ease": "Ease in/out",
  "cameraMove.resample": "Resample starting composition",
  "cameraMove.resampleHint":
    "Changing start time retains the starting composition; resampling replaces composition adjustments.",
  "cameraMove.scene": "Scene and movement path",
  "cameraMove.camera": "Destination camera view",
  "cameraMove.play": "Play preview",
  "cameraMove.pause": "Pause preview",
  "cameraMove.time": "Preview time (s)",
  "cameraMove.unsupported":
    "Unsupported movement identity, preset or algorithm version; the original project is preserved.",
  "cameraMove.timing":
    "Use finite nonnegative seconds, at least one frame, within the main timeline.",
  "cameraMove.overlap": "Camera moves on the same camera cannot overlap.",
  "cameraMove.geometry":
    "Dolly zoom requires an optical-axis fixed anchor, signed distance, separated full path and 1–179° coupled FOV. Use valid movement parameters and keep camera and target separated. Orbit needs a fixed center, nonzero horizontal radius, direction and valid sweep. Spiral rise needs positive height. Pan/tilt needs a valid angle, direction and nonvertical sightline. Every movement requires a safe nonzero, noncollinear up/view path; Roll requires −180–180° and captured nonzero up. The independent view path, including endpoint hold, must be provably safe; simplify position/target animation if needed.",
  "cameraMove.animation":
    "Preset-controlled channel animation conflicts, including spanning interpolation and endpoint hold. Adjust the movement range, or review and explicitly approve replacement of the disclosed animation; uncontrolled channels remain editable.",
  "cameraMove.seam":
    "A movement join or manual resumption anchor is discontinuous. Inspect its time and channel; explicitly align the selected recipe or author a separate keyframe transition.",
  "cameraMove.saved": "Movement applied",
  "cameraMove.name": "Movement name",
  "cameraMove.placement": "Camera placement",
  "cameraMove.position": "Starting position",
  "cameraMove.lookAt": "Starting target",
  "cameraMove.fov": "Starting field of view (deg)",
  "cameraMove.next": "Next",
  "cameraMove.back": "Back",
  "cameraMove.composition": "Starting composition",
  "cameraMove.path": "Movement path",
  "cameraMove.timingStep": "Timing and preview",
  "cameraMove.close": "Close movement preview",
  "cameraMove.steps": "Movement setup steps",
  "cameraMove.lensIndependent":
    "Existing lens animation remains independent; edit it in the camera lens channel.",
  "cameraMove.pickTarget": "Capture object position",
  "cameraMove.pickChoose": "Choose an object",
  "cameraMove.captureHint":
    "Captures the world position at {time} s. This is a fixed point, not continuous tracking.",
  "cameraMove.useCurrent": "Use main playhead time",
  "cameraMove.resampleReview": "Review composition replacement",
  "cameraMove.resampleBefore": "Replaces these draft values:",
  "cameraMove.resampleAfter": "With sampled camera values:",
  "cameraMove.confirmResample": "Replace composition",
  "cameraMove.keepComposition": "Keep composition",
  "cameraMove.baselineDisclosure":
    "Applying an edited first composition also changes this camera’s static framing before the movement. Existing animation is preserved; later movement joins must still match.",
  "cameraMove.interval":
    "{name}, {start}–{end} s. Drag to move; open for precise timing.",
  "cameraMove.leftTime": "Stretch start, keep end (s)",
  "cameraMove.rightTime": "Stretch end, keep start (s)",
  "cameraMove.snap": "Snap timing to current FPS",
  "cameraMove.stretchHint":
    "Moving preserves duration. Stretching either end maps the complete path to the new interval; other content stays in place.",
  "cameraMove.review": "Review existing animation",
  "cameraMove.reviewing": "Reviewing animation…",
  "cameraMove.reviewStale":
    "The draft or document changed. Review the impact again; your draft is preserved.",
  "cameraMove.impact":
    "Camera: {camera}. Reviewed revision: {version}. Channels: {channels}. Full affected range: {start}–{end} s.",
  "cameraMove.expansion":
    "Replacement expands to the original left bounding key and through the stage end. This preserves earlier curve samples exactly and includes the movement’s endpoint hold. It does not retime this move or Storyboard cuts.",
  "cameraMove.adjustRange": "Adjust movement range",
  "cameraMove.approveReplacement": "Replace animation in the disclosed range",
  "cameraMove.replacementUnavailable":
    "Replacement cannot preserve the remaining constraints. Adjust the range or resample the starting composition, then review again.",
  "cameraMove.channel.position": "Position",
  "cameraMove.channel.target": "Look-at target",
  "cameraMove.channel.up": "Up vector",
  "cameraMove.channel.focalLength": "Vertical field of view",
  "cameraMove.reason.interpolation":
    "Effective interpolation crosses or follows the proposed start, even when the clip contains no keys.",
  "cameraMove.reason.boundary_anchor":
    "The original left bounding key and its curve remain; replacement changes the disclosed suffix and records a new starting anchor.",
  "cameraMove.reason.endpoint_hold":
    "The movement holds its endpoint through the stage end and replaces later animation on these channels.",
  "cameraMove.reason.starting_composition":
    "An explicit opening-composition change also affects pre-roll, so the disclosed range begins at zero.",
  "cameraMove.reviewDraftHint":
    "Review uses saved animation. Apply includes other pending stage edits atomically; save pending camera or curve edits before reviewing if their impact basis differs.",
  "cameraMove.visibility.all": "Fully visible in Storyboard",
  "cameraMove.visibility.partial": "Partly visible in Storyboard",
  "cameraMove.visibility.never": "Never visible in Storyboard",
  "cameraMove.absoluteTimeHint": "Movement follows absolute stage time, including while another camera is selected. Cut edits do not retime it; pinned-camera output uses its own camera.",
} as const;
