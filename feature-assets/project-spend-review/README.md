# Project spending review evidence

## Open tool estimate refresh / 工具报价刷新

The application and regression are in `66ca3d14`. `project_spend.mjs` keeps a Dynamic Poster panel open while two independent image requests complete at USD 0.40 each. The tool itself is not submitted: its estimate remains USD 0.20, while the projected project total changes from USD 0.20 to USD 0.60 and then USD 1.00. Previously the panel kept the first total because spending changes did not advance the project-configuration revision.

The updated query follows project events. A completed USD 0.60 quote is deliberately held until the page displays USD 1.00; releasing it does not replace the current total. The saved prompt, model/resolution choices and source remain intact. Each locale has two completed image calls and two saved results; the four image references have the same verified bytes, provided as [the generated PNG](tool-estimate-generated.png). The application, HTTP adapters and project storage execute normally, with a loopback image response fixture.

| Evidence | English | Chinese |
| --- | --- | --- |
| Panel entry, cost changes and late response | [Recording](tool-estimate-refresh-en-US.webm) | [录屏](tool-estimate-refresh-zh-CN.webm) |
| Retained inputs and current total | [Screenshot](tool-estimate-refresh-en-US.png) | [截图](tool-estimate-refresh-zh-CN.png) |
| Project events, saved input, calls and output references | [Verified record](tool-estimate-refresh-en-US.json) | [核对记录](tool-estimate-refresh-zh-CN.json) |

中文：保持动态海报面板打开，让另一个节点完成两次各 0.40 美元的图片生成。海报本身没有提交，其预估仍为 0.20 美元；工程预计合计依次显示 0.20、0.60、1.00 美元，已发生的图片费用为 0.80 美元。测试延迟一条旧的 0.60 美元报价，确认它不会覆盖新的 1.00 美元；提示词、模型、清晰度、来源及两条费用记录保留。原版本不会因其他任务的费用变化刷新总价，新版本通过项目更新重新查询。录屏和截图来自同一实际流程，图片响应使用本机测试服务。

## Pipeline restart concurrency

The application and regressions are in `73a52222`. These checks use the actual API startup/shutdown sequence, saved project records and HTTP transport fixtures. Each restart creates a fresh API instance. The tests hold responses to observe dispatch at concurrency limits 1 and 2, including interruption after batch acceptance and before step-to-job links are saved.

| Flow | Saved evidence | Observed result |
| --- | --- | --- |
| Limit 1, acceptance saved before step links | [Receipt and outputs](restart-limit-1/receipt.json) | Three image calls execute one at a time. Original job and call IDs, inputs and prices survive restart; USD 1.80 is recorded once. |
| Limit 2, acceptance saved before step links | [Receipt and outputs](restart-limit-2/receipt.json) | Two requests enter together; the third enters after a response is released. The same three jobs complete with USD 1.80. |
| Completed image and known remote video | [Receipt and outputs](restart-existing-results/receipt.json) | The image is reused. The video is queried by its original remote ID and downloaded. Across both restarts there are only two generation POSTs, two outputs and USD 1.80. |

`test_pipeline_spend.py` also checks pause finishing the accepted batch before stopping the dependent step, cancellation sending no new requests and releasing reservations, ordinary batch recovery, and an unreadable pipeline retaining ownership of its jobs. The adjacent pipeline, generation-recovery and spending-failure suites were run. Windows checks also encountered denied pipeline-state reads; those failures remain recorded and the storage path is unchanged. No new hosted CI result or real-provider billing claim is made here.

To reproduce the artifacts, use the existing capture command below with `test_api_restart_keeps_admitted_pipeline_requests_under_its_limit` or `test_pipeline_restart_reuses_completed_image_and_known_remote_video`. The receipts link actual saved media and include HTTP request fields, frozen inputs and costs; concurrent entry and release order are asserted by the test's events.

中文：重启使用新的 API 实例。并发上限为 1 时逐个发送，为 2 时允许两个请求同时执行、第三个等待。整批费用已接受而步骤关联未保存时，也沿用原任务、输入和价格。三个图片请求各记 0.60 美元，重启不重复创建费用记录。另一个流程复用已完成图片，并使用原远端任务编号查询、下载视频，总共仅发送两次生成请求。暂停完成已接受批次再停止后续步骤；取消释放未发送调用；普通批次继续恢复。Windows 状态读取错误仍保留记录，本轮没有修改该读取实现。

## Cancellation, access and assistant costs

The follow-up application code is `3d38b420`. These workflows use the actual API, project storage and browser with loopback model responses. The desktop-sidebar check supplies the desktop bridge in the browser; it does not test a packaged desktop application.

