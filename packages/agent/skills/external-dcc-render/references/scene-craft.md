## Deliverable quality bar

When the user asks for a short video, scene, or cinematic clip without giving
technical limits, deliver a finished-looking film, not a technical proof. A
draft or quick test is acceptable only when the user asks for one or sets fast
parameters; label it as a draft in the report and never present a fast test as
the final result.

### Output target (defaults when the user gives no parameters)

- 1920x1080, 24 fps, 5-7 s (120-168 frames), H.264 `yuv420p`, CRF 14-16,
  `-movflags +faststart`.
- Cycles CPU: adaptive sampling with max samples 32-48, adaptive threshold
  0.04-0.08, minimum samples 8-12, and denoising explicitly off when the build
  has no denoiser.
- After measuring one frame, keep the full render projected under roughly
  110 minutes on the local machine. If it would run longer, shorten the
  duration to at least 5 s or trim sample count to 24 before lowering anything
  else. Only drop below 1080p, 24 fps, or 5 s when the user approves it or the
  measured budget leaves no choice; say so in the report.
- Encode with a light temporal denoise such as `hqdn3d=1.5:1.5:4:4` when the
  source has Monte Carlo noise, and check the encoded file with `ffprobe`.

### Scene craft (applies to every subject)

- Compose in depth: separate foreground, midground, and background with
  overlapping forms, scale change, and tonal separation. Keep a clear focal
  area and use leading lines or layered silhouettes to guide the eye.
- Build physically plausible light: a procedural physical sky (for example a
  Nishita sky) with a visible sun or moon disc where the scene calls for it, a
  directional key light, and warm/cool contrast. When the user names an exact
  palette or asks for a clean graphic look, a deliberate multi-stop gradient
  sky shader is more reliable than a physical sky: map the view height to a
  ColorRamp from horizon color to zenith color and keep the sun as a crisp
  emissive disc with a soft glow.
- Atmosphere is optional, never mandatory. A crisp multi-layer silhouette
  picture with a clean gradient sky needs no haze or mist cards at all. Add
  volumetric mist or translucent cards only when the scene benefits from them,
  keep them subtle and low (see the sanity sheet below), and never let them
  cover the sun, the main silhouette, or the water reflection.
- Give surfaces material variation: procedural noise driving color, roughness,
  and bump avoids flat untextured primitives. Use glossy or water materials
  with real reflections where a surface should reflect the sky or surroundings.
- Add the detail layers that make a place read as real: varied silhouettes,
  secondary props, subtle environmental motion. Avoid a lone cone or cube on an
  empty plane as a final scene.
- Animate the shot: a slow keyframed camera push, pan, or rise, plus moving
  environment elements such as waves, wind sway, or light breathing. A static
  frame with no motion is not a finished clip.
- Prefer a few correct, confident forms over many malformed ones. Two or three
  well-shaped depth layers, one reflective water or ground plane, one clear
  focal silhouette, and one motivated light source read as a finished shot;
  extra half-built props read as broken geometry.
- Frame like a camera: lens around 35-45 mm, eye height about 1.5-3 m above
  the water or ground, horizon inside the frame around 45-55% of image height,
  and the main subject on a rule-of-thirds line. Keep the camera above the
  water plane and make the water plane large enough to reach the horizon.

### A reliable graphic silhouette recipe

For a poster-like scenic clip or whenever the model cannot inspect images, the
most reliable good-looking first pass is layered graphic art, not dense 3D:

1. Camera looks along -Y from just above the water (about 1.2-2 m high), lens
   35-45 mm, level or slightly tilted, with a slow push along Y.
2. World: ColorRamp sky keyed to view height. Deep zenith color at the top,
   rich mid tone, bright warm band just above the horizon. Keep it saturated;
   no pure white or beige wash.
3. Sun or moon: an emissive disc mesh placed far away on the camera's forward
   axis near the horizon (check it projects inside the frame), plus compositor
   glare for a soft glow.
4. Water: one huge plane from the camera to the horizon with a dark glossy
   material (roughness 0.02-0.08) and gentle procedural bump animation so the
   sky, sun, and silhouettes reflect clearly.
5. Silhouettes: two or three depth bands of large, simple, opaque matte shapes
   (roughness 1.0, dark base color): far islands near the horizon, a mid
   headland, and one dark foreground shape anchored to a frame corner. Land
   shapes must rest on the water plane and have proper closed shape. A single
   landmark (lighthouse, pagoda, pavilion, boat) sits on a rule-of-thirds line.
   No mist cards, clouds, particles, or transparent planes are needed.
6. Palette: on Blender 4.0 or newer, grade with AgX Medium High Contrast (or
   Punchy); Blender 3.6 LTS has no AgX, so use the Filmic view transform and
   adjust its Look for contrast. Add compositor glare and gentle vignette.
   Check that the darkest 5% of pixels are dark and the brightest 1% are near
   the sun or its reflection, with strong saturation.

### Solid geometry and material sanity

