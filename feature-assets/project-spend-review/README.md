# Unknown and confirmed-free prices

These recordings exercise the application code at `678fd4b1`. The reproduction scripts and evidence accompany the follow-up commit. They use the real API, browser, image adapter and project storage, with a loopback HTTP image fixture. They do not establish a real provider's billing behavior.

Previously, an unpriced self-hosted connection was assigned zero cost. Now it remains unknown. A confirmed-free service uses an explicit connection unit price of zero.

| Evidence | English | Chinese |
| --- | --- | --- |
| Complete flow | [Recording](unknown-and-free-en-US.webm) | [录屏](unknown-and-free-zh-CN.webm) |
| Unknown-price decision | [Screenshot](unknown-confirmation-en-US.png) | [截图](unknown-confirmation-zh-CN.png) |
| Explicit zero, completed call | [Screenshot](free-history-en-US.png) | [截图](free-history-zh-CN.png) |
| Original unknown history after changing the price and reopening | [Screenshot](unknown-history-reopened-en-US.png) | [截图](unknown-history-reopened-zh-CN.png) |

The flow starts with an unpriced self-hosted image model and a USD 1 confirmation threshold. Cancelling creates no job and sends no generation request. Accepting the unknown cost sends one request and saves one image; its cost remains unknown. Setting the connection price to zero then permits a new generation in a project with a USD 1 cap. That call records a calculated zero. Reopening both projects preserves their original histories, including the unknown cost of the earlier call.

The prompt is `Blue`. [The saved output](generated-blue.png) is a decodable 1024 × 1024 PNG. [The receipt](receipt.json) records the decisions, job and call identities, frozen prices, image fingerprint and actual HTTP request fields. Each locale sends exactly two requests: one explicitly approved unknown-price request and one explicit-zero request.

Run `tests/browser/spend_unknown_price.mjs` against `tests/browser/creation_server.py --http-generation-fixture --assistant-fixture` and the development web server. Set `CREATION_API_URL` and `CREATION_WEB_URL` to those services; set `CREATION_BROWSER_EVIDENCE` to an output directory to capture the recordings, screenshots and project snapshots. The browser script is included in the `extendedHttpFixture` manifest lane.

`tests/browser/project_spend.mjs` separately checks a three-image USD 1.20 batch, approval, cancellation, raising the project cap to USD 2.40, whole-pipeline cancellation and the CLI review link. Both scripts compare saved project records with the requests received by their HTTP fixtures.

## Media and saved costs

The following outputs and receipts exercise the current generation and tool services after the tool-lock correction. Requests use HTTP transport fixtures; audio is a test tone and video is a test pattern. These files demonstrate decoding, persistence, request parameters and spending records, not model quality or provider billing.

| Path | Saved output | Request and cost result |
| --- | --- | --- |
| Dynamic poster | [MP4](video/output-0.mp4), [receipt](video/receipt.json) | The request contains 124 frames at 24 fps. At USD 0.02 per output second, the quote is bounded by 124/24 seconds; the returned one-second clip settles at USD 0.02. A second request is cancelled remotely; its already-submitted charge remains unknown. |
| Speech recovery | [MP3](speech/output-0.mp3), [receipt](speech/receipt.json) | One speech submission, followed by download recovery after removing the model connection. The fixture reports seven characters, recorded at USD 0.07. Recovery does not submit speech again. |
| Reference music | [MP3](music/output-0.mp3), [receipt](music/receipt.json) | A 20-second reference is transcribed, then passed as a score to the music request with a 22-second limit. Approval precedes both requests. The two saved costs are USD 0.20 and USD 0.44. |
| Four-image editing | [PNG 1](edit/output-0.png), [PNG 2](edit/output-1.png), [PNG 3](edit/output-2.png), [PNG 4](edit/output-3.png), [receipt](edit/receipt.json) | An interruption after budget admission and before task publication is recovered. Four physical edit calls produce four saved outputs and four USD 0.40 records. |

Each receipt includes the pytest node ID, outgoing HTTP fields, output fingerprints and decoded metadata, and saved cost records. To regenerate it, add this directory to `PYTHONPATH`, set `SPEND_MEDIA_EVIDENCE` to an empty output directory, and run the selected node with `python -m pytest -p capture_spend_media`. The capture plugin only reads completed test state and observes mock HTTP requests.

## 中文说明

录屏使用未填写价格的自托管图片模型，展示取消、接受未知费用、明确设置零单价后生成，以及修改价格后重新打开旧工程的过程。取消时没有新增任务或请求；接受未知费用与明确零单价分别发送一次请求。旧工程保留原来的未知费用，新工程记录零费用。图片来自本地测试服务，页面、请求适配、文件保存和费用记录使用实际应用流程。

上表还提供视频、语音、参考音乐和四图编辑的实际保存文件与请求、费用记录。音视频内容为测试图案或音调，用于核查文件、请求参数、确认和恢复过程。动态海报按实际返回的一秒视频记录费用；语音恢复只重新下载；参考音乐分别记录转谱和作曲；编辑工具恢复后保留四次调用对应的四幅图片。
