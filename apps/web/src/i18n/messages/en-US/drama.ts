export const drama = {
  "drama.entry.button": "Short Drama Studio",
  "drama.entry.rail": "Drama",
  "drama.entry.badge": "AI Breakdown",
  "drama.entry.tooltip":
    "Streamlined studio from screenplay import and AI director breakdown to canvas rough cut",

  "drama.modal.title": "Short Drama Studio",
  "drama.modal.subtitle":
    "Import your screenplay, set aspect ratio and visual style, review characters, scenes, and props, then preview shots before placing drafts on the canvas",
  "drama.step.1.title": "Import Script",
  "drama.step.1.short": "Script",
  "drama.step.2.title": "Style & Aspect Ratio",
  "drama.step.2.short": "Style",
  "drama.step.3.title": "Asset Roster",
  "drama.step.3.short": "Assets",
  "drama.step.4.title": "Storyboard & Gate",
  "drama.step.4.short": "Storyboard",
  "drama.step.aria": "Short Drama Studio steps",

  "drama.nav.back": "Back",
  "drama.nav.next": "Next",
  "drama.nav.extractAssetsNext": "Extract Assets & Continue",
  "drama.nav.analyzeShotsNext": "Generate Shot Preview",
  "drama.nav.analyzing": "Breaking down script…",
  "drama.status.backendSynced": "Connected to storyboard service",
  "drama.status.localFallback": "Local breakdown engine active",

  "drama.import.heading": "Import or paste episode screenplay",
  "drama.import.dropTitle":
    "Drop a screenplay or shot-sheet file here, or click to browse",
  "drama.import.chooseFile": "Choose Script File",
  "drama.import.formatsBadge": "Supports .txt / .md / .docx / .xlsx / .csv / .tsv",
  "drama.import.formatsDetail":
    "Supports plain-text and Markdown scene scripts (.txt / .md), Word documents (.docx), and shot spreadsheets (.xlsx / .csv). For legacy binary .doc / .xls files, please Save As .docx / .xlsx first.",
  "drama.import.legacyDocError":
    "Legacy binary Word format ({name}) is not supported. Please open it in Word or LibreOffice, Save As .docx, and import again—or paste the script text below.",
  "drama.import.legacyXlsError":
    "Legacy binary Excel format ({name}) is not supported. Please open it in Excel or LibreOffice and Save As .xlsx or .csv before importing.",
  "drama.import.unsupportedFormatError":
    "Unsupported file format ({name}). Please select a .txt, .md, .docx, .xlsx, or .csv file.",
  "drama.import.emptyFileError":
    "No readable screenplay text was found in {name}. Please check the file or paste the script below.",
  "drama.import.uploading": "Reading and registering screenplay file…",
  "drama.import.attachedFiles": "Attached script sources",
  "drama.import.localOnlyTag": "Local parse",
  "drama.import.removeFile": "Remove source file {name}",
  "drama.import.titleLabel": "Episode / Storyboard Title",
  "drama.import.titlePlaceholder": "e.g. Episode 1 · Rainy Station",
  "drama.import.overviewLabel": "Episode Synopsis (optional)",
  "drama.import.overviewPlaceholder":
    "One-line summary of the core conflict, relationships, or mood…",
  "drama.import.scriptLabel": "Screenplay Text",
  "drama.import.scriptPlaceholder":
    "Paste your scene screenplay, prose, or dialogue, e.g.:\n## Scene 1 INT. STATION WAITING HALL - NIGHT\nCast: Erin, Alex\nProps: Paper ticket\n△ Erin slides the last ticket across the table.\nAlex (quietly): What about you?\nErin: I'll catch the first train at dawn.",
  "drama.import.fillSample": "Insert Sample Script",
  "drama.import.clearScript": "Clear Text",
  "drama.import.sampleTitle": "Episode 1 · The Last Train",
  "drama.import.sampleOverview":
    "Inside an old station on a stormy night, Erin hands the sole remaining ticket to Alex, revealing the truth behind their broken promise three years ago.",
  "drama.import.sampleScript":
    "## Scene 1 INT. STATION WAITING HALL - NIGHT\nCast: Erin, Alex\nProps: Old paper ticket, Black umbrella\n[Station Announcement: Final boarding for the last southbound train]\n△ Heavy rain lashes the tall windows as Erin slides the sole old paper ticket across the wooden table.\nAlex (stunned): You searched for me for three whole years just to hand me this ticket?\nErin (tightening her grip on the black umbrella): Three years ago I never made it onto that train, and if you miss tonight's final departure as well, neither of us will ever have a way back home.\n\n## Scene 2 EXT. PLATFORM CANOPY - NIGHT\nCast: Erin, Alex\nProps: Old paper ticket\n△ The locomotive headlight cuts through the rain curtain as Alex clutches the old paper ticket and turns back toward the gate.\nAlex (resolute): If we leave, we leave together—I'm not leaving you behind on this platform again.",
  "drama.import.stats":
    "Detected {scenes} scenes · {characters} characters · {lines} dialogue lines (~{seconds}s estimated speech)",
  "drama.import.requiredHint":
    "Please import a screenplay file or enter script text before continuing.",

  "drama.style.ratioHeading": "Target Aspect Ratio",
  "drama.style.ratioHint":
    "9:16 is selected by default for vertical short dramas and applies across asset sheets and shot drafts.",
  "drama.style.defaultBadge": "Default",
  "drama.style.ratio.9:16": "9:16 Vertical Drama",
  "drama.style.ratio.9:16.desc": "Standard mobile vertical for Reels / TikTok / Shorts",
  "drama.style.ratio.16:9": "16:9 Widescreen",
  "drama.style.ratio.16:9.desc": "Horizontal short films & cinematic storytelling",
  "drama.style.ratio.1:1": "1:1 Square",
  "drama.style.ratio.1:1.desc": "Social feed episodes & square compositions",
  "drama.style.ratio.3:4": "3:4 Editorial Portrait",
  "drama.style.ratio.3:4.desc": "Comic drama & portrait editorial framing",
  "drama.style.ratio.4:3": "4:3 Classic Frame",
  "drama.style.ratio.4:3.desc": "Nostalgic broadcast & vintage celluloid",

  "drama.style.presetHeading": "Visual Style Direction",
  "drama.style.preset.urban-realistic.name": "Urban Realistic",
  "drama.style.preset.urban-realistic.desc":
    "Modern live-action realism, natural skin tones, and shallow 35mm depth of field",
  "drama.style.preset.urban-realistic.prompt":
    "Modern urban realistic short drama cinematography, natural cinematic lighting, authentic skin texture and subtle micro-expressions, 35mm prime lens shallow depth of field, crisp clean framing",
  "drama.style.preset.ancient-film.name": "Ancient Cinema",
  "drama.style.preset.ancient-film.desc":
    "Classical Eastern aesthetics, intricate silk textiles, and volumetric mist lighting",
  "drama.style.preset.ancient-film.prompt":
    "Classical Eastern cinema aesthetic, intricate traditional costume textiles and timber architecture, atmospheric mist volumetric rays with warm candlelight contrast, painterly composition",
  "drama.style.preset.anime-2d.name": "2D Anime Drama",
  "drama.style.preset.anime-2d.desc":
    "Polished cel-shaded linework, expressive eye highlights, and theatrical backgrounds",
  "drama.style.preset.anime-2d.prompt":
    "High-production 2D anime drama style, crisp clean linework with layered cel shading, expressive character eyes and rim-lit hair, theatrical anime background painting",
  "drama.style.preset.period-nostalgic.name": "Period Nostalgic",
  "drama.style.preset.period-nostalgic.desc":
    "Warm golden film grain, vintage interiors, and soft backlit halation",
  "drama.style.preset.period-nostalgic.prompt":
    "Period nostalgic celluloid film look, warm golden Kodak palette with fine grain, authentic vintage props and street textures, soft backlit halation",
  "drama.style.preset.suspense-noir.name": "Suspense Noir",
  "drama.style.preset.suspense-noir.desc":
    "High-contrast low-key chiaroscuro, rain-slick reflections, and psychological tension",
  "drama.style.preset.suspense-noir.prompt":
    "Suspense noir short drama look, high-contrast low-key chiaroscuro lighting, cool cyan shadows with warm practical accents, wet reflective surfaces, taut suspenseful framing",
  "drama.style.preset.custom.name": "Custom Style",
  "drama.style.preset.custom.desc":
    "Author your own visual bible, lens language, and color palette rules",
  "drama.style.preset.custom.prompt": "",

  "drama.style.promptLabel": "Global Style Prompt (editable)",
  "drama.style.promptPlaceholder":
    "Fine-tune lens choices, color palette, period textures, or visual constraints…",
  "drama.style.resetPrompt": "Reset to Preset Default",

  "drama.style.modelsHeading": "Review Image / Video / Speech Models",
  "drama.style.modelsHint":
    "Placed asset cards and shot drafts bind to these service model configurations; leave on default to follow the project preference.",
  "drama.style.imageModel": "Image Model",
  "drama.style.videoModel": "Video Model",
  "drama.style.speechModel": "Speech / TTS Model",
  "drama.style.modelAuto": "Follow project default model",
  "drama.style.modelUnconfigured": "No model configured yet",
  "drama.style.configureModel": "Configure Models",

  "drama.assets.heading": "Required Asset Roster (Characters / Scenes / Props)",
  "drama.assets.hint":
    "Review extracted characters, scenes, and key props. Link existing canvas Subjects, upload reference images, pick turnaround presets, and assign default character voices.",
  "drama.assets.reextract": "Re-extract from Script",
  "drama.assets.tab.all": "All ({count})",
  "drama.assets.tab.character": "Characters ({count})",
  "drama.assets.tab.scene": "Scenes ({count})",
  "drama.assets.tab.prop": "Props ({count})",
  "drama.assets.add.character": "Add Character",
  "drama.assets.add.scene": "Add Scene",
  "drama.assets.add.prop": "Add Prop",
  "drama.assets.empty":
    "No assets in this category yet. Use the buttons above to add one or extract from the script.",
  "drama.assets.kind.character": "Character",
  "drama.assets.kind.scene": "Scene",
  "drama.assets.kind.prop": "Prop",
  "drama.assets.nameLabel": "Name",
  "drama.assets.namePlaceholder.character": "Character name, e.g. Erin",
  "drama.assets.namePlaceholder.scene": "Scene name, e.g. Station Waiting Hall",
  "drama.assets.namePlaceholder.prop": "Prop name, e.g. Old Paper Ticket",
  "drama.assets.descLabel": "Visual Description & Notes",
  "drama.assets.descPlaceholder.character":
    "Age, facial features, hairstyle, wardrobe, and persona…",
  "drama.assets.descPlaceholder.scene":
    "Spatial layout, set dressing, time/weather, and key lighting…",
  "drama.assets.descPlaceholder.prop":
    "Material, dimensions, wear/patina, and close-up details…",
  "drama.assets.subjectLabel": "Link Existing Subject",
  "drama.assets.subjectNone": "Create new asset card (no linked Subject)",
  "drama.assets.subjectCanvasGroup": "Current Canvas Subjects",
  "drama.assets.presetLabel": "Turnaround / Sheet Preset",
  "drama.assets.preset.three-view": "Three-view turnaround (front / side / back)",
  "drama.assets.preset.four-view": "Four-view sheet (with face close-up)",
  "drama.assets.preset.none": "Single reference frame",
  "drama.assets.refImageLabel": "Reference Image",
  "drama.assets.uploadRef": "Upload Image",
  "drama.assets.uploadingRef": "Uploading…",
  "drama.assets.clearRef": "Clear",
  "drama.assets.refAttached": "Reference linked",
  "drama.assets.projectImages": "Or pick project image",
  "drama.assets.voiceLabel": "Default Character Voice",
  "drama.assets.voiceNone": "Unset (follow speech model default)",
  "drama.assets.voiceCustomOption": "Custom voice ID…",
  "drama.assets.voiceCustomPlaceholder": "Enter voice ID or name",
  "drama.assets.voiceInherited": "Synced Subject default voice: {voice}",
  "drama.assets.voiceGroupModel": "Current Speech Model Voices",
  "drama.assets.voiceGroupSeed": "Built-in Drama Voice Presets",
  "drama.assets.voiceGroupOpenAI": "Standard Voices",
  "drama.assets.remove": "Delete asset {name}",

  "drama.shots.heading": "Auto Shot Breakdown & Confirmation Gate",
  "drama.shots.summary": "{scenes} scenes · {shots} shots · {seconds}s total duration",
  "drama.shots.reanalyze": "Re-break Down from Script",
  "drama.shots.addScene": "Add Scene",
  "drama.shots.addShot": "Add Shot",
  "drama.shots.deleteShot": "Delete shot {number}",
  "drama.shots.deleteScene": "Delete Scene",
  "drama.shots.sceneTitlePlaceholder":
    "Scene heading, e.g. Scene 1 INT. STATION - NIGHT",
  "drama.shots.sceneDefaultTitle": "Scene {index}",
  "drama.shots.conflictBanner":
    "{count} shot(s) have dialogue whose estimated reading time exceeds the current shot duration (3.5 Chinese chars/s, 2.5 English words/s)",
  "drama.shots.extendAllButton": "Extend All to Suggested Duration",
  "drama.shots.extendOneButton": "Extend to {seconds}s",
  "drama.shots.noConflictBadge": "All shot durations fit estimated dialogue",
  "drama.shots.conflictTag":
    "Dialogue overflow: est. {estimated}s > {current}s (suggest {suggested}s)",
  "drama.shots.speechEstimateTag": "Est. speech {estimated}s",
  "drama.shots.col.number": "Shot / Duration",
  "drama.shots.col.prompts": "Visual & Motion Prompts",
  "drama.shots.col.dialogue": "Speaker / Dialogue / SFX",
  "drama.shots.col.assets": "Linked Assets",
  "drama.shots.durationUnit": "s",
  "drama.shots.visualLabel": "Visual",
  "drama.shots.motionLabel": "Motion",
  "drama.shots.visualPlaceholder":
    "Composition, shot size, character expression, and lighting…",
  "drama.shots.motionPlaceholder":
    "Camera movement & action pacing, e.g. slow push-in to close-up…",
  "drama.shots.speakerNone": "No dialogue / Narration",
  "drama.shots.dialoguePlaceholder":
    "Spoken line or narration (auto-checked against shot duration)…",
  "drama.shots.soundPlaceholder": "Sound cue / SFX (optional)",
  "drama.shots.sceneSelectNone": "No linked scene",
  "drama.shots.empty":
    "No shots yet. Click “Re-break Down from Script” above or add scenes and shots manually.",

  "drama.gate.modeLabel": "Canvas Placement Mode",
  "drama.gate.mode.progressive_workflow":
    "Slim Progressive Workflow (Recommended · Grow Video Nodes on Demand)",
  "drama.gate.mode.progressive_workflow.desc":
    "Places registered L2 anchors and 1 first-frame draft per shot (@ID@vN + compiled prompt), growing video/audio nodes on demand from the Director Bar without node explosion",
  "drama.gate.mode.workbench_workflow": "Full Drama Workbench Workflow",
  "drama.gate.mode.workbench_workflow.desc":
    "Creates character/scene/prop cards, shot generation drafts, and reference links ready for review",
  "drama.gate.mode.text_only": "Text-Only Storyboard Nodes",
  "drama.gate.mode.text_only.desc":
    "Places structured text storyboard cards only, ideal for script review or assistant refinement",
  "drama.gate.syncTimeline": "Also create rough-cut timeline draft",
  "drama.gate.plannedSummary":
    "Placement preview: {subjects} Subject(s), {images} image draft(s), {videos} video draft(s), {audios} audio draft(s) · {jobs} paid jobs submitted",
  "drama.gate.plannedTextOnly":
    "Placement preview: {scenes} scene group(s), {shots} text shot card(s) · 0 paid jobs submitted",
  "drama.gate.previewExpiredNotice":
    "The project canvas changed after your last preview. The placement preview has been refreshed—please confirm and click “Place on Canvas” again.",
  "drama.gate.noBillingNotice":
    "Confirming placement only creates editable draft nodes and reference links—no paid image, video, or speech generation jobs are started automatically.",
  "drama.gate.confirmPlace": "Place on Canvas",
  "drama.gate.placing": "Placing on canvas…",
  "drama.gate.placedToast": "Placed “{title}” ({shots} shots) onto the canvas as drafts",

  "drama.director.aria": "Short Drama Rough-Cut Director Bar",
  "drama.director.title": "Short Drama Director Bar",
  "drama.director.collapse": "Collapse Director Bar",
  "drama.director.expand": "Expand Drama Director Bar",
  "drama.director.workflowSelect": "Switch drama workflow",
  "drama.director.summary": "{shots} shots · {ratio}",
  "drama.director.gateHint":
    "4-stage explicit gates: runs only on click and reuses cached results for unchanged nodes",

  "drama.director.stage1.title": "1 · Character & Scene Anchors",
  "drama.director.stage1.stats": "{ready}/{total} ready · {pending} pending",
  "drama.director.stage1.focus": "Focus Anchors ({count})",
  "drama.director.stage1.run": "Generate Anchors ({count})",
  "drama.director.stage1.allReady": "Anchors ready",

  "drama.director.stage2.title": "2 · First Frames & Animatic",
  "drama.director.stage2.stats": "Frames {ready}/{total} ready · {pending} pending",
  "drama.director.stage2.runFrames": "Generate First Frames ({count})",
  "drama.director.stage2.syncAnimatic": "Sync Static Animatic",
  "drama.director.stage2.syncing": "Syncing…",

  "drama.director.stage3.title": "3 · Shot Videos & Dialogue",
  "drama.director.stage3.stats":
    "Video {videoReady}/{videoTotal} · Audio {audioReady}/{audioTotal}",
  "drama.director.stage3.runSelected": "Selected Shots Only ({count})",
  "drama.director.stage3.runAll": "Generate All Pending ({count})",
  "drama.director.stage3.pipelineRunning":
    "Pipeline running: {done}/{total} ({cached} cached)",
  "drama.director.stage3.pipelinePaused": "Pipeline paused: {done}/{total}",
  "drama.director.stage3.pipelineFailed":
    "Pipeline: {failed} failed ({done}/{total} done)",
  "drama.director.stage3.pause": "Pause",
  "drama.director.stage3.resume": "Resume",
  "drama.director.stage3.retry": "Retry Failed",
  "drama.director.stage3.cancel": "Cancel",
  "drama.director.stage3.details": "Details",

  "drama.director.stage4.title": "4 · Partial Rerun & Rough Cut",
  "drama.director.stage4.stats":
    "{modified} modified · {selected} shot(s) selected",
  "drama.director.stage4.rerunPartial": "Partial Rerun ({count})",
  "drama.director.stage4.refreshTimeline": "Refresh Rough-Cut Timeline",
  "drama.director.stage4.openTimeline": "Open Rough-Cut Timeline",
  "drama.director.syncToast":
    "Rough-cut updated: {visual} visual ({video} video / {animatic} animatic), {audio} audio, {subtitles} subtitles ({seconds}s)",
  "drama.director.syncNoopToast": "Rough-cut timeline is already up to date ({seconds}s)",
  "drama.director.saveFailedNotice":
    "Canvas changes could not be saved. Operation aborted and your current edits were preserved.",

  "drama.import.partialFailure":
    "Some files could not be imported: {details} (valid files were kept)",
  "drama.import.scriptModifiedNotice":
    "Screenplay text or attachments changed after breakdown. Re-run breakdown to refresh shots.",
  "drama.import.reanalyzeNow": "Re-extract from Updated Script",

  "drama.assets.subjectLockedBadge":
    "Linked Subject is locked (read-only reuse; shared Subject will not be modified)",
  "drama.assets.voiceOverrideBadge":
    "Per-workflow voice override (shared Subject default voice remains unchanged)",

  "drama.shots.keepOverflowConsent":
    "Keep current shot durations despite estimated dialogue overflow and proceed",

  "drama.gate.previewLoading": "Validating latest storyboard preview…",
  "drama.gate.previewRequired":
    "Wait for the latest storyboard preview validation before placing",
  "drama.gate.resolvedSummary":
    "Image: {image} (effective ratio {imageRatio}) · Video: {video} · Speech: {speech}",
  "drama.gate.modelStatus.unconfigured": "Unconfigured (draft only)",
  "drama.gate.modelStatus.disabled": "Voiceover disabled",
  "drama.gate.modelStatus.missing": "Missing config",
  "drama.gate.truncatedRefsNotice":
    "Selected image model supports at most {max} reference image(s); {shots} shot(s) trimmed excess references in character-first priority.",
  "drama.gate.placeUncertainNotice":
    "The previous placement response was interrupted. Confirming again will check the server receipt and safely replay the original operationId without duplicates.",
  "drama.gate.placeSyncFailedToast":
    "Storyboard placed on canvas, but initial rough-cut sync did not complete ({error}). You can sync anytime from the Director Bar.",
  "drama.gate.offlineConfirmLabel":
    "Storyboard service is offline; confirm placing local draft nodes instead",

  "drama.template.defaultDramaTitle": "Short Drama Storyboard",
  "drama.template.defaultSceneTitle": "Scene {index}",
  "drama.template.overviewNoProps":
    "{scenes} scene(s), {shots} shot(s) (~{seconds}s); {chars} character(s) and {sceneAssets} location(s).",
  "drama.template.overviewWithProps":
    "{scenes} scene(s), {shots} shot(s) (~{seconds}s); {chars} character(s), {sceneAssets} location(s), and {props} key prop(s).",
  "drama.template.charConsistency":
    "{name}, consistent facial features, hairstyle, and wardrobe across shots.",
  "drama.template.sceneConsistency":
    "{name}, consistent spatial layout, color palette, and lighting continuity.",
  "drama.template.propConsistency":
    "{name}, consistent material texture and physical details across shots.",
  "drama.template.visualPrefix": "Visual: {value}",
  "drama.template.motionPrefix": "Motion: {value}",
  "drama.template.dialoguePrefix": "Dialogue: {value}",
  "drama.template.soundPrefix": "SFX: {value}",
  "drama.template.speakerSep": ": ",

  "drama.llm.barLabel": "Breakdown Engine",
  "drama.llm.modeAi": "AI Director Breakdown",
  "drama.llm.modeRule": "Rule-Based Fast Parse",
  "drama.llm.modelSelectAria": "Select breakdown language model",
  "drama.llm.modelAuto": "Auto-select configured LLM",
  "drama.llm.noModelHint":
    "No language model is configured yet—using rule-based fast parsing. Configure a chat model to unlock AI director shot cutting and continuity verification.",
  "drama.llm.configureBtn": "Configure LLM",
  "drama.llm.harnessDesc":
    "3-stage director pipeline: source anchoring → shot staging & static/motion split → 5-point continuity & timing check",
  "drama.llm.ruleDesc":
    "Deterministic fast parsing from scene headings, dialogue lines, and shot tables (0 LLM calls)",
  "drama.llm.analyzingProgress":
    "AI Director ({model}) is anchoring source segments, staging shots, and running 5-point continuity & provenance checks…",
  "drama.llm.analyzingRuleProgress":
    "Running deterministic structural breakdown…",
  "drama.llm.cancelBreakdown": "Cancel",
  "drama.llm.badgeVerified":
    "AI Director · {model} · Continuity & Source Verified",
  "drama.llm.badgeRepaired":
    "AI Director · {model} · Auto-repaired ({count}x) & Verified",
  "drama.llm.badgeRuleFallback": "Fell back to Rule Parse ({model} unavailable)",
  "drama.llm.badgeRule": "Rule-Based Fast Parse",
  "drama.assets.voicePromptHint": "Director voice profile: {profile}",

  "drama.step3.1": "Screenplay",
  "drama.step3.2": "Cast & Scenes",
  "drama.step3.3": "Storyboard",
  "drama.step1.uploadBtn": "Upload File",
  "drama.step1.sampleBtn": "Sample",
  "drama.step1.titleAutoPlaceholder":
    "Episode title (auto-extracted if left blank)",
  "drama.step1.ratioLabel": "Ratio",
  "drama.step1.ratioShort.9:16": "9:16 Vertical",
  "drama.step1.ratioShort.16:9": "16:9 Wide",
  "drama.step1.ratioShort.1:1": "1:1",
  "drama.step1.ratioShort.3:4": "3:4",
  "drama.step1.ratioShort.4:3": "4:3",
  "drama.step1.styleLabel": "Style",
  "drama.step1.advancedToggle": "Advanced",
  "drama.step1.startAiCta": "Start AI Breakdown",
  "drama.step1.startRuleCta": "Start Breakdown",
  "drama.step1.engineReadyAi": "AI Director · {model}",
  "drama.step1.engineReadyRule": "Fast Rule Parse",

  "drama.vfx.recTag": "AI DIRECTOR LIVE STREAM",
  "drama.vfx.doneTag": "BREAKDOWN READY",
  "drama.vfx.hudMeta": "FRAME {ratio} · LIVE TOKEN STREAM · CONTINUITY",
  "drama.vfx.reelTitle": "LIVE SHOT REEL STREAM",
  "drama.vfx.reelCount": "{count} shot(s) ready",
  "drama.vfx.frameSlot": "SHOT {num}",
  "drama.vfx.stage1": "Anchor scenes & dialogue",
  "drama.vfx.stage2": "Extract cast & continuity",
  "drama.vfx.stage3": "Stage framing & motion",
  "drama.vfx.stage4": "Verify timing & citations",
  "drama.vfx.connecting": "Connecting to breakdown stream and anchoring script…",
  "drama.vfx.fallbackIndeterminate": "Waiting for breakdown response…",
  "drama.vfx.thinkingStatus":
    "Director model is planning episode beats and scene cuts…",
  "drama.vfx.telemetry":
    "Parsed {covered} / {total} segments · {assets} assets, {shots} shots · {tokens} tokens received",
  "drama.vfx.verifyingTelemetry":
    "Verifying continuity: closed {assets} assets · mapped {locators} source locators",
  "drama.vfx.repairingStatus":
    "Detected {count} citation/coverage issue(s), running auto-repair pass…",
  "drama.vfx.extractedAssetsLabel": "Extracted Assets",
  "drama.vfx.reelWaitingCast":
    "Extracting featured cast, locations, and props from stream before materializing shot cards…",
  "drama.vfx.reelStreamingNext":
    "Receiving next shot framing & dialogue from token stream…",
  "drama.vfx.scriptPaneTitle": "SOURCE SEGMENT CURSOR",
  "drama.vfx.scriptSegmentProgress": "{covered} / {total} segs",

  "drama.card.settingsToggle": "Settings",
  "drama.card.voiceShort": "Voice: {profile}",

  "drama.shotlist.editBtn": "Edit",
  "drama.shotlist.doneBtn": "Done",
  "drama.shotlist.fixAllOverflow": "Fix Overflows ({count})",
  "drama.shotlist.visualTag": "Visual",
  "drama.shotlist.motionInline": "Motion: {motion}",
  "drama.shotlist.dialogueTag": "Line",
  "drama.shotlist.emptyVisual": "Click Edit to add visual & motion details",
  "drama.shotlist.footerStats":
    "{scenes} scenes · {shots} shots · ~{seconds}s · Drafts only (no auto-billing)",
  "drama.shotlist.optionsToggle": "Options",
  "drama.shotlist.placeCta": "Place on Canvas",
  "drama.shotlist.placeDraftOnlyCta": "Place Draft Only",
  "drama.shotlist.placeAndGenerateCta": "Place & Generate Cast",
  "drama.shotlist.placeAndGenerateNeedModelHint":
    "Configure an image generation model in Model Settings to auto-generate cast anchors",

  "drama.bar.step1": "① Cast {ready}/{total}",
  "drama.bar.step2": "② Frames {ready}/{total}",
  "drama.bar.step2Video": "② Video {ready}/{total}",
  "drama.bar.step3": "③ Video {ready}/{total}",
  "drama.bar.runStep1": "① Cast {ready}/{total}",
  "drama.bar.runStep2": "② Frames {ready}/{total}",
  "drama.bar.runStep2Video": "② Video {ready}/{total}",
  "drama.bar.runStep3": "③ Video {ready}/{total}",
  "drama.bar.doneStep1": "✓ Cast {ready}/{total}",
  "drama.bar.doneStep2": "✓ Frames {ready}/{total}",
  "drama.bar.doneStep3": "✓ Video {ready}/{total}",
  "drama.bar.runningStage": "Generating {done}/{total}…",
  "drama.bar.startingStage": "Starting generation…",
  "drama.bar.missingImageModelNotice":
    "No image generation model is configured yet. Please add an image model in Model Settings before generating.",
  "drama.bar.missingVideoModelNotice":
    "No video generation model is configured yet. Please add a video model in Model Settings before generating.",
  "drama.bar.selectedPill": "Selected ({count})",
  "drama.bar.rerunPill": "Rerun ({count})",
  "drama.bar.openRoughCut": "Open Rough Cut",
  "drama.bar.buildRoughCut": "Build Rough Cut",
  "drama.bar.moreAria": "More drama actions",
  "drama.bar.stalePill": "Asset Updated · {count} Stale",
  "drama.bar.expandingShots": "Expanding downstream video drafts…",

  "drama.l1.title": "L1 Project Constitution (<= 300 chars)",
  "drama.l1.charCount": "{count} / 300 chars",
  "drama.l1.toggle": "L1 Constitution",

  "drama.l2.anchorLabel": "Permanent Visual Anchor",
  "drama.l2.baseOutfitLabel": "Default Wardrobe (Base Outfit)",
  "drama.l2.spatialLabel": "Fixed Spatial Topology (Doors / Windows / Axis)",
  "drama.l2.forbiddenLabel": "Anti-Drift Taboos",
  "drama.l2.statesBadge": "State Map ({count})",
  "drama.l2.revBadge": "v{rev}",

  "drama.table.episodeBar":
    "Est. Duration {timecode} · {shots} Shots · {scenes} Scenes · Editing any shot duration cascades all subsequent timecodes",
  "drama.table.frozenBadge": "IDs Frozen (a/b patch numbering)",
  "drama.table.tenColBadge": "10-Col Director Table Lossless Import",
  "drama.table.allScenesTab": "All Scenes ({count})",
  "drama.table.col.shot": "Shot",
  "drama.table.col.start": "Start",
  "drama.table.col.dur": "Dur (s)",
  "drama.table.col.framing": "Framing & Angle",
  "drama.table.col.move": "Camera Move",
  "drama.table.col.firstFrame": "First Frame (t=0)",
  "drama.table.col.action": "Action & Landing",
  "drama.table.col.dialogue": "Dialogue",
  "drama.table.col.sound": "Sound & Edit",
  "drama.table.col.overlay": "On-Screen Text",
  "drama.table.col.actions": "Actions",
  "drama.table.fastCutTrimTag": "Gen {clipSec}s -> Trim {editSec}s",
  "drama.table.continueOverlayBadge": "Cont. prev caption",
  "drama.table.delivery.on_screen": "On-Screen Lip-Sync",
  "drama.table.delivery.off_screen": "Off-Screen (OS)",
  "drama.table.delivery.voiceover": "Voiceover (VO)",
  "drama.table.continuationTag": "cont.",
  "drama.table.continuityLabel": "Continuity Link",
  "drama.table.lightingLabel": "Shot Lighting",
  "drama.table.overlayPlaceholder": "On-screen super / location title (optional)…",
  "drama.table.continueOverlayToggle": "Continue previous caption",

  "drama.l3.budgetMeta": "Budget {budget}s · Actual {actual}s · {shots} shots",
  "drama.l3.rebreakBtn": "Re-break Segment",
  "drama.l3.rebreaking": "Re-breaking…",
  "drama.l3.rebreakNotePlaceholder":
    "Optional director note for this segment (e.g. split into two fast cuts)…",
  "drama.l3.rebreakConfirm": "Run Segment Re-break",
  "drama.l3.rebreakToast":
    "Re-broke segment {segmentId} in isolation (other segments untouched, timecodes cascaded)",

  "drama.l5.titlePass": "L5 3-Chain Gate Passed (0 blockers · {warnings} notes)",
  "drama.l5.titleBlock":
    "L5 3-Chain Gate Hold: {blockers} blocker(s) require confirmation · {warnings} director notes",
  "drama.l5.chain.chain1_narrative": "Chain 1 · Plot->Shots",
  "drama.l5.chain.chain2_asset": "Chain 2 · Asset Refs",
  "drama.l5.chain.chain3_timing": "Chain 3 · Timing & Pace",
  "drama.l5.fastCutSummary":
    "{fastCuts} fast-cut shot(s) <4s ({twoSec} at 2s) will request >=4s model clips and trim to exact edit duration in rough cut",
  "drama.l5.registerAssetBtn": "Register L2 Card “{name}” & Bind ({count} shots)",
  "drama.l5.registeredToast": "Registered “{name}” in L2 and bound across {count} shots",
  "drama.l5.applyDurationBtn": "Apply {seconds}s",
  "drama.l5.blockerGateHint":
    "Resolve unregistered L2 asset blockers in the L5 Gate Checklist above before placing on canvas",

  "drama.blast.banner":
    "@ID@vN Blast Radius: {assets} updated, {count} shot(s) reference older snapshots (0 automatic paid reruns)",

  "drama.vfx.l3Progress": "L4 Segment {done} / {total}",
  "drama.vfx.tokRate": "{rate} tok/s",
  "drama.vfx.tokStandby": "OPTICAL STANDBY",
  "drama.vfx.developingBadge": "DEVELOPING FRAME",
  "drama.vfx.developingAssetBadge": "CASTING L2 CARD",
  "drama.vfx.developingL3Badge": "CUTTING L3 BEAT",
  "drama.vfx.l3StripLabel": "L3 NARRATIVE BEAT STRIP",
  "drama.vfx.refFallback.character": "Cast {num}",
  "drama.vfx.refFallback.scene": "Scene {num}",
  "drama.vfx.refFallback.prop": "Prop {num}",

  "drama.nav.backToCanvas": "Back to Canvas",
  "drama.flow.scriptTitle": "Screenplay",
  "drama.flow.scriptProgress": "{covered} / {total} segments read",
  "drama.flow.phase.connecting": "Preparing screenplay",
  "drama.flow.phase.assets": "Identifying core cast & scenes",
  "drama.flow.phase.shots": "Staging storyboard shots",
  "drama.flow.phase.verifying": "Verifying continuity & timing",
  "drama.flow.phase.done": "Storyboard ready",
  "drama.flow.liveSummary":
    "Scene {sceneCurrent} / {sceneTotal} · {anchors} anchors · {shots} shots",
  "drama.flow.liveSummaryEarly": "{anchors} core anchors · staging shots",
  "drama.flow.anchorsHeading": "Core Cast & Scenes",
  "drama.flow.secondaryFoldedNote":
    "{count} prop & secondary setting(s) folded into prompt templates (0 canvas nodes)",
  "drama.flow.shotsHeading": "Generated Storyboard Cards",
  "drama.flow.shotTitle": "Shot {num}",
  "drama.flow.streamingCardHint": "Generating storyboard card…",
  "drama.flow.waitingFirstCard":
    "Reading screenplay and generating core anchors & shot cards…",
  "drama.assets.coreSectionTitle": "Reference candidates ({count})",
  "drama.assets.coreSectionHint":
    "Characters, locations and visible props share each clip’s image limit. Check the storyboard preview for the final selection.",
  "drama.assets.secondarySectionToggle": "Other settings ({count})",

  "drama.step1.targetDurationLabel": "Target Duration",
  "drama.step1.targetDurationOption": "{seconds}s",
  "drama.step1.targetDurationNatural": "Natural",
  "drama.step1.targetDurationNaturalLong": "Natural (No Limit)",
  "drama.step3.allScenesPill": "All ({count})",
  "drama.step3.compactSummary": "{shots} shots · {timecode}",
  "drama.step3.targetLabel": "Target",
  "drama.step3.fixOverflowShort": "Fix Overflow ({count})",
  "drama.step3.reanalyzeShort": "Re-break",
  "drama.step3.addSceneShort": "Add Scene",
  "drama.llm.badgeNeedsReview":
    "AI Director Draft · {model} · Needs Review (No Silent Edits)",
  "drama.verify.barPass":
    "Text & readback verified (dialogue and references complete) · Review visuals on canvas after render",
  "drama.verify.barOverBudget": "Current {actual} (exceeds {target}s target)",
  "drama.verify.barSpokenFloor":
    "Verbatim dialogue requires ~{floor}; if still above target after tightening holds, adjust target duration or trim script lines",
  "drama.verify.barHoldIssues": "{blockers} blocker(s) · {warnings} note(s)",
  "drama.verify.barHoldWarningsOnly":
    "{warnings} text check note(s) · Review visuals on canvas after render",
  "drama.verify.tightenAllBtn": "Tighten Holds -{seconds}s",
  "drama.verify.tightenedBadge": "Tightened -{seconds}s",
  "drama.verify.tightenedAllToast":
    "Tightened excess holds across {count} shot(s) (-{seconds}s total; all spoken lines preserved)",
  "drama.verify.setNaturalBtn": "Use Natural Duration",
  "drama.verify.adjustedTargetNaturalToast":
    "Switched to natural episode duration (no hard runtime cap)",
  "drama.verify.detailsToggle": "Details",
  "drama.verify.liveReadbackSummary":
    "Verified {scenes} scene(s), {shots} shot(s), total runtime {timecode} ({seconds}s), and {assets} asset reference(s) in sync.",
  "drama.verify.layer1Pass": "Layer 1 · Artifact Readback Passed",
  "drama.verify.layer1Fail":
    "Layer 1 · Artifact Readback Found {count} Discrepancy(s)",
  "drama.verify.layer1Pending": "Layer 1 · Artifact Readback Ready",
  "drama.verify.layer2Pass":
    "Layer 2 · 3-Chain Content Quality Passed ({actual}s / Target {target}s)",
  "drama.verify.layer2PassNatural":
    "Layer 2 · 3-Chain Content Quality Passed ({actual}s · Natural Duration)",
  "drama.verify.layer2Hold":
    "Layer 2 · 3-Chain Quality Hold: {blockers} blocker(s) · {warnings} note(s) ({actual}s / Target {target}s)",
  "drama.verify.layer2HoldNatural":
    "Layer 2 · 3-Chain Quality Hold: {blockers} blocker(s) · {warnings} note(s) ({actual}s · Natural Duration)",
  "drama.verify.unverifiedNotice":
    "Unresolved verification items remain in the model output; the draft was preserved honestly without silent text fabrication. Review the checklist below or re-break affected segments.",
  "drama.verify.overBudgetHeading":
    "Episode exceeds target duration by +{pct}% ({actual}s > {target}s target, +{excess}s) — Explicitly adopt a trim proposal or adjust target duration",
  "drama.verify.trimAction.merge": "Merge Adjacent",
  "drama.verify.trimAction.tighten": "Tighten Hold",
  "drama.verify.trimAction.delete": "Remove Cutaway",
  "drama.verify.trimSavedPill": "-{seconds}s",
  "drama.verify.trimShotsLabel": "Shot(s) {shots}",
  "drama.verify.adoptTrimBtn": "Adopt Proposal",
  "drama.verify.adoptedTrimToast":
    "Adopted trim proposal for shot(s) {shots} (~-{seconds}s)",
  "drama.verify.adjustTargetLabel": "Adjust Target Duration",
  "drama.verify.adjustedTargetToast":
    "Updated target episode duration to {seconds}s",
  "drama.verify.boundaryTitle":
    "Verification Boundary · System Checks Text, Creator Reviews Visuals",
  "drama.verify.boundaryBody":
    "The system verifies script structure, verbatim dialogue, L2 asset references, adjacent-shot continuity, and duration pacing. Rendered visual quality (facial consistency, hand anatomy, motion clipping) cannot be detected from text and requires creator review after generation—select any affected shot on canvas for partial rerun without disturbing other shots.",
  "drama.bar.boundaryPill": "Text Verified · Review Visuals After Render",
  "drama.bar.readbackFailToast":
    "Persistence readback found {count} discrepancy(s): {summary}",
  "drama.verify.localDraftReadbackPass":
    "Local draft readback passed: {scenes} scene(s), {shots} shot(s), {assets} asset(s).",
  "drama.verify.localPlaceEmpty":
    "Readback check: expected at least {expected} placed node(s), found 0.",
  "drama.verify.localPlaceDanglingEdge":
    "Readback check: reference edge {edgeId} points to a missing canvas node.",
  "drama.verify.localPlacePass":
    "Canvas placement readback passed: {nodes} node(s), {edges} reference link(s) verified.",
  "drama.verify.localPlaceFail":
    "Canvas placement readback found {count} discrepancy(s).",

  "drama.step1.directFilmCta": "Generate Film",
  "drama.step1.directFilmRunning": "Placing graph & starting…",
  "drama.step1.directFilmMissingModelsNotice":
    "Storyboard graph placed on canvas. Configure available image and video models in Settings, then click Generate Film in the top bar.",
  "drama.timing.autoOptimizedToast":
    "Auto-optimized shot durations to natural speaking pace (total {timecode})",
  "drama.shotlist.placeAndDirectFilmCta": "Place & Generate Film",
  "drama.bar.directFilmCta": "▶ Generate Film",
  "drama.bar.autopilotRunningStatus":
    "Auto-generating on canvas · {done}/{total} nodes",
  "drama.bar.renderingCutStatus": "Rendering Final Cut MP4…",
  "drama.bar.pauseCta": "Pause",
  "drama.bar.pausedStatus": "Paused",
  "drama.bar.pausedQuotaStatus": "Paused · Quota Exceeded",
  "drama.bar.circuitBreakerPausedNotice": "Unrecoverable provider error ({reason}); automatically paused remaining queued steps.",
  "drama.bar.resumeBreakpointCta": "▶ Resume",
  "drama.defaultTitle": "Short Drama",
  "drama.bar.focusBatchTitle": "Focus “{title}” workflow nodes",
  "drama.bar.wave3Idle": "③ Final Cut",
  "drama.bar.wave3Pending": "③ Build Cut",
  "drama.bar.wave3Rendering": "③ Rendering…",
  "drama.bar.wave4Idle": "④ Final Cut",
  "drama.bar.wave4Pending": "④ Build Cut",
  "drama.bar.wave4Rendering": "④ Rendering…",
  "drama.bar.wave4Ready": "✓ Update Cut",
  "drama.bar.updateFinalCut": "Update Cut",
  "drama.bar.locateFinalCut": "Locate Cut",
  "drama.bar.finalCutReadyToast":
    "Final cut rendered and placed on canvas ({seconds}s)",
  "drama.bar.packedClipPill": "{count} Sub-Shots",
  "drama.bar.unpackClipCta": "Unpack Clip",
  "drama.bar.unpackingClipStatus": "Unpacking…",
  "drama.bar.unpackedClipToast":
    "Unpacked multi-shot clip into {count} single-shot nodes",
  "drama.step3.clipPlanBadge":
    "Packed into {clips} video clip(s) ({shots} sub-shots)",
  "drama.step3.clipReferences": "Clip image references — {names}",
  "drama.step3.droppedReferences": "Over the image limit — {names}",
  "drama.step3.missingAnchorsNotice":
    "Anchor reconciliation: {count} referenced asset(s) have no attached image yet ({names}) and will generate in Wave 1",
  "drama.l5.pass.pass1_information": "Pass 1 · Info",
  "drama.l5.pass.pass2_rhythm": "Pass 2 · Rhythm",
  "drama.l5.pass.pass3_immersion": "Pass 3 · Immersion",
} as const;

