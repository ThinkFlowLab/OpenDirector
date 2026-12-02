# 使用 OpenDev 生成分镜视频

[English](opendev-video.md)

打开 **设置 → 模型接入 → 视频 → 添加服务**，在 **OpenDev 视频** 中选择 MAGI-2 或 Seedance。填写 OpenDev Credits API Key，选择账号已开通的模型。

| 预设 | 服务地址 | 视频协议 | 模型 ID |
| --- | --- | --- | --- |
| MAGI-2 | `https://api.openai-next.com` | `opendev_magi` | `magi-2` |
| Seedance | `https://api.openai-next.com/seedance/api/v3` | `volcengine` | 示例 `doubao-seedance-2-0-260128`。账号开通的其他 ID 可通过 **手动添加** 填入。 |

回到分镜视频节点，选中已保存的模型，输入提示词后生成。使用 Seedance 纯文生视频时，首尾帧可以留空，分辨率选 **自动**。生成完成后，可在节点中预览，并从版本列表采用视频。

MAGI-2 要求填写提示词，最多 15,000 字。输出为 1080p，时长支持 4–30 秒整数，可选画幅及是否生成音频。在 **参考素材链接** 中，每个文件填写一条无需登录即可读取的公网 HTTPS 链接。最多可加 10 个图片链接、5 个视频链接和 5 个音频链接。链接需在任务运行期间保持可访问。画布上的本地素材需要先取得公网链接，才能作为 OpenDev MAGI-2 的媒体参考。

OpenDirector 保存 MAGI-2 的任务 ID 以便继续查询。结果链接过期后，恢复原任务可刷新下载地址。如果提交超时且未返回 ID，请先在 OpenDev 控制台核对原任务，再决定是否重试，因为新提交可能重复计费。OpenDev 的 MAGI-2 文档没有提供远程取消接口。本地停止后，请在服务控制台核对远程任务。

协议查阅于 2026-12-02。[MAGI-2 异步任务](https://labs.openai-next.com/docs/tasks#magi-2) · [输入文件要求](https://labs.openai-next.com/docs/files) · [Seedance 异步任务](https://labs.openai-next.com/docs/tasks#seedance-ark)