Most broken agent scenes come from a handful of geometry mistakes. Check them
before spending render time:

- **Closed volumes for solid things.** Mountains, peaks, rocks, buildings,
  hulls, and props must be closed meshes with volume and a base resting on the
  ground or water. A height profile extruded only as a top strip is an open
  canopy: it renders as a thin ribbon or arch with sky visible underneath, not
  as a mountain. Build the sides down to the ground (or use a closed
  heightfield whose border vertices sit at ground level), then confirm the
  mesh volume is clearly positive (evaluate the mesh volume inside Blender)
  and its bounding box reaches the ground. Fix or delete every
  intended-solid mesh whose volume is zero.
- **Explicit materials.** Every visible object needs a material. A default
  white Principled BSDF looks like an untextured default block: give it
  procedural color, roughness, and bump variation, or a deliberate dark
  silhouette material.
- **Translucent atmosphere stays translucent.** Mist, haze, and cloud cards
  are large planes or billboards with noise-driven alpha (transparent mixed
  with emission or volume scatter), usually alpha 0.15-0.6. They must stay
  soft and translucent; a hard, opaque, brightly emissive card reads as a
  solid wall and ruins the shot. Keep cloud cards high and mostly horizontal,
  and keep mist bands low around the water or between ridge layers.
- **Honest scale.** Compare each object's dimensions with its distance from
  the camera. A prop placed very close to the camera becomes a huge block;
  mountains placed too close fill the sky. Keep foreground props small
  silhouettes at the frame edge or bottom, not mid-frame slabs.
- **Atmosphere is a layer, not a veil.** Haze, mist, and cloud cards separate
  depth layers; keep each card's alpha modest (often 0.1-0.35) and leave clear
  space between bands so the sky gradient, sun or moon disc/glow, and dark
  near silhouettes stay visible. Never stack cards into a uniform beige or
  white wash over the whole frame. As a mechanical check, no single card or
  band should cover more than about 15-20% of the frame height; if a horizontal
  strip spans edge to edge and reads flat or opaque, lower its alpha, shrink
  it, or delete it. Clouds should have shape and cover at most
  about a third of the sky; the sky itself shows a real gradient, cooler above
  and warmer near the horizon.
- **Readable contrast and color.** Build a clear tonal range: the brightest
  region is the sun/moon, the sky near the horizon, or its reflection on the
  water; the darkest are near foreground silhouettes; midground layers get
  progressively lighter with haze. Use graded color management (for example
  AgX with a medium-high contrast look on Blender 4.0 or newer, or Filmic on
  3.6 LTS), check that the histogram uses both shadows and highlights, and
  verify colors are not washed out. If objective stats show everything
  squeezed into a narrow bright beige band (for example 1% luminance quantile
  above about 0.25, or near-white share above about 10%), reduce haze,
  emission, or exposure and deepen the sky and silhouettes before committing
  to the animation.

### Presentation

- Add timeline text overlays for a title and a subtitle (or location/credit
  line) using fonts already installed on the machine (static `.ttf` or `.otf`
  files); keep them inside safe margins with
  readable contrast. Timeline text cuts in and out; there are no fades.
- For a cinematic piece, add a quiet procedurally generated ambient bed (for
  example filtered noise for water or wind, soft tones, sparse synthesized
  chirps) to the timeline audio track when the user asks for ambient sound or
  music-free atmosphere. Keep levels conservative and verify the audio stream
  exists. Never use copyrighted media without an inspectable license.

### Look-dev and verification before the full render

1. Render a still at 960x540 with 16-24 samples at the key moment. Inspect it
   if the model can see images; otherwise do not describe it from imagination.
   Run objective checks and print the numbers:
   - image statistics: mean luminance, quantiles, share of near-black and
     near-white pixels, average saturation and color per image third, and the
     position of the brightest region;
   - camera ray grid: cast rays from the camera through a 9x5 screen grid and
     print which object each ray hits in depth order. Expect sky or thin cloud
     on the top row, distant ridge or mist across the middle band, and water
     or foreground on the bottom corners. A solid prop filling the upper half,
     a large near-white block, or rays entering the underside of a mesh that
     should be solid mean the scene is wrong; fix it before rendering more;
   - object audit: list every mesh's dimensions, material name, and volume
     flag. Zero-volume solids, default white materials, and objects larger
     than their intended depth layer are errors.
   - framing check: the horizon stays inside the frame and moves only gently
     across the animation; at least two depth layers overlap it.
2. Fix the scene and repeat the still until the checks agree with the intended
   composition. Only then render the first, middle, and last frames at low cost
   and confirm the framing stays valid and the motion is visible.
3. Measure one full-quality frame, compute the budget, then run the full
   sequence. Confirm every frame exists before encoding.
4. Extract three frames from the encoded MP4 and verify they are not blank or
   black; report the objective numbers (or visual inspection) plus final
   `ffprobe` specs, render time, and any denoiser or vision limitation.
