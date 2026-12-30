# Director Stage camera-move presets

Proposed specification synthesized from the Director Stage design discussion.
This is a local design record, not an implementation or acceptance report.

## Problem Statement

Creators need to produce deliberate camera movement without manually authoring
every position, look-at target, orientation, field-of-view keyframe, and easing
curve. They need guidance for setting up a move, a temporary preview before
applying it, and a recognizable timeline interval whose duration remains easy
to adjust afterwards.

The existing Director Stage already exposes camera-placement presets,
independent camera channels, keyframe interpolation intervals, camera previews,
and a Storyboard camera-cut track. Adding another way to animate cameras
without defining its relationship to these capabilities would create ambiguous
ownership, overwritten keyframes, discontinuities, and inconsistent playback
or exports.

## Solution

Add parameterized camera-move clips to existing camera rigs. A guided workflow
captures the starting composition, configures the movement path, and sets its
timing. A temporary dual-view preview shows both the path in the scene and the
result through the selected camera before one explicit Apply operation saves
the clip.

Applied clips appear in a dedicated camera-move lane beneath their owning
camera. Creators can move a clip, stretch it using either endpoint, reopen its
parameters, delete it, or explicitly convert it to ordinary keyframes for free
editing. Camera-placement presets continue to create cameras, and Storyboard
blocks continue to determine which camera contributes to the output.

UI and Agent entry points operate on the same project document through shared
business operations. Preview, playback, thumbnails, conversion, and export
use consistent movement semantics.

## User Stories

