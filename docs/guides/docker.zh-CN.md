# Docker 容器化部署（D1）

[English](docker.md) · [简体中文](docker.zh-CN.md) · [安装指南](installation.zh-CN.md) · [返回首页](../../README.zh-CN.md)

D1 提供一个可在本地构建的 Linux x86-64 OpenDirector 镜像和 Compose 模板。镜像内置 Web 工作台、API、字体、技能、内置 OpenCode、带 `libx264` 的 FFmpeg/ffprobe 以及 Git。容器启动时不会运行 `pip` 或 `npm`；镜像构建完成后，断开外网仍可重启、打开工作台和继续剪辑。模型服务和远程下载仍按其自身需要访问网络。

## 范围与安全默认值

- **平台：** Linux x86-64 主机，需安装 Docker Engine 与 Compose v2。镜像以非 root 的 UID/GID `10001:10001` 运行，根文件系统只读。只有 `/data`（命名卷）与 `/tmp`（临时 `tmpfs`）可写。
- **访问：** Compose 只把端口发布到宿主机回环：`127.0.0.1:${OPENDIRECTOR_PORT:-8000}`，局域网其他设备不能直连。API 继续拒绝非回环 `Host`、跨站 `Origin` 以及缺少 `X-OpenDirector-Request: 1` 的请求。
- **不挂载用户资料：** 默认 Compose 只把私有卷 `opendirector-data` 挂载到 `/data`，不挂载用户主目录或素材目录。局域网登录、VPN 和 NAS 只读片库属于后续 **N1**，不在 D1 范围内。
- **数据卷：** `OPENDIRECTOR_ROOT=/data` 保存 `projects/`（工程 ID、提交历史、时间线版本、素材与成片）以及 `.opendirector/`（设置、模型配置、会话、锁和目录数据库）。`models.json` 可能以明文保存 API Key，请保护并加密备份。
- **临时存储：** `HOME=/tmp` 以及临时媒体/缓存位于 `/tmp` tmpfs，重建容器后会丢失。镜像中的代码、前端产物、字体和工具保持只读。
- **D1 边界：** 本次不发布预构建镜像仓库镜像，请在本地构建。arm64、无浏览器后台渲染、Chromium/服务端 Motion 渲染、本地模型运行时/GPU、Docker-in-Docker 以及内置局域网鉴权不在 D1 范围内。时间线 MP4 导出由宿主机浏览器中的 Chrome 或 Edge 完成。

## 构建与首次启动

镜像复用仓库现有的 wheel 打包流程（`OPENDIRECTOR_RELEASE_WHEEL=1`，会运行 `npm ci`、`npm run build`，并打包 Web/API/技能/OpenCode）。请在可联网时构建一次：

```sh
docker compose build
# 或：docker build -t opendirector:local .
```

使用 Compose 启动：

```sh
docker compose up -d --no-build
docker compose ps
curl --fail -H 'X-OpenDirector-Request: 1' http://127.0.0.1:8000/api/health
```

用 Chrome 或 Edge 打开 <http://127.0.0.1:8000>。默认命名卷名为 `opendirector-data`；镜像预先创建归 `10001:10001` 所有的 `/data`，Docker 初始化全新命名卷时会继承该所有者。更换宿主机端口：

```sh
OPENDIRECTOR_PORT=8080 docker compose up -d --no-build
```

同一个变量同时设置宿主机发布端口和容器内监听端口。为升级/回退构建固定标签：

```sh
docker build -t opendirector:0.1.8 .
OPENDIRECTOR_IMAGE=opendirector:0.1.8 docker compose up -d --no-build
```

若用宿主机绑定目录代替命名卷，请显式创建目录、让 UID/GID 10001 可写（例如 `sudo chown 10001:10001 /path/to/data`），并以可写方式挂载到 `/data`。当 `OPENDIRECTOR_ROOT` 缺失、不是目录、不是真实挂载点、只读、不可写或磁盘已满时，容器会在启动前明确失败，绝不会静默以空工程库启动。默认 Compose 模板不声明宿主机绑定挂载。

## 健康检查、正常停机与日志

镜像与 Compose 模板都配置了健康检查，会携带 `X-OpenDirector-Request: 1` 请求 `/api/health`。可这样查看：

```sh
docker compose ps
docker inspect --format '{{.State.Health.Status}}' "$(docker compose ps -q opendirector)"
docker compose logs -f opendirector
```

正常停止使用 `docker compose stop`（或 `docker compose down`，后者会保留命名卷）。停机宽限为 30 秒，大于 API 的 10 秒优雅退出时限，进行中的请求可以完成后再退出容器。除非确实要删除工程数据卷，否则不要给 `down` 加 `-v`。