| Workflow | English | Chinese |
| --- | --- | --- |
| Approval, cancellation, history, Chat/Canvas and desktop sidebar | [Recording](spend-review-en-US.webm), [chat screenshot](spend-pending-chat-en-US.png), [desktop screenshot](spend-desktop-agent-en-US.png) | [录屏](spend-review-zh-CN.webm), [对话截图](spend-pending-chat-zh-CN.png), [桌面侧栏截图](spend-desktop-agent-zh-CN.png) |
| Assistant pipeline, human approval and reload | [Recording](spend-agent-pipeline-en-US.webm), [screenshot](spend-agent-pipeline-en-US.png) | [录屏](spend-agent-pipeline-zh-CN.webm), [截图](spend-agent-pipeline-zh-CN.png) |
| Assistant tool, partial failure and retained costs | [Recording](spend-agent-tool-en-US.webm), [screenshot](spend-agent-tool-en-US.png) | [录屏](spend-agent-tool-zh-CN.webm), [截图](spend-agent-tool-zh-CN.png) |

`project_spend.mjs` opens the wallet from Chat, Canvas and the desktop-sidebar layout, including keyboard access and a 390-pixel window. Dismissing a review leaves it pending. Approval sends the quoted batch; cancellation sends no generation requests. Six completed image calls total USD 2.40; unused group work stays cancelled.

`spend_agent.mjs` submits through the assistant's tool gateway, waits for human approval and checks the original turn identity. A pipeline sends two image requests at USD 0.40 each. A video tool completes segmentation at USD 0.40, then receives a refusal on its depth request; the refused call and unused body-reconstruction reservation are released. The original turn displays USD 0.40 spent and zero reserved. Reload preserves the saved calls and the typed draft. The script checks the exact request paths, task states and ledger totals, including that the tool costs are visible without a generation job.

Run both scripts against `tests/browser/creation_server.py --http-generation-fixture --assistant-fixture` and its development web proxy, with `CREATION_API_URL`, `CREATION_WEB_URL` and `CREATION_BROWSER_EVIDENCE` configured. They are in the `extendedHttpFixture` lane. `test_pipeline_spend.py` controls cancellation before and after admission and preserves completed outputs; `test_spend_failures.py` distinguishes proven non-submission from unknown outcomes. These tests do not establish provider billing behavior.

中文：顶部费用入口在对话、画布和桌面侧栏打开时均可使用。关闭确认弹窗保留申请，重新打开后可以批准或取消。助手流水线批准后发送两次图片请求，原对话显示 0.80 美元。助手工具完成分割后，深度请求被明确拒绝，原对话仍显示已完成的 0.40 美元，未执行和明确未受理的预留释放。重新打开后费用和草稿保留。录屏采用本地模型响应；桌面布局通过浏览器中的桌面桥接配置检查。

## Unknown and confirmed-free prices

These recordings exercise the application code at `0dcadd92`. The reproduction scripts and evidence accompany the follow-up commit. They use the real API, browser, image adapter and project storage, with a loopback HTTP image fixture. They do not establish a real provider's billing behavior.

Previously, an unpriced self-hosted connection was assigned zero cost. Now it remains unknown. A confirmed-free service uses an explicit connection unit price of zero.

| Evidence | English | Chinese |
| --- | --- | --- |
| Complete flow | [Recording](unknown-and-free-en-US.webm) | [录屏](unknown-and-free-zh-CN.webm) |
| Unknown-price decision | [Screenshot](unknown-confirmation-en-US.png) | [截图](unknown-confirmation-zh-CN.png) |
| Explicit zero, completed call | [Screenshot](free-history-en-US.png) | [截图](free-history-zh-CN.png) |
| Original unknown history after changing the price and reopening | [Screenshot](unknown-history-reopened-en-US.png) | [截图](unknown-history-reopened-zh-CN.png) |
| Unknown call count under a project cap | [Screenshot](variable-call-cap-en-US.png), [receipt](variable-call-en-US.json) | [截图](variable-call-cap-zh-CN.png), [记录](variable-call-zh-CN.json) |

The flow starts with an unpriced self-hosted image model and a USD 1 confirmation threshold. Cancelling creates no job and sends no generation request. Accepting the unknown cost sends one request and saves one image; its cost remains unknown. Setting the connection price to zero then permits a new generation in a project with a USD 1 cap. That call records a calculated zero. Reopening both projects preserves their original histories, including the unknown cost of the earlier call.

The final recorded flow uploads a video and opens Video Blockout without editing its parameters. The tool estimate appears before submission. Tracking and camera reconstruction have explicit zero prices; body reconstruction has a USD 0.40 request price and an unknown call count. A USD 1 project cap prevents execution, explains the unknown total and permits cancellation. No tool task or model request is created; the source video remains available.