1. As a creator, I want separate camera-placement and camera-move choices, so that I can distinguish creating a composition from animating an existing camera.
2. As a creator, I want camera moves to name their destination camera, so that changing a preview source cannot make me animate the wrong camera.
3. As a creator, I want to choose a camera when none is selected, so that applying a move never silently creates or guesses a destination camera.
4. As a creator, I want a guided setup with preserved input between steps, so that I can refine a movement without restarting.
5. As a creator, I want the starting composition initialized from the destination camera at the intended start time, so that the move begins from the relevant scene state.
6. As a creator, I want to adjust the draft camera position, look-at target, and field of view, so that I can establish the opening composition before animating it.
7. As a creator, I want to pick a scene object as a look-at aid, so that I can aim the camera without entering every coordinate.
8. As a creator, I want to know that picking an object captures its position at the selected time, so that I do not mistake a fixed target for continuous subject tracking.
9. As a creator, I want a deliberate choice before refreshing a starting pose after a time change, so that my carefully adjusted composition is preserved.
10. As a creator, I want push-in and pull-out presets with measurable distances, so that I can control how strongly the framing changes.
11. As a creator, I want lateral, upward, and downward moves with an explicit viewing policy, so that I can choose between a fixed look-at point and a translated sightline.
12. As a creator, I want orbit and half-arc moves with a center, direction, and angle, so that I can compose a predictable curved camera path.
13. As a creator, I want a spiral-rise move with independently understandable angular and height changes, so that I can combine elevation with an orbit.
14. As a creator, I want pan and tilt moves that keep the camera position fixed, so that I can animate its viewing direction deliberately.
15. As a creator, I want a dolly-zoom move that identifies the subject whose apparent size is maintained, so that the coupled translation and lens change has a clear purpose.
16. As a creator, I want a roll move with an explicit angle, so that I can animate the frame's inclination.
17. As a creator, I want preset-specific fields and visible physical units, so that an amplitude shortcut does not hide what the camera will actually do.
18. As a creator, I want a scene view showing the path and endpoints beside the camera view, so that I can judge both spatial movement and framing.
19. As a creator, I want the two preview views to share time and sample character animation, so that I can evaluate camera movement in the actual animated scene.
20. As a creator, I want local preview playback and scrubbing, so that I can inspect a draft without moving the main timeline playhead.
21. As a creator, I want cancelling preview to preserve project content and undo history, so that experimentation does not become an unintended edit.
22. As a creator, I want closing preview to restore my selection, playhead, focus, and Director View, so that I can continue where I was working.
23. As a creator, I want to enter a start time, use the current time, and set a duration and easing curve, so that I can place the move precisely.
24. As a creator, I want one Apply action to save the complete move, so that I never receive a partially applied camera setup.
25. As a creator, I want each applied move to appear as a named interval under its camera, so that its ownership and duration are visible.
26. As a creator, I want dragging a clip body to move the whole interval, so that I can change timing without changing the path or duration.
27. As a creator, I want dragging either endpoint to stretch the complete movement in time, so that shortening a clip speeds it up rather than cutting off its path.
28. As a creator, I want frame snapping and numeric timing controls, so that both direct manipulation and precise timing are available.
29. As a creator, I want a drag to remain temporary until release and support cancellation, so that an interrupted gesture does not save an accidental edit.
30. As a creator, I want a clear rejection when a clip exceeds the timeline or overlaps another move on its camera, so that editing one move does not silently displace others.
31. As a creator, I want to reopen an existing move's parameters, so that the preset remains useful after its first application.
32. As a creator, I want unaffected camera channels to remain editable, so that a position move does not prevent an independent lens edit.
33. As a creator, I want controlled channels to explain why direct edits are unavailable within a move, so that I understand which object owns the animation.
34. As a creator, I want existing-animation conflicts to identify their full affected range, so that replacement cannot silently change a curve outside the area I reviewed.
35. As a creator, I want to adjust the proposed range or explicitly replace conflicting animation, so that existing work stays under my control.
36. As a creator, I want to convert a move to ordinary editable keyframes, so that I can make adjustments the preset cannot express.
37. As a creator, I want conversion to preserve the visible path and allow undo, so that gaining editing freedom does not destroy the move I approved.
38. As a creator, I want adjacent movements checked for matching boundary poses, so that discontinuities are explained before I apply them.
39. As a creator, I want Storyboard cuts and camera-move timing to remain independent, so that changing an edit does not unexpectedly retime a camera's animation.
40. As a creator, I want a warning when only part of a move is visible in the Storyboard, so that I can distinguish the camera animation from the selected output.
41. As a creator, I want clips and their identities to survive saving, reopening, undo, and redo, so that movement remains editable across sessions.
42. As a creator, I want concurrent edits to preserve my draft and report conflicts, so that a background update cannot silently overwrite creative decisions.
43. As a creator, I want deleted cameras and shortened timelines to account for their movement clips, so that the project cannot retain dangling or out-of-range animation.
44. As a creator, I want preview and exported frames to show the same movement, so that inspecting the timeline predicts the delivered video.
45. As a Chinese- or English-speaking creator, I want translated controls, preset names, errors, and export feedback, so that the complete workflow is understandable in either language.
46. As a keyboard user, I want accessible clip selection, numeric editing, dialog navigation, and cancellation, so that accurate camera editing is possible without endpoint dragging.
47. As a creator, I want dragging and preview adjustments to respond promptly, so that evaluating camera movement does not interrupt editing.
48. As a creator delegating to an Agent, I want it to create and edit the same movement clips I can edit directly, so that I can continue its work in the Director Stage.
49. As an Agent, I want discoverable preset parameters, controlled channels, and rejection reasons, so that I can plan valid moves without simulating UI input.
50. As an Agent, I want stable operation identities and versioned receipts, so that retries cannot create duplicate moves or overwrite newer edits.

## Implementation Decisions

- **Vocabulary and boundaries.** A camera rig owns camera animation. A
  `CameraMoveClip` is a persisted, parameterized movement on one rig. A
  keyframe interpolation interval remains the span between authored channel
  keyframes. A Storyboard block selects a camera over time. These objects do
  not become interchangeable because they share a rectangular presentation.

- **Existing behavior.** Camera-placement presets retain their existing
  place-on-subject behavior. The camera-move entry point adds movement to an
  explicitly identified existing camera, without automatically creating a
  camera or a Storyboard block. Existing keyframe interval selection and easing
  are reusable concepts; endpoint stretching is a new interaction requirement.

- **Entry point.** The camera library exposes placement and movement choices.
  A move uses the explicitly selected camera, or requires a destination choice
  if none is selected. Preview source and Storyboard selection do not
  implicitly determine or subsequently change the destination.

- **Guided draft.** The three steps are starting composition, movement path,
  and timing with preview. Moving backwards preserves the draft. The initial
  pose is sampled at the proposed start time. A later start-time change retains
  that explicit pose until the user chooses to resample it; resampling shows
  which draft adjustments it will replace. The wizard does not require an
  otherwise redundant confirmation screen after Apply.