## 升级前备份

先停止服务以保证归档一致，再备份数据卷。镜像内已包含 `tar`：

```sh
mkdir -p backups
docker compose stop
docker run --rm --user 0:0 --entrypoint /bin/sh \
  -v opendirector-data:/data:ro \
  -v "$PWD/backups:/backup" \
  opendirector:0.1.8 \
  -c 'tar -C /data -czf /backup/opendirector-$(date +%Y%m%d-%H%M%S).tar.gz .'
sha256sum backups/opendirector-*.tar.gz
```

记录镜像标签或摘要以及匹配的备份文件名。备份包含工程数据，也可能包含 `.opendirector/models.json` 中的凭据；请限制备份访问权限。切换新镜像前保留旧镜像标签（例如 `docker tag opendirector:0.1.8 opendirector:rollback`）。

## 升级、恢复与回退

**保留数据卷升级：**

1. 按上文完成备份并记下旧镜像标签。
2. 构建或加载新镜像标签，例如 `docker build -t opendirector:0.1.9 .`。
3. 使用新镜像并保留同一命名卷启动：

   ```sh
   OPENDIRECTOR_IMAGE=opendirector:0.1.9 docker compose up -d --no-build
   ```

4. 等待状态变为 `healthy`，打开工作台核对已有工程 ID、时间线版本、素材和成片仍存在并可打开。`docker compose down` 不会删除数据卷。

**从备份恢复：**

先停止服务，优先恢复到新的命名卷，避免覆盖现有数据，也便于回退：

```sh
docker compose stop
docker volume create opendirector-data-restored
docker run --rm --user 0:0 --entrypoint /bin/sh \
  -v opendirector-data-restored:/data \
  -v "$PWD/backups:/backup" \
  opendirector:rollback \
  -c 'tar -C /data -xzpf /backup/<backup-file>.tar.gz'
OPENDIRECTOR_DATA_VOLUME=opendirector-data-restored \
OPENDIRECTOR_IMAGE=opendirector:rollback \
  docker compose up -d --no-build
```

确认恢复后的工程正常后，可以继续使用恢复卷，或在停止容器后原地恢复到原卷。不要在容器运行时覆盖 `/data`。

**回退到旧镜像与匹配备份：**

```sh
docker compose stop
OPENDIRECTOR_DATA_VOLUME=opendirector-data-restored \
OPENDIRECTOR_IMAGE=opendirector:rollback \
  docker compose up -d --no-build
```

若选择原地恢复，则使用普通 `opendirector-data` 卷。回退旧镜像时必须搭配升级前的备份；旧镜像未必兼容新版本写入的数据。

## 故障排查

- **端口冲突：** 宿主机端口被占用时 `docker compose up` 会以绑定/端口错误失败。关闭占用进程或更换 `OPENDIRECTOR_PORT`；OpenDirector 也会在启动 API 前明确报告端口冲突。
- **卷缺失：** 启动错误会指出 `/data` 未挂载并拒绝启动。检查 `volumes` 配置与 `docker volume ls`；不要为了绕过检查而删除卷条目。
- **卷不可写或只读：** 检查绑定挂载是否为可写且归 `10001:10001` 所有，或命名卷能否被 UID 10001 读写。错误会区分权限不足与只读文件系统。
- **磁盘已满：** 启动和保存都会明确失败并报告磁盘/存储错误，不会静默丢失数据。清理空间（`docker system df`、清理旧备份/镜像）后重试；原工程文件会保留以便恢复。
- **断网重启：** 本地已有镜像后，`docker compose up -d --no-build` 无需联网；断开外网仍可用同一数据卷重启并提供工作台。容器启动时不会安装任何软件包。

## 从现有本地安装迁移

停止容器后，用辅助容器把旧安装的 `projects/` 与 `.opendirector/` 复制进命名卷（使用 root 或保留所有权，并确保最终归 `10001:10001` 所有），再正常启动。不要把容器直接指向正在使用的源码目录或用户素材目录。复制前先备份原始数据。

## 验证

`scripts/ci/docker_smoke.sh` 在 Release checks 的 `docker` lane 运行。它会构建镜像，检查非 root/只读运行、仅回环发布、健康检查与 Host/Origin/请求头行为、重建容器后工程与素材保持、`--network none` 断网重启、缺失卷/只读卷失败以及宿主机端口冲突。该 lane 使用临时 Docker 资源并在结束时清理；它不下载真实用户素材、不调用真实模型，也不能替代在 Docker 主机上进行的人工浏览器 MP4 导出验收。