export const plainSceneHeading =
  /^(?:#{1,4}\s*)?(?:scene\s+(\d{1,4}(?:-\d{1,4})?)(?:[\s.:：·\-—]+(.*))?|(?:int|ext|int\/ext|i\/e)\.\s+(.*))$/iu;
export const propLine = /^(?:props?|key props?)\s*[:：]\s*(.*)$/iu;
export const locationLine = /^(?:location|setting|scene)\s*[:：]\s*(.*)$/iu;
export const sceneMetaTokens =
  /^(?:scene\s*\d+|int\.?|ext\.?|int\/ext\.?|i\/e\.?|day|night|dawn|dusk|morning|evening|continuous|later)$/iu;
export const shotFramingLabels =
  /^(?:shot|camera|visual|picture|action|framing|close-up|close up|extreme close-up|medium shot|wide shot|establishing shot|cu|ecu|mcu|ms|mls|ws|ews|pov)$/iu;
export const nonCharacterSpeakerLabels =
  /^(?:cast|characters|featured cast|subtitle|subtitles|caption|captions|super|title|time|location|setting|scene|props?|key props?|int|ext|note|notes|sfx|sound|audio|bgm|music|announcement|broadcast)$/iu;
export const csvHeaderKeywords = {
  scene: /^(?:scene|scene\s*(?:no|number|title))$/iu,
  shot: /^(?:shot|shot\s*(?:no|number|id)|#)$/iu,
  duration: /^(?:duration|length|seconds|duration\s*\(s\)|duration_ms)$/iu,
  speaker: /^(?:speaker|character|role)$/iu,
  dialogue: /^(?:dialogue|line|lines|speech|narration)$/iu,
  visual: /^(?:visual|visual\s*prompt|image\s*prompt|description|framing)$/iu,
  motion: /^(?:motion|motion\s*prompt|camera|action)$/iu,
  location: /^(?:location|setting)$/iu,
  props: /^(?:props?)$/iu,
  sound: /^(?:sound|sfx|audio|sound\s*cue|bgm)$/iu,
} as const;
