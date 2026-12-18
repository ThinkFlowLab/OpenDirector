# Release tags and daily cuts

OpenDirector application releases use SemVer Git tags and a GitHub Release. Release readiness stays the go/no-go on [#7](https://github.com/ThinkFlowLab/OpenDirector/issues/7).

## Tag

Application tags are `vMAJOR.MINOR.PATCH`. Keep a single application release stream. Keep CalVer, date tags, and nightly tags out of it.

- Daily patch cuts stay on the current minor, `v0.N.x`.
- Every 14 days, cut the next minor (`v0.2.0`, `v0.3.0`, and so on). This page does not name a calendar date for the first `v0.2.0`.
- Bump MAJOR only when declaring a supported public product (`v1.0.0`).

`v0.1.0`, `v0.1.1`, and `v0.1.2` are the first tags on this line. Each published tag has a GitHub Release. In-tree version fields stay at the last cut until the next version-bump pull request lands.

A published tag is immutable and points at one `main` commit: the commit after the version-bump pull request merges. Do not retag. Do not create a floating `latest` git tag.

Pushing the tag starts [OpenDirector release](../../.github/workflows/desktop-release.yml). Wait for the verified installers, wheels, Docker image and pinned Compose file to be attached to the draft and for PyPI and GHCR publication to finish before publishing the GitHub Release. Notes are English and list the merges since the previous tag.

## Mirror releases to AtomGit

Publishing a GitHub Release also triggers [Mirror release to AtomGit](../../.github/workflows/mirror-release.yml) when the repository variable `GITCODE_RELEASE_ENABLED` is `true`. The workflow mirrors the release name, notes, prerelease/latest state and all assets to a project-controlled AtomGit repository. It pushes the GitHub tag to AtomGit when AtomGit does not already have it, then verifies that the AtomGit tag points to the same commit as the GitHub tag. Missing assets are downloaded from GitHub and uploaded directly to AtomGit. Existing assets with a matching size and digest are skipped; an existing attachment with a different size or digest fails the run.

The English page keeps GitHub download links. Once the mirror is enabled, the Chinese page uses AtomGit download links for official installers; the pinned test release fallback stays on GitHub. After a successful mirror of the latest stable release, the mirror workflow starts a Website run on `main`. While the mirror is enabled, the Website workflow skips its own release-triggered refresh so the Chinese page is not published before the AtomGit assets exist.

Set up the mirror once:

1. Create or import a public repository on AtomGit and import the GitHub repository. A Pull mirror is optional: the workflow pushes each release tag that AtomGit does not already have. The workflows default to `Allen23333/OpenDirector`; override the target with repository variables `GITCODE_OWNER` and `GITCODE_REPO`. The API base defaults to `https://api.gitcode.com/api/v5` and can be overridden with `GITCODE_API_URL`.
2. Create an AtomGit access token with write access to that repository and save it as the Actions secret `GITCODE_TOKEN`.
3. Set the repository variable `GITCODE_RELEASE_ENABLED` to `true`.

Merge the workflow changes before enabling the mirror. After merging, create the AtomGit repository and token, set the variable, and manually run the workflow for the current latest release. Until that run succeeds, the deployed website keeps its existing download links.

The AtomGit repository must exist before the workflow can publish assets there. The workflow pushes the release tag itself; if the tag already exists at a different commit or the push fails, the run stops. Check the repository and token permissions, then run **Actions > Mirror release to AtomGit > Run workflow** with the release tag. Use the same manual run to backfill an older release or retry after a failed upload. A dry run prints the release payload and file list without writing to AtomGit. The workflow uses only the AtomGit token and needs no object storage or additional cloud service.

### AtomGit 镜像发布

仓库变量 `GITCODE_RELEASE_ENABLED` 为 `true` 时，发布 GitHub Release 还会触发 [Mirror release to AtomGit](../../.github/workflows/mirror-release.yml)。它把 Release 标题、正文、预发布/最新状态和全部附件镜像到项目可控的 AtomGit 仓库。AtomGit 没有对应 tag 时，流程会先推送 GitHub 的 tag，再核对 AtomGit tag 与 GitHub 标签指向同一 commit。缺失的附件从 GitHub 下载后直接上传到 AtomGit；已存在且大小和摘要一致的附件会跳过，同名附件的大小或摘要不一致时流程失败。

英文页继续使用 GitHub 下载链接。启用镜像后，中文页的官方安装包使用 AtomGit 下载链接，固定的测试版回退链接仍指向 GitHub。最新稳定版同步成功后，镜像 workflow 会在 `main` 上启动一次 Website；镜像启用期间，Website 会跳过自身由 Release 触发的刷新，避免 AtomGit 附件尚未就绪时发布中文页。

首次配置镜像：

1. 在 AtomGit 创建或导入一个公开仓库并导入 GitHub 仓库。Pull mirror 是可选的：workflow 会推送 AtomGit 尚未拥有的 Release tag。workflow 默认目标是 `Allen23333/OpenDirector`；可以用仓库变量 `GITCODE_OWNER` 和 `GITCODE_REPO` 覆盖。API 地址默认是 `https://api.gitcode.com/api/v5`，可用 `GITCODE_API_URL` 覆盖。
2. 创建一个对该仓库有写权限的 AtomGit 访问令牌，保存为 Actions secret `GITCODE_TOKEN`。
3. 将仓库变量 `GITCODE_RELEASE_ENABLED` 设为 `true`。

先合入 workflow 改动再启用镜像。合入后创建 AtomGit 仓库和令牌，设置变量，再手动对当前最新 Release 运行一次镜像。这次运行成功前，线上官网保持原有下载链接。

流程发布附件前，AtomGit 仓库必须已经存在。workflow 会自行推送 Release tag；如果同名 tag 指向不同 commit 或推送失败，流程停止。检查仓库和令牌权限后，在 **Actions > Mirror release to AtomGit > Run workflow** 中填入 Release tag 重新运行。也可以用同样的手动运行回填旧版本或重试失败的上传。dry run 只打印 Release 内容和文件清单，不写入 AtomGit。流程只使用 AtomGit 令牌，不需要对象存储或其他云服务。

## Publish the Python wheels

```mermaid
flowchart LR
    A["Protected application tag on main"] --> B["Build wheels and desktop installers"]
    B --> C["Upload wheels to TestPyPI"]
    C --> D["Install and test from TestPyPI"]
    D --> E["Attach installers, wheels and hashes to draft"]
    E --> F["Upload the same wheels to PyPI"]
```

- A repository admin protects the application release tags and sets the Actions secrets `TEST_PYPI_API_TOKEN` and `PYPI_API_TOKEN`. Scope each token to `opendirector` on its own index once the project exists there.
- Wheels follow the version in `pyproject.toml`. The release builds for macOS 15+ Apple Silicon, Windows x64, and glibc 2.35+ Linux x86-64. On each platform the workflow checks TestPyPI installation on Python 3.11 and 3.12, using PyPI for dependencies. It trims a short video with external FFmpeg and checks the H.264 output with ffprobe. Installers and wheels have SHA-256 files in the draft release.
- If an upload fails, rerun the failed jobs so they reuse the built wheels. The upload checks all existing release files that match the wheel set before sending missing wheels. A matching hash is skipped. A different hash or yanked file stops the upload.
- If verification needs a fix on main after TestPyPI staging, dispatch OpenDirector release from main with the existing tag and the original tag-push run ID in source-run-id. Use a completed run with successful tag, installer and TestPyPI jobs and unexpired artifacts. The workflow checks the tag commit and reuses the original installers and wheels. The install matrix, draft attachment and production upload all check the same TestPyPI wheel hashes. Leave source-run-id empty for an installer-only manual run.

### Python wheel 发布

- 管理员保护主程序的正式标签，并在 Actions Secrets 设置 `TEST_PYPI_API_TOKEN` 和 `PYPI_API_TOKEN`。各索引上的项目创建后，把 token 权限收窄到 `opendirector`。
- wheel 版本取自 `pyproject.toml`。首批构建 macOS 15+ Apple Silicon、Windows x64 和 glibc 2.35+ Linux x86-64。各平台用 Python 3.11 和 3.12 从 TestPyPI 试装，依赖从 PyPI 安装。试装时用外部 FFmpeg 裁剪短片，再用 ffprobe 核验 H.264 输出。通过后，桌面安装包、wheel 和 SHA-256 一起附到 GitHub Release 草稿，同一批 wheel 再上传正式 PyPI。
- 上传失败时重跑失败作业，复用原 wheel。已上传文件的哈希一致就跳过，发现冲突或文件已被撤回就停止。PyPI 上传成功后再发布 GitHub Release。
- 如果 wheel 已上传 TestPyPI，安装验证仍需在 main 修复，从 main 手动运行 OpenDirector release，填写现有 tag，并在 source-run-id 中填写原 tag push 的运行 ID。原运行须已结束，标签检查、安装包和 TestPyPI 任务须通过，产物须仍在保留期内。补发会核对标签提交，复用原安装包和 wheel。安装矩阵、草稿附件和正式上传都核对同一份 TestPyPI wheel 哈希。只补桌面安装包时留空 source-run-id。

## Publish the Docker image and Compose file

- Pushing an official application tag also builds the Linux amd64 image once, runs the existing Docker smoke check on that image, and packages the tested image, recovery receipt and Compose template as a reusable workflow artifact. Pull requests only build and smoke with read-only permissions; only the official publish job can write to GHCR. A blank-`source-run-id` dispatch remains installer-only and skips the Docker build and publish jobs.
- The D1.2 release path consumes the pull-only root `docker-compose.yml` template introduced by D1.1 (#1022). The template must be present, pull-only and renderable before any GHCR push; until #1022 is merged the repository keeps the source-build `compose.yaml`, and tag packaging fails clearly with the #1022 dependency instead of publishing an immutable tag. D1.2 does not maintain a second template.
- Version tags are immutable. Before pushing, the workflow queries GHCR: a missing tag is pushed, an existing tag with the same image content is reused, and an existing tag with different content fails without overwriting it. A retry or backfill reuses the original tag-push build/smoke artifact and receipt instead of rebuilding. Rerun failed jobs in the original run, or dispatch OpenDirector release from `main` with the existing tag and the original tag-push run ID in `source-run-id`. Legacy source runs without the Docker build job skip only the Docker path, so installer, wheel and TestPyPI recovery still work.
- Normal tag attachment remains draft-only and fails if a release was already published. Explicit source-run recovery/backfill may update a published release, but still skips assets with matching digests, fails conflicts before writing, and never uses `--clobber`. The release attaches `docker-compose.yml` pinned to `ghcr.io/thinkflowlab/opendirector:vX.Y.Z@sha256:<digest>` and its `.sha256` file, and updates the release notes idempotently with the image address, version, digest and `docker compose up -d`.
- The version image is pushed while the GitHub Release is still a draft. Only publishing a non-draft, non-prerelease strict `vX.Y.Z` Release advances the GHCR `latest` tag, and only when that version is not older than the highest published stable SemVer release. Before updating `latest`, the workflow verifies the release's pinned Compose asset, checksum and Docker notes against the GHCR version-tag digest. Promotion jobs share one global `ghcr-latest` concurrency lock and recheck the highest stable release before writing. Drafts, prereleases, older backfills, failed retries and same-digest reruns never move `latest`; rerunning the release-published job is idempotent.

### Administrator setup for the Docker release

1. Protect the application release tags and allow `GITHUB_TOKEN` packages write on the official release job; the workflow declares `packages: write` only on `publish-docker` and `promote-latest`.
2. Publish the first Docker version once to create the GHCR package. In the repository's Packages settings, open `opendirector`, choose **Package settings → Change visibility → Public**, and confirm the package is public. Anonymous pulls fail until this one-time prerequisite is complete.
3. On a clean host without `docker login`, verify anonymous access to a published version and its pinned digest, then start from the release `docker-compose.yml`:

```sh
docker logout ghcr.io
docker pull ghcr.io/thinkflowlab/opendirector:vX.Y.Z@sha256:<digest>
docker compose up -d --wait
```

Repository tests cover draft-release lookup, dispatch and recovery conditions, digest preflight, template validation before push, token refresh after a 401, the latest guard and release-asset consistency, global promotion serialization, Compose rendering and checksums, recovery receipts, and release asset and notes handling with fixtures and fakes. They do not run a live GHCR push, an anonymous clean-host pull or a real tag release drill; verify those with the administrator prerequisites above on an actual release.

### 发布 Docker 镜像与 Compose 文件

- 推送官方应用标签时还会构建一次 Linux amd64 镜像，在该镜像上执行现有 Docker 冒烟检查，并将已测试镜像、恢复回执和 Compose 模板打包为可复用工作流产物。PR 只以只读权限构建和冒烟；只有官方发布作业拥有写入 GHCR 的权限。`source-run-id` 留空的手动运行仍是仅补安装包，会跳过 Docker 构建和发布作业。
- D1.2 发布路径使用 D1.1（#1022）引入的根目录只拉取 `docker-compose.yml` 模板。任何 GHCR 推送前都要求模板存在、只拉取且可渲染；在 #1022 合入前，仓库仍保留用于源码构建的 `compose.yaml`，标签打包会因缺少发布模板及 #1022 依赖而明确失败，不会发布不可变版本标签。D1.2 不维护第二份模板。
- 版本标签不可覆盖。推送前工作流先查询 GHCR：标签不存在才推送；已存在且镜像内容一致则复用；已存在但内容不同则直接失败，不覆盖原标签。重试或补发复用原标签推送构建和冒烟产物及回执，不重新构建。可重跑原运行中的失败作业，或从 `main` 手动运行 OpenDirector release，填写现有标签及原标签推送运行 ID 到 `source-run-id`。没有 Docker 构建作业的旧源运行只跳过 Docker 路径，安装包、wheel 和 TestPyPI 恢复仍可使用。
- 普通标签附件仍只允许写入草稿 Release，已发布 Release 会失败。显式 source-run 恢复/补发可更新已发布 Release，但仍跳过摘要一致的附件、在写入前拒绝冲突且不使用 `--clobber`。Release 附件包含固定指向 `ghcr.io/thinkflowlab/opendirector:vX.Y.Z@sha256:<digest>` 的 `docker-compose.yml` 及其 `.sha256`，并幂等更新 Release 说明，列出镜像地址、版本、摘要和 `docker compose up -d`。
- 版本镜像在 GitHub Release 仍为草稿时推送。只有公开发布非草稿、非 prerelease 的严格 `vX.Y.Z` Release，且版本不旧于已发布稳定版中的最高 SemVer 时，才推进 GHCR 的 `latest` 标签。更新 `latest` 前会核对 Release 中固定的 Compose 附件、校验和与 Docker 说明均匹配 GHCR 版本标签摘要。所有推进任务共用全局 `ghcr-latest` 并发锁，并在写入前重新核对最高稳定版。草稿、预发布、旧版补发、失败重试和同摘要重跑都不会移动 `latest`；重跑 release published 作业是幂等的。

#### Docker 发布的管理员前置设置

1. 保护应用发布标签，并允许官方发布作业使用 `GITHUB_TOKEN` 的包写入权限；工作流只在 `publish-docker` 和 `promote-latest` 声明 `packages: write`。
2. 先发布一次 Docker 版本以创建 GHCR 包。在仓库的 Packages 设置中打开 `opendirector`，选择 **Package settings → Change visibility → Public** 并确认包公开。完成这项一次性前置前，匿名拉取会失败。
3. 在未登录 `docker login` 的干净主机上验证已发布版本及其固定摘要可匿名拉取，再用 Release 中的 `docker-compose.yml` 启动：

```sh
docker logout ghcr.io
docker pull ghcr.io/thinkflowlab/opendirector:vX.Y.Z@sha256:<digest>
docker compose up -d --wait
```

仓库测试使用 fixture 和替身覆盖草稿 Release 查询、手动分发与恢复条件、摘要预检、推送前模板校验、401 后刷新令牌、latest 守卫与 Release 附件一致性、全局推进串行化、Compose 渲染与校验和、恢复回执以及 Release 附件与说明处理。测试未执行真实 GHCR 推送、干净主机匿名拉取或真实标签发布演练；需完成上述管理员前置后在实际发布中验证。

## Publish the DSH plugin on npm

```mermaid
flowchart LR
    A["Plugin release tag on main"] --> B["Pack and test on DSH"]
    B --> C["CI publishes to npm next"]
    C --> D["Verify installation from next"]
    D -->|Pass| E["CI sets npm latest in the same run"]
```

1. In [npm package settings](https://www.npmjs.com/package/dsh-opendirector/access), add a GitHub Actions Trusted Publisher for `ThinkFlowLab/OpenDirector` and workflow `dsh-npm-release.yml`. Leave **Environment name** empty. Enable **Allow npm publish** and **Allow npm dist-tag**.
2. Bump the version in `plugins/deepseek-harness/package.json` and its lockfile. Tag the release commit on `main` with the matching version, such as `dsh-opendirector-v0.1.0`, and push the tag. [DSH npm release](../../.github/workflows/dsh-npm-release.yml) runs the whole release automatically.

Actions tests the tarball on DSH `0.2.2-rc.1` and `0.2.2-rc.5`, publishes it to `next` using OIDC, then installs `dsh-opendirector@next` from npm on both versions. After both installs and the integrity check pass, Actions updates `latest` in the same run. If either install fails, `latest` stays on the previous release.

### DSH 插件发布

1. 在 [npm 包设置](https://www.npmjs.com/package/dsh-opendirector/access) 添加 GitHub Actions Trusted Publisher，填写 `ThinkFlowLab/OpenDirector` 和 `dsh-npm-release.yml`，**Environment name** 留空。勾选 **Allow npm publish** 和 **Allow npm dist-tag**。
2. 更新 `plugins/deepseek-harness/package.json` 和锁文件里的版本。在 `main` 的发布提交上打对应标签，例如 `dsh-opendirector-v0.1.0`，然后推送标签。[DSH npm release](../../.github/workflows/dsh-npm-release.yml) 会自动跑完整个发布流程。

Actions 在 DSH `0.2.2-rc.1` 和 `0.2.2-rc.5` 试装 tarball，通过 OIDC 发布到 `next`，再用两个 DSH 版本从 npm 试装 `dsh-opendirector@next`。两次试装和完整性检查通过后，同一次运行自动更新 `latest`。任一次试装失败，`latest` 继续指向上一版。

## When to cut

Do not tag every merge. One cut covers that day's landed work: a version-bump pull request, then one tag.

Cut around 04:00 Asia/Shanghai, after the nightly that starts at about 02:00 Asia/Shanghai (`0 18 * * *` UTC in [`nightly.yml`](../../.github/workflows/nightly.yml)). A daily patch runs only when `main` has merges since the previous tag and both of these are green:

- [Release checks](../../.github/workflows/release-checks.yml)
- the last nightly `gate-parity` lane

Skip that morning's patch when there are no merges, or when that gate is red or still running. The advisory nightly lanes `browser-production`, `browser-extended`, and `perf-outputs` do not block. What each nightly lane covers stays in the [validation guide](validation.md).

Nightly CI is a gate, not a public release. It does not create a tag.

## Minor every 14 days

Every 14 days, the ~04:00 Asia/Shanghai cut is a minor ("big release"): `v0.(N+1).0`, not another patch. Use the same version-field alignment and an English GitHub Release. Daily patches then continue on the new minor.

If the gate is red or still running when that minor is due, delay the minor until the gate is green. Do not skip the minor, and do not cut it while the gate is red. The next green cut while a minor is waiting is that minor, not a patch.

## Version-bump pull request

Align the same fields as [#248](https://github.com/ThinkFlowLab/OpenDirector/pull/248) and [#204](https://github.com/ThinkFlowLab/OpenDirector/pull/204):

| Field | Where |
| --- | --- |
| npm package and lockfile | `package.json`, `package-lock.json` |
| Python distribution | `pyproject.toml` |
| Local API OpenAPI version | `apps/api/src/opendirector_api/main.py` (`FastAPI` `version`) |
| DeepSeek ACP `clientInfo` | `packages/core/src/opendirector/agent/deepseek.py` |
| Claude plugin manifest | `packages/core/src/opendirector/agent/native.py` (the `version` written into `.claude-plugin/plugin.json`) |

On every other change, leave these fields at the last cut. Tag the `main` commit after this pull request merges.

## Later installable nightlies

If installable nightlies are added later, publish them as GitHub prereleases (for example `v0.1.3-nightly.YYYYMMDD`) and keep the repository's latest release on the public SemVer tag. Prereleases stay off the public tag stream.
