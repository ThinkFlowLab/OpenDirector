# Seed Audio 1.5 canvas follow-ups: visual evidence

- Base: `13f68426` (`origin/main` when captured)
- Candidate: comparisons and recordings were captured on candidate commits between `d711b3c2` and `23f116e0`; the storage-prerequisite capture is on `0a5b1266`. The final commits change the API exposure of `storageReady`, the storage-gate helper copy, and this evidence; no other captured screen depends on them.
- Project: `03052168-c90e-4bd7-a714-a95e2ab961ea` ("Untitled canvas")
- Capture: Chromium, zh-CN, same project and backend for both sides; comparison composites from 1440 x 900 screenshots, workflow recording 1280 x 800, video-link recording 1280 x 720

The "before" column runs the base tree; the "after" column runs the candidate. The dubbing and subtitle-node captures use the same nodes in both trees.

## Dubbing settings

Before, the composer shows native selects for operation, target and source language, and subtitle, all inline. After, the operation is a compact chip and a hover flyout keeps source, target and subtitle in the same language order with bare language names; the subtitle list is opened beside the panel. The redundant upload option is gone, and a generated source transcript is not offered as a target subtitle. The exclusion is authoritative: it reads `source_srt` results from the snapshot rather than the filename, so a renamed or replayed transcript is still excluded, and the backend rejects such a spec with `audio_subtitle_source`.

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

## Live public-link dubbing job

The link path was exercised against the provider, not only the mocked transport. A six-second speech clip was uploaded to object storage, a presigned URL was pasted into the link field, and the job completed: node `6982f627-28b7-44d0-8e13-6c2a6049b709`, job `9d960bc9-9b7d-5070-8969-6747c4afae26`, status `succeeded`. The result is a dubbed video with the English target SRT overlaid ("I'm Whale Girl!"), and the composer chip names the link host without exposing the signed URL.

![Public-link dubbing job succeeded](seed-audio-1-5-followups/link-job-success.png)

The actual output is committed for direct review: [dubbed-output.mp4](seed-audio-1-5-followups/dubbed-output.mp4) (776,873 bytes, 6.066 s, H.264 video + AAC audio) and the matching [dubbed-output.srt](seed-audio-1-5-followups/dubbed-output.srt). The connection for this run had complete object storage configured, so the artifacts show the dubbed audio/video and target subtitles, not the no-storage path.

Earlier direct-link attempts failed with `InvalidParameter`; a direct probe of the provider showed the cause was "No speech was detected in the input audio" in the test clips, not a URL-policy rejection. The successful job above uses a clip with speech.

## Seed voice library

The library entry under a Seed Audio voice is read-only: the six Ark presets, the account's registered voices, and a list of the voices that already exist. Create is disabled for this provider, and there is no upload, delete or preview action. The library lists the registered file voice (`课堂演示音色`) beside the presets.

![Seed Audio voice library](seed-audio-1-5-followups/seed-voice-library.png)

## Version history artifacts

A dubbing node's history keeps non-result outputs beside the versions instead of folding them into the primary list. Expanding the artifact section shows the generated source transcript (SRT and JSONL) and the target subtitle for the language (SRT and JSONL) separately from the five dubbing versions.

![Version history side artifacts](seed-audio-1-5-followups/version-artifacts.png)

## Output-video storage prerequisite

With a Seed Audio service that has no object storage, selecting a video source, switching the audio node to speech generation, and enabling the playable output shows the prerequisite note and disables submit:

![Output video storage prerequisite](seed-audio-1-5-followups/storage-required.png)

The disabled submit tooltip carries the same message:

![Blocked submit with the storage message](seed-audio-1-5-followups/storage-required-blocked.png)

The capture script asserted that the note reads `合成输出成片需要配置对象存储；请先在服务设置中配置，或关闭此选项。` and that the submit button is disabled before saving the screenshots. The service used a copied workspace with the Seed Audio service's `storage` block removed; the original account data was not modified.

## Fullscreen exit

The recording enters caption-frame fullscreen with captions on, hides the captions, then clicks exit; the script asserts `document.fullscreenElement === null` afterwards and saves the two stills.

[Fullscreen exit recording](seed-audio-1-5-followups/fullscreen-exit.webm)

[Captions with frame fullscreen](seed-audio-1-5-followups/fullscreen-captions.png) · [After exit](seed-audio-1-5-followups/fullscreen-exited.png)

## Workflow recording

The recording uses the candidate build and the project above. It selects an audio node and opens the voice menu, opens the dubbing flyout, selects the imported subtitle node (no generation composer), reloads the page, and reopens the audio node to show the saved voice selection.

[Workflow recording](seed-audio-1-5-followups/workflow.webm)

The second recording opens the public video-link field and shows the dubbing caption overlay in fullscreen, then toggles it off and on. The link-driven job itself is shown in the live job section above.

[Video link and captions recording](seed-audio-1-5-followups/video-link-captions.webm)