- **Preset contract.** The catalog provides stable preset IDs, algorithm
  versions, typed parameter schemas, defaults, units, allowed ranges,
  controlled channels, and localized presentation descriptors. It supports
  the following families without encoding localized names as business values:

  | Family | Path parameters and semantics |
  | --- | --- |
  | Push in / pull out | Distance toward or away from a fixed look-at point; a valid positive camera-target separation throughout the path |
  | Lateral / rise / descend | Translation distance and direction; explicit fixed-target or parallel-sightline policy |
  | Orbit / half arc | Fixed world-space center, direction, and sweep angle; half arc supplies a preset sweep rather than a separate sampling engine |
  | Spiral rise | Orbit center, direction, sweep angle, and height change |
  | Pan left / pan right / tilt | Fixed camera position and angular change of viewing direction |
  | Dolly zoom | Target framing anchor, translation distance, and coupled field-of-view change that maintains its apparent scale |
  | Roll | Angular change around the viewing axis |

- **Measured controls.** Amplitude shortcuts expose their resolved distance or
  angle. Duration determines overall speed; easing determines progress over
  that duration. These controls do not independently apply competing speed
  multipliers. Start and end poses, path validity, and parameter limits remain
  inspectable before Apply.

- **Target capture.** Picking a character or object captures a world-space
  point from its sampled pose at the selected time. It does not establish a
  live follow relationship. Continuous subject tracking is outside this spec.
  The captured point is sufficient to reproduce the move even if the picked
  object is subsequently moved; any optional source attribution does not
  become a hidden runtime dependency.

- **Temporary preview.** The preview owns a draft and a separate preview clock.
  The scene view shows the path and endpoints, and the camera view uses the
  destination rig's output aspect ratio. Both sample scene objects at the same
  absolute time. Draft camera and target manipulation use shared geometry
  controls without routing changes into the persisted rig. Cancel, Escape,
  or closing the preview saves nothing and creates no undo entry. Apply commits
  one logical edit and leaves normal selection of the resulting clip available.
  Exiting restores the main editing context without displacing newer focus.

- **Authoritative data.** The owning rig stores stable clip identity, display
  name, preset ID and algorithm version, start time, duration, starting pose,
  resolved path parameters, and easing. Controlled channels are derived from
  the versioned preset contract. Persisted manual keys and clip recipes have
  explicit ownership; a generated channel projection or sampling cache is
  reconstructible, not another independently editable project document.

- **Shared evaluation.** Extend the existing stage sampling boundary to
  resolve manual channels and camera moves deterministically. Preview,
  playback, camera helpers, path displays, thumbnails, conversion, and export
  consume this same meaning of a pose at an absolute time. Orbit and spiral
  paths must remain curved; interpolating only their endpoints is insufficient.
  Cache invalidation includes clip parameters, algorithm version, and other
  effective sampling inputs.

- **Lens and orientation semantics.** The existing channel named
  `focalLength` stores field of view in degrees and is sampled by converting
  each key to focal length, interpolating there and converting back, so a lens
  move holds a constant focal rate instead of a constant degree rate. Stored
  values stay in degrees and are never read as millimetres; a physical
  focal-length presentation uses `12 / tan(fov / 2)`. Channel values stay
  inside 0 and 180 degrees, where the conversion is defined, while the rig
  base pose keeps its own narrower range. Dolly zoom validates its coupled
  projection throughout the move.
  Camera bank is one sampled value: the rig's static roll plus an optional roll
  channel, and a roll movement adds its angle to it. Keys join by the shortest
  angular step, all render consumers apply the angle around the view axis after
  the look-at, and a roll movement must open on the bank the camera already
  samples. A zero-length or vertical sightline is invalid.

- **Timeline projection.** Add one dedicated camera-move lane under each rig.
  Each interval projects a persisted clip ID, localized preset descriptor or
  user name, start, and duration. Selecting a clip opens its parameter inspector;
  double-clicking or choosing Edit movement reopens the guided preview. This
  projection does not generate ordinary editable keyframe objects just to draw
  an interval.

- **Time model.** Store start and duration in seconds and evaluate using
  absolute Director Stage time. UI edits can snap to the current frame grid;
  changing FPS does not silently retime saved movement. New clips must have a
  finite, nonnegative start, a positive duration covering at least one stage
  frame, and an end within stage duration. Shared time normalization and
  endpoint arithmetic govern admission, snapping, boundary comparisons, and
  export, including fractional frame durations.