The prompt is `Blue`. [The saved output](generated-blue.png) is a decodable 1024 × 1024 PNG. [The receipt](receipt.json) records the decisions, job and call identities, frozen prices, image fingerprint and actual HTTP request fields. Each locale sends exactly two requests: one explicitly approved unknown-price request and one explicit-zero request.

Run `tests/browser/spend_unknown_price.mjs` against `tests/browser/creation_server.py --http-generation-fixture --assistant-fixture` and the development web server. Set `CREATION_API_URL` and `CREATION_WEB_URL` to those services; set `CREATION_BROWSER_EVIDENCE` to an output directory to capture recordings, screenshots and verified result summaries. The browser script is included in the `extendedHttpFixture` manifest lane.

`tests/browser/project_spend.mjs` separately checks a three-image USD 1.20 batch, approval, cancellation, raising the project cap to USD 2.40, whole-pipeline cancellation and the CLI review link. Both scripts compare saved project records with the requests received by their HTTP fixtures.

## Media and saved costs

These five workflows were captured again on clean application commit `63e94ff1297cdfb3e9a54de83806f6b40f7e59b0`, using Windows and Python 3.12.7. Each receipt records that execution revision, the capture time and a reproduction command. The checks compare the outgoing requests, saved outputs and cost records; all output hashes were verified, media decoded and scene JSON parsed. Responses use HTTP transport fixtures: audio is a test tone and video is a test pattern. These runs do not establish real-provider billing.

| Path | Saved output | Request and cost result |
| --- | --- | --- |
| Dynamic poster | [MP4](video/output-0.mp4), [receipt](video/receipt.json) | The request contains 124 frames at 24 fps. At USD 0.02 per output second, the quote is bounded by 124/24 seconds; the returned one-second clip settles at USD 0.02. A second request is cancelled remotely; its already-submitted charge remains unknown. |
| Video blockout | [MP4](blockout/output-0.mp4), [scene data](blockout/output-1.json), [receipt](blockout/receipt.json) | Accepting the unknown total permits the actual two body-reconstruction calls. Each records the frozen USD 0.40 rate even after the connection price changes. The unused next-call reservation is released. |
| Speech recovery | [MP3](speech/output-0.mp3), [receipt](speech/receipt.json) | One speech submission, followed by download recovery after removing the model connection. The fixture reports seven characters, recorded at USD 0.07. Recovery does not submit speech again. |
| Reference music | [MP3](music/output-0.mp3), [receipt](music/receipt.json) | A 20-second reference is transcribed, then passed as a score to the music request with a 22-second limit. Approval precedes both requests. The two saved costs are USD 0.20 and USD 0.44. |
| Four-image editing | [PNG 1](edit/output-0.png), [PNG 2](edit/output-1.png), [PNG 3](edit/output-2.png), [PNG 4](edit/output-3.png), [receipt](edit/receipt.json) | An interruption after budget admission and before task publication is recovered. Four physical edit calls produce four saved outputs and four USD 0.40 records. |

Each receipt includes the pytest node ID, outgoing HTTP fields, output fingerprints and decoded metadata, and saved cost records. To regenerate it, add this directory to `PYTHONPATH`, set `SPEND_MEDIA_EVIDENCE` to an empty output directory, and run the selected node with `python -m pytest -p capture_spend_media`. The capture plugin only reads completed test state and observes mock HTTP requests.

## 中文说明

录屏使用未填写价格的自托管图片模型，展示取消、接受未知费用、明确设置零单价后生成，以及修改价格后重新打开旧工程的过程。取消时没有新增任务或请求；接受未知费用与明确零单价分别发送一次请求。旧工程保留原来的未知费用，新工程记录零费用。图片来自本地测试服务，页面、请求适配、文件保存和费用记录使用实际应用流程。

上表五组流程已在干净的应用提交 `63e94ff1297cdfb3e9a54de83806f6b40f7e59b0` 上重新采集，环境为 Windows、Python 3.12.7。每份记录包含执行提交、采集时间和复现命令，并核对实际发送请求、保存结果及费用。输出文件已核对哈希、完成媒体解码或场景 JSON 解析。模型响应采用 HTTP 替身，音视频为测试图案或音调，不代表真实服务账单。动态海报按实际返回的一秒视频记录费用；语音恢复只重新下载；参考音乐分别记录转谱和作曲；编辑工具恢复后保留四次调用对应的四幅图片。

录屏末尾展示视频脱模：打开工具后直接显示预估；人体重建单价为 0.40 美元，但调用次数未知，工程上限阻止执行并说明原因。取消后来源视频保留，没有新增任务或模型请求。独立业务流程接受未知费用后完成两次人体重建，分别记录 0.40 美元，执行中修改单价不影响这次任务；未使用的下一次调用预留在结束后释放。
