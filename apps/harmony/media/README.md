# 4A／4B 媒体工具与验证素材

工具从 sources.json 固定源码构建，字体从 font.json 固定资源准备。payload 与 source-archives 为本机生成交付目录，不提交大型二进制；构建安装包时逐文件核对 manifest.json。公开源码归档随独立 DevEco 工程交付，供对应源码核对及重建。

FFmpeg 启用 libx264，因此本次工具按 GPL-2.0-or-later 分发，不能将其标为 LGPL-only。许可证随 payload/licenses 分发；字体采用 OFL-1.1。仅用于本阶段验证，不据此宣称产品发布合规审查已完成。

4A 的短编码／混音／字幕检查不是正式时间线 Job 验收，后者在 4C 完成。fixtures 为程序生成的画面和两路提示音，voice.wav 是旁白占位提示音，不是真人旁白或模型生成内容。


4B-codecs 配置增加 libwebp 1.6.0、LAME 3.100、libogg 1.3.6、libvorbis 1.3.7、Opus 1.5.2、libvpx 1.15.2；版本为本次固定构建版本，不表示最新版本。新增源归档固定 SHA-256，静态链接到工具，目标仍为 aarch64-linux-ohos。libvpx 先关闭 NEON/dotprod/i8mm/SVE/SVE2 与运行期 ISA 分派，优先建立可执行基线；不据此承诺编码速度。FFmpeg 无网络输入，素材来自应用内固定文件。

codec-fixtures 为程序生成的透明 WebP、三种提示音、带匹配闪光与提示音的 MP4/WebM。专项用实际裁剪、重编码、重解码及正式素材导入验证；输出是独立验证项目，尚不代表公共媒体编辑 Job 全链路完成。build_media_tools.py 默认仍为 4a，新增制品须明确 `--profile 4b-codecs`；先生成输入，再构建，manifest 会包含两组输入、工具、字体与许可。