- **Move and stretch.** Dragging the body translates start and end equally,
  preserving the starting pose, path, and duration. Dragging the left handle
  holds the end time fixed; dragging the right handle holds the start time
  fixed. Both stretch the full normalized path into the new duration. Neither
  endpoint operation trims the movement path. Stretching never silently
  pushes, compresses, or retimes adjacent clips or Storyboard blocks.

- **Gesture lifecycle.** Pointer updates change only temporary presentation
  and preview state; release submits one atomic operation and one undoable
  edit. An unchanged gesture creates neither. Escape, pointer cancellation,
  or focus loss cancels the gesture, restores the previous interval, and
  prevents a later release or synthetic click from moving the playhead or
  writing content. Endpoint and body timing also have numeric controls and
  accessible names. Any images inside draggable content cannot initiate a
  competing native drag.

- **Ownership and overlap.** Two parameterized moves on the same camera may
  not overlap, even if their controlled channels differ. Moves on different
  cameras may overlap. Manual edits to unaffected channels remain available.
  Direct edits to a clip-controlled channel within its controlled interval
  explain the ownership and offer editing the clip or converting it to keys.

- **Existing-animation conflicts.** Admission examines effective channel
  interpolation, including curves whose bounding keys lie outside a proposed
  clip. A static baseline alone is not an animation conflict. Conflicting
  movement is rejected by default with the affected camera, channels, and
  time range. The creator can change the range or explicitly replace the
  disclosed affected animation. Replacement preserves samples outside its
  declared impact range using appropriate boundary handling, not merely by
  deleting internal keys. If preserving outside behavior needs a wider range
  or is impossible, explain that before acceptance. The replacement decision
  is tied to the reviewed document version and is revalidated on Apply.

- **Boundaries and continuity.** A move starts from its stored starting pose;
  retiming does not silently recapture it. A completed move without subsequent
  authored motion holds its endpoint. Adjacent clips use half-open ownership,
  with the clip on the right owning their shared time, while the final endpoint
  remains sampleable. Default joins require matching relevant endpoint values
  within a documented renderer comparison tolerance. A mismatch identifies
  the seam and offers deliberate realignment or a separately authored
  transition; no implicit crossfade, jump, or external curve rewrite is added.
  Holds and any boundary anchors are part of effective-animation conflict
  analysis, so they cannot silently hide later manual animation.

- **Conversion to keyframes.** An explicit atomic operation materializes the
  clip's controlled channels as ordinary keys and removes the parameterized
  clip. It preserves unrelated channels and disclosed boundary behavior.
  Sampling density must preserve curved paths, easing, field of view, and
  orientation within documented geometric and screen-space tolerances, with
  output-frame checks at supported frame rates. A boundary-only bake is not
  sufficient for nonlinear movement. Undo restores the original clip; arbitrary
  edits to baked keys do not attempt to reconstruct the preset automatically.

- **Deletion.** Deleting a clip removes its recipe and derived influence, and
  the resulting base/manual camera behavior is inspectable. It does not
  restore animation replaced by an earlier application; undoing that earlier
  application is the way to restore the earlier content. Delete is undoable
  and atomic. A camera deletion accounts for its clips in the same business
  operation, together with existing Storyboard dependency rules.

- **Storyboard independence.** Clips use absolute time, including periods
  when their camera is not selected in the Storyboard. Applying or stretching
  a clip does not add or retime cuts. Reordering or resizing Storyboard blocks
  does not change clips. Show whether a move is wholly, partially, or never
  visible in the current Storyboard. Existing pinned-camera and Storyboard
  output strategies remain distinct.

- **Related edits.** Shortening stage duration must detect clips that would
  become invalid and reject the change with their identities by default.
  Adjusting or deleting them is an explicit prior or atomic companion edit.
  Do not truncate their paths or delete them automatically. Renaming a camera
  updates its lane presentation without changing clip identity.

- **Business operations.** Offer queries for available presets and persisted
  clips, a side-effect-free impact/validation preview, and mutations for
  create, update, move, stretch, delete, and conversion. These are creative
  capabilities rather than tools for wizard buttons. UI and Agent adapters
  use the same application services, typed schemas, validation, and receipts.
  Existing whole-document save paths enforce the same clip rules, so they
  cannot bypass the dedicated operations.

