# Generate images and video with ImagineArt

[中文](imagineart.zh-CN.md)

## Connect your account

1. Create an API key on the [ImagineArt platform](https://platform.imagine.art) and make sure the account has balance for the models below.
2. Open **Settings → Model connections → Image → Add service** (or the Video page) and select **ImagineArt**. Keep the official address `https://api.imagine.art/v1`.
3. Enter the API key and enable `imagineart-2.0` for images or `seedance-2.5` for video. The same key and connection can be reused on the other page, so one key covers both kinds.
4. Save the service and select the model explicitly in the generation picker when you want to use it.

The model list and output specifications are built-in declarations from the public model catalog. Loading them does not validate your key or submit a paid task.

## Images

`imagineart-2.0` generates from a prompt of up to 2,000 characters. Choose an aspect ratio (1:1, 16:9, 9:16, 4:3, 3:4, 3:2, 2:3, 21:9, 4:5 or 5:4); leaving it unset lets the service decide. Attach up to three reference images to edit instead: the request switches to the editing model, and the ratio can stay automatic to follow the source image. References must be valid JPEG, PNG, WebP or GIF files of at most 30 MB each.

## Video

`seedance-2.5` covers three modes through the same connection:

- **Text-to-video**: a prompt, an aspect ratio (16:9, 9:16, 1:1, 4:3, 3:4 or 21:9), 480P, 720P or 1080P, and a whole-second duration from 4 to 30 seconds.
- **First/last frames**: fill the first-frame slot, and optionally the last-frame slot. The first frame sets the aspect ratio.
- **Reference media**: up to 10 images and 10 WAV or MP3 audio clips guide the result. Each audio clip must be at least 2 seconds with a known duration, and the clips cannot exceed 20 seconds in total, so ten minimum-length clips fit. This is also the mode where generated audio can be turned off; text and frame modes always include it.

Prompts allow up to 2,000 characters in every mode. Video references are not part of this integration.

## How requests run

ImagineArt only accepts public HTTPS URLs for reference media, so local references upload to ImagineArt asset storage first and the processed URL is sent with the generation. The API key is only sent to `api.imagine.art`; the signed upload and download addresses never receive it.

Generations are asynchronous: OpenDirector submits, records the generation ID, then polls until it completes or fails. If the app restarts, a job with a known generation ID keeps polling the original task instead of submitting again. A submission whose outcome is unknown is not resent automatically; check the generation history on the ImagineArt platform before deciding. Completed files download into the project as assets and result candidates, because the returned URLs are signed and expire.

The API has no cancel endpoint. Stopping a job locally does not stop the remote generation or its billing.

## Official API references

- [API documentation](https://platform.imagine.art/docs)
- [Generations guide](https://docs.imagine.art/api/generations)
- [Model reference](https://docs.imagine.art/api/model-reference)
