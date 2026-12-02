# Generate storyboard video with OpenDev

[中文](opendev-video.zh-CN.md)

In **Settings → Model connections → Video → Add service**, select **OpenDev video** and choose MAGI-2 or Seedance. Enter your OpenDev Credits API key and choose the model IDs available to your account.

| Preset | Base URL | Video protocol | Model ID |
| --- | --- | --- | --- |
| MAGI-2 | `https://api.openai-next.com` | `opendev_magi` | `magi-2` |
| Seedance | `https://api.openai-next.com/seedance/api/v3` | `volcengine` | For example, `doubao-seedance-2-0-260128`. Use **Add manually** for other IDs enabled on your account. |

Select the saved model in a storyboard video node, enter a prompt and generate. For a Seedance text-to-video request, leave the frames empty and use automatic resolution. You can preview a completed clip on the node and adopt it from the result history.

MAGI-2 requires a prompt of up to 15,000 characters and generates 1080p video in whole seconds from 4 to 30. Choose the aspect ratio and whether to generate audio. To guide the result, add up to 10 images, 5 videos and 5 audio files under **Reference media links**. Enter one public HTTPS URL per file, readable without a sign-in. Use links your provider can fetch and keep them available while the task is running. Local media connected to the canvas needs a public URL before you can use it as an OpenDev MAGI-2 reference.

OpenDirector keeps the returned MAGI-2 task ID for polling and recovery. When a result link expires, resuming the original task queries a fresh link. If submission times out before an ID is returned, check the OpenDev console for the original task before trying again, since a new submission can incur a new charge. OpenDev's documented MAGI-2 flow has no remote cancellation call. After stopping locally, check the provider console for the remote task.

Protocol references, accessed 2026-12-02. [MAGI-2 async tasks](https://labs.openai-next.com/docs/tasks#magi-2) · [Input files](https://labs.openai-next.com/docs/files) · [Seedance async tasks](https://labs.openai-next.com/docs/tasks#seedance-ark)