- **Transactions and recovery.** Mutations carry project and document scope,
  stable operation identity, necessary expected versions, and the reviewed
  impact basis for replacement. Replaying identical input returns the original
  receipt; reusing an ID for different input is rejected. Honor applicable
  locks and edit leases, commit all affected content atomically, and reuse
  existing project undo and recovery mechanisms. Replies distinguish applied,
  unchanged, rejected, and unresolved delivery. A lost response is reconciled
  through the original operation rather than a new clip ID.

- **Synchronization.** Saved clips participate in the existing recoverable
  project notification channel. Clients refresh affected authoritative state
  and preserve selection, playhead, focus, and uncommitted drafts. A newer
  revision invalidates stale replacement approval; it never causes automatic
  version substitution or overwriting. Derived paths and thumbnails invalidate
  when their effective sampling inputs change.

- **Performance.** Keep disk writes and expensive media work out of pointer
  handlers. Use transient coalesced updates during direct manipulation and
  avoid rebuilding the whole scene on each pointer move. Measure feedback and
  readiness using the repository's UI budgets: P90 feedback within 100 ms,
  median readiness within 500 ms, and P90 readiness within 1,000 ms for routine
  loaded-view actions. Report comparable measurements rather than treating
  these targets as already verified results.

- **Presentation and localization.** Deliver Chinese and English together
  for preset names, fields, units, hints, ownership messages, rejection reasons,
  status receipts, and export/download feedback. Keep business IDs and user
  names stable across language switches. Supply bilingual user-facing guidance
  with implementation and verify the complete workflow in both languages.

- **Output evidence.** Export freezes the effective movement inputs with
  the accepted stage revision and existing render evidence. Editing a clip
  later does not change an accepted export's inputs. Use the current renderer
  and accurately state its client participation requirements; this feature
  does not establish a renderer that works after the browser closes.

- **Compatibility boundary.** Add the clip contract without reinterpreting
  existing saved channels or generating a new legacy migration framework.
  Documents without moves retain their existing behavior. Unsupported preset
  or algorithm versions receive explicit validation errors and preserve the
  original project rather than being silently dropped or upgraded.

## Testing Decisions

- **Primary seam.** Reuse the existing Director Stage project-command and
  authoritative-query boundary as the main acceptance seam. Exercise the
  same operations through UI and Agent adapters, then inspect receipts and
  stored state. Add one coherent browser journey for interaction and output
  behavior that the command boundary alone cannot prove. Narrow mathematical
  tests supplement these existing seams only where path and boundary sampling
  require precise assertions.

- **Test quality.** Assert observable behavior, persisted facts, and actual
  outputs. Do not test helper call counts, private state layouts, or snapshots
  of implementation structure. A rectangle appearing, a successful tool
  receipt, or an encoder returning bytes does not establish correct motion.
  Use deterministic local scenes and registered media; no paid generation
  service is necessary for this feature.

- **Prior art.** Extend existing camera-channel and timeline-projection tests,
  Director Stage command tests for atomic apply/idempotency/version conflicts,
  cross-language Storyboard time fixtures, and browser journeys for camera
  preset placement, gizmos, Storyboard editing, and actual MP4 output. Preserve
  their isolation and receipt-based save observation conventions.

