# Camera moves

Open **Cameras** in the Director Stage library and select a movement preset. The wizard creates a new temporary camera; there is no destination-camera selection step. The camera, look-at point and preview clip remain drafts until **Apply movement** saves them together. Cancelling leaves no camera or undo entry. The wizard has no Agent input box.

## Three steps

1. **Set look-at point.** Press the scene ground and drag upward, then release to place the point at the chosen ground position and height. Refine it using the existing XYZ gizmo, or choose **Place again**. With the gizmo focused, arrow keys adjust X/Y, Page Up/Down adjust Z, and Shift provides fine adjustment. The upper-right preview displays a placeholder until placement finishes.
2. **Adjust camera path.** Drag the green diamond where the arc meets the camera sightline around the look-at point to set the starting camera bearing through the full 360° in the horizontal XZ direction. Type or drag **Camera distance** to set the opening camera-to-target distance. There are no additional coordinate, FOV, path-parameter or direction forms. Each preset uses its default movement direction and viewing policy.
3. **Timing and preview.** Set start, duration and amplitude. The left director view shows the camera and path; the right view shows the camera's picture. Both sample scene animation at the same preview time. The preview loops automatically. The existing Dynamic timeline shows the temporary clip and preview playhead; there are no separate playback or progress controls. Move the temporary clip to change its start, or drag either end to change duration; numeric fields stay synchronized. Apply to save.

The wizard stays inside the central viewport, preserving both side panels and the Dynamic timeline. Dragging either side panel changes the available width while each step keeps a stable panel height. Controls and headings adjust within that space, and the side panels stop before squeezing the center below its usable width. Preview titles occupy their own row above the picture. The first two steps place settings at the upper left and the camera preview at the upper right, leaving the scene as the main interaction surface. Step three expands into a dual-view panel. Reset the director view at the lower right. Numeric inputs share the right-hand properties panel's typing, horizontal dragging and keyboard behavior.

## Amplitude, speed and boundaries

Amplitude ranges from **0.1× to 3×**. Travel speed is `multiplier / 3` metres per second; stationary rotation speed is `multiplier × 10` degrees per second. Thus 3× gives 1 m/s or 30°/s. Camera-move recipes use constant progress without easing. Ordinary keyframes and object animation retain their own easing support.

For ordinary moves, travel equals speed multiplied by duration. For example, a 1× push lasting three seconds moves one metre. Changing duration changes travel. Orbit speed uses the actual circular path length. A **Half arc** retains its complete 180° path: duration and amplitude adjust each other. The green bearing handle's full 360° adjustment is separate from the movement's sweep.

The clip's left boundary stops at **zero seconds**, without negative time or a warning. The right boundary respects stage duration and path constraints. Push-in and forward dolly zoom cannot cross the look-at point. The wizard retains at least 0.1 m separation, with additional lens limits for dolly zoom. If reducing distance or increasing amplitude invalidates the current duration, adjust the duration before applying.

Presets are Push in, Pull out, Lateral, Rise, Descend, Orbit, Half arc, Pan left, Pan right, Tilt, Roll and Dolly zoom. Spiral rise is removed.

## Persistence and collaboration

Saved recipes appear in their camera's movement lane. Open a clip to edit it through the same steps, delete it, or convert it to ordinary camera keys. Conversion preserves motion and owned-channel endpoint holds using the shared sampler and bounded error checks. Undo restores the recipe through the original operation's history. Other manual animation and Storyboard cuts remain independent.

The shared catalog defines channel ownership. Positional moves own position and target; pan/tilt own target; roll owns up; dolly zoom also owns vertical FOV. Uncontrolled channels remain editable. Adjacent moves must join continuously. For existing-animation conflicts, adjust the range or review and explicitly approve replacement. Apply checks versions, locks and the current project; stale drafts never automatically overwrite newer content.

Agents use `director.cameraMove.preview`, `director.cameraMove.put`, `director.cameraMove.retime`, `director.cameraMove.delete` and `director.cameraMove.convert` on the same recipes. The catalog exposes stable preset IDs, algorithm versions, channels and parameter rules. Submit an explicit `startingPose`, resolved `parameters`, start and duration. Do not submit recipe `easing` or spiral-rise recipes. Timing edits retain composition and uniform speed while changing ordinary travel; half arcs retain their complete path. Commands use stable operation IDs, object versions and queryable receipts.

Storyboard cuts select the output camera; movement clips animate that camera at absolute stage time. Applying a move adds no Storyboard block. Export either a pinned camera or the Storyboard.

## Video output

Preview, playback, thumbnails, conversion and browser video rendering share sampling semantics. An accepted export freezes its project, camera, assets and movement inputs. Later edits cannot change those accepted inputs. Publication records the historical source and execution evidence while checking the current destination and locks.

Rendering still requires the browser. This change adds no background renderer. File generation and technical validation do not establish creative acceptance.
