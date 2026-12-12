# Seed Audio 1.5 canvas follow-ups: visual evidence

- Base: `13f68426` (`origin/main` when captured)
- Candidate: the commit this evidence ships with; the PR Tested SHA names it
- Project: `03052168-c90e-4bd7-a714-a95e2ab961ea` ("Untitled canvas")
- Capture: Chromium, zh-CN, same project and backend for both sides; screenshots 1440 x 900, workflow recording 1280 x 800, video-link recording 1280 x 720

The "before" column runs the base tree; the "after" column runs the candidate. The dubbing and subtitle-node captures use the same nodes in both trees.

## Dubbing settings

Before, the composer shows native selects for operation, target and source language, and subtitle, all inline. After, the operation is a compact chip and a hover flyout keeps source, target and subtitle in the same language order with bare language names; the subtitle list is opened beside the panel. The redundant upload option is gone, and a generated source transcript is not offered as a target subtitle.

![Dubbing settings before and after](seed-audio-1-5-followups/before-after-dubbing.png)

## Public video link

Before, the composer only accepts a connected video node. After, a video-link chip opens a field for a public http(s) URL: direct media links are read by Ark, and page links are fetched by the service and re-hosted; intranet and local files stay on the connected-video path.

![Public video link before and after](seed-audio-1-5-followups/before-after-video-link.png)

## Dubbing captions

Before, a dubbing result plays the video without its target SRT. After, the target subtitle is overlaid on the playable video, and the controls expose a captions toggle; the recording opens the caption and hides it again.

![Dubbing captions before and after](seed-audio-1-5-followups/before-after-captions.png)

## Seed Audio voice

Before, a Seed Audio speech node has no voice control. After, the composer exposes the six Ark presets, the account's registered voices and the entry to the shared voice library; the selected voice is named on the chip.

![Seed Audio voice before and after](seed-audio-1-5-followups/before-after-voice.png)

## Imported subtitle node

Before, selecting an imported SRT text node also opens an agent generation composer whose result would replace the fixed subtitle. After, the node keeps its text window and inline editing but no generation composer.

![Imported subtitle node before and after](seed-audio-1-5-followups/before-after-subtitle-node.png)

## Workflow recording

The recording uses the candidate build and the project above. It selects an audio node and opens the voice menu, opens the dubbing flyout, selects the imported subtitle node (no generation composer), reloads the page, and reopens the audio node to show the saved voice selection.

[Workflow recording](seed-audio-1-5-followups/workflow.webm)

The second recording opens the public video-link field and shows the dubbing caption overlay in fullscreen, then toggles it off and on. It does not wait for a link-driven provider job; the direct-link and page-fetch request paths are covered by the mocked transport tests.

[Video link and captions recording](seed-audio-1-5-followups/video-link-captions.webm)