- **Coverage and externally observable acceptance.**

  | Area | Acceptance evidence |
  | --- | --- |
  | Entry points | Placement still creates a camera; movement requires and edits the named existing camera; changing preview source does not redirect it |
  | Guided draft | Back navigation retains input; initial pose matches start-time sampling; resampling is explicit; all preset families expose the documented units and constraints |
  | Temporary preview | Both views sample the same time and animated scene; cancel changes no persisted objects or undo state; main editing context is restored |
  | Apply and retries | One complete clip is committed; identical replay has one result; changed replay, stale version, locks, and lost-response recovery have the documented outcomes |
  | Ownership | Same-camera overlaps reject; different cameras coexist; uncontrolled manual channels remain editable; generic document saves cannot bypass validation |
  | Replacement | A manual curve spanning the clip is detected even with no internal key; replacement changes only the disclosed impact range; stale impact approval rejects |
  | Path sampling | Start, intermediate, and end poses follow each preset; orbit/spiral remain curved; invalid camera-target separation, lens limits, or orientation reject |
  | Timeline gestures | Body translation preserves path and duration; each handle stretches the complete path; one release saves one edit; no-op and cancelled gestures save nothing |
  | Pointer cancellation | Escape, pointer cancellation, and focus loss followed by release over empty timeline or outside the lane do not move the playhead or submit an edit |
  | Time and seams | Frame snapping, fractional endpoints, adjacent ownership, final-end sampling, hold behavior, mismatched joins, and FPS changes follow the shared rules |
  | Conversion | The clip disappears and editable keys appear atomically; dense path and output-frame comparisons meet declared tolerances; undo restores the recipe |
  | Related edits | Camera rename preserves identities; camera deletion accounts for clips; an invalid duration reduction rejects without partial changes |
  | Persistence | Save, reload from disk, undo/redo, retry, and reconnect retain clip IDs, parameters, and effective animation; stale background refresh cannot restore older content |
  | Storyboard | Cut edits do not retime movement; pinned-camera and Storyboard outputs select correctly; partial visibility is explained |
  | Export | Decode a real video from the existing renderer; verify media duration/frame rate and representative movement frames against the accepted inputs, including curved movement, lens changes, and roll |
  | Localization and access | Switch Chinese/English through the complete flow; verify catalog key parity, readable backend errors, layout, focus handling, and numeric alternatives to dragging |
  | Responsiveness | Measure preview readiness and direct manipulation on comparable production builds; retain per-sample evidence and do not claim performance from code inspection |

- **Export validation.** Include a recognizable scene and moving subject so
  output evidence distinguishes actual camera motion from an unchanged frame
  or object-only movement. Compare against the frozen accepted revision, use
  the same absolute timestamps, and allow documented rasterization/encoding
  tolerances. Test rendering after a subsequent project edit to prove that the
  accepted input basis remains fixed. This is real browser/media validation,
  not evidence of a remote model call or a background renderer.

- **Delivery checks.** Run focused shared-rule and contract tests, the
  affected browser journey, bilingual catalog and browser checks, generated
  contract verification, and a production build when implementing the feature.
  No feature test or performance result is claimed by writing this spec.

## Out of Scope

- Automatic subject tracking, inferred follow relationships, or automatic
  downstream execution when a referenced subject changes.
- Automatic choreography, complete scriptwriting, production-studio workflows,
  or autonomous creative planning beyond the Agent's existing authorization.
- Layering or blending overlapping parameterized moves on the same camera,
  implicit seam transitions, automatic collision avoidance, and physical
  camera-rig simulation.
- Path trimming, time reversal, or a freeform spline-path editor; endpoint
  handles perform the defined time stretch.
- Reconstructing a preset from freely edited or arbitrarily imported
  keyframes, and independently editing both a recipe and its baked result.
- Automatically inserting or retiming Storyboard blocks when movement changes.
- New model integrations, paid generation calls, a new background rendering
  engine, or claiming export can continue after the browser closes.
- A generic workflow platform, separate movement project store, new message
  queue, broad legacy migration framework, or unrelated workspace cleanup.

## Further Notes

- The reference interaction is captured here as explicit product behavior:
  guided setup, a temporary dual-view preview, and a named timeline interval
  with two duration handles. The specification does not require another
  product, private screenshots, temporary local paths, or conversation access
  to understand or implement those behaviors.
- Prefer parameterized clips with derived sampling over immediate baking,
  because creators need to reopen parameters and stretch the full movement.
  Immediate baking alone loses that editing model; keeping two independently
  writable representations introduces conflicting authorities.
- Implement in dependency order: shared clip/preset contracts and sampling;
  business operations with UI/Agent equivalence; guided preview and timeline
  editing; then conversion, persistence/recovery, and real output acceptance.
  These are implementation steps, not permission gates or evidence that any
  portion is already complete.
- The exact geometric and screen-space tolerances for conversion and seam
  comparison must be documented with representative output fixtures before
  those capabilities are accepted. This spec requires that evidence rather
  than inventing a measured accuracy claim. Current renderer float-noise and
  viewport/readback unit lessons apply to the implementation.
- The testing coverage above is the proposed acceptance basis; it is not a
  claim of completed validation or explicit user approval of every design
  detail.
- UI labels and rejection-code spelling are implementation details to settle
  through the shared catalogs and contracts. Their bilingual coverage, stable
  identities, and behavioral meaning are required by this specification.
