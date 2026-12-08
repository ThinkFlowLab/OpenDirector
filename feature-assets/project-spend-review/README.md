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

## 中文说明

录屏使用未填写价格的自托管图片模型，展示取消、接受未知费用、明确设置零单价后生成，以及修改价格后重新打开旧工程的过程。取消时没有新增任务或请求；接受未知费用与明确零单价分别发送一次请求。旧工程保留原来的未知费用，新工程记录零费用。图片来自本地测试服务，页面、请求适配、文件保存和费用记录使用实际应用流程。
