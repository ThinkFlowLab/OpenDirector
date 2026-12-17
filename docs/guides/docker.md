# Docker deployment (D1)

[English](docker.md) · [简体中文](docker.zh-CN.md) · [Installation](installation.md) · [Back to README](../../README.md)

D1 provides a locally built Linux x86-64 OpenDirector image and a Compose template. The image contains the web workspace, API, bundled fonts, skills, bundled OpenCode, FFmpeg/ffprobe with `libx264`, and Git. Starting a container does not run `pip` or `npm`; after the image is built, restarting and editing works without internet access. Model services and remote downloads still need whatever network access they use.

## Scope and security defaults

- **Platform:** Linux x86-64 hosts with Docker Engine and Compose v2. The image runs as non-root UID/GID `10001:10001` with a read-only root filesystem. Only `/data` (the named volume) and `/tmp` (temporary `tmpfs`) are writable.
- **Access:** Compose publishes the port on host loopback only: `127.0.0.1:${OPENDIRECTOR_PORT:-8000}`. Other devices on the LAN cannot connect directly. The API still rejects non-loopback `Host` headers, cross-origin `Origin` headers, and requests without `X-OpenDirector-Request: 1`.
- **No user directories:** The default Compose file mounts only the private `opendirector-data` volume at `/data`; no home or media directory is mounted. LAN login, VPN access, and read-only NAS libraries are **N1** follow-up work, not D1.
- **Data volume:** `OPENDIRECTOR_ROOT=/data` stores `projects/` (project identities, commits, timeline revisions, assets, and results) and `.opendirector/` (settings, model configuration, sessions, locks, and catalog state). `models.json` may contain API keys in plaintext; protect and encrypt backups.
- **Ephemeral storage:** `HOME=/tmp` and temporary media/cache files live in the `/tmp` tmpfs and disappear when the container is recreated. The image code, web assets, fonts, and tools are read-only.
- **D1 limits:** No prebuilt registry image is published here; build locally. Arm64, browser-free background rendering, Chromium/server-side Motion rendering, local model runtimes/GPU, Docker-in-Docker, and built-in LAN authentication are outside D1. Timeline MP4 export runs in Chrome or Edge on the host browser.

## Build and first start

Build the image with the repository's wheel flow (`OPENDIRECTOR_RELEASE_WHEEL=1`, which runs `npm ci`, `npm run build`, and packages Web/API/skills/OpenCode). Build once while network access is available:

```sh
docker compose build
# or: docker build -t opendirector:local .
```

Start with Compose:

```sh
docker compose up -d --no-build
docker compose ps
curl --fail -H 'X-OpenDirector-Request: 1' http://127.0.0.1:8000/api/health
```

Open <http://127.0.0.1:8000> in Chrome or Edge. The default named volume is `opendirector-data`; the image pre-creates `/data` owned by `10001:10001`, and Docker initializes a fresh named volume with that ownership. To use a different host port:

```sh
OPENDIRECTOR_PORT=8080 docker compose up -d --no-build
```

The same variable sets both the host-published port and the container listener. To build a tagged version for upgrade/rollback:

```sh
docker build -t opendirector:0.1.8 .
OPENDIRECTOR_IMAGE=opendirector:0.1.8 docker compose up -d --no-build
```

If you replace the named volume with a host bind mount, create it explicitly, make it writable by UID/GID 10001 (for example `sudo chown 10001:10001 /path/to/data`), and mount it read-write at `/data`. The container fails closed at startup when `OPENDIRECTOR_ROOT` is missing, not a directory, not a real mountpoint, read-only, unwritable, or full; it never silently starts with an empty project library. The default Compose template does not declare bind mounts.

## Health, shutdown, and logs

The image and Compose template define a health check that requests `/api/health` with `X-OpenDirector-Request: 1`. Check it with:

```sh
docker compose ps
docker inspect --format '{{.State.Health.Status}}' "$(docker compose ps -q opendirector)"
docker compose logs -f opendirector
```

Stop normally with `docker compose stop` (or `docker compose down`, which keeps named volumes). The stop grace period is 30 seconds, longer than the API's 10-second graceful shutdown timeout, so an in-flight request can finish before the container is stopped. Never add `-v` to `down` unless you intentionally delete the project volume.

## Backup before upgrade

Stop the service first so the archive is consistent, then archive the volume. `tar` is included in the image:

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

Record the image tag or digest and the matching backup filename. Backups contain project data and may contain credentials from `.opendirector/models.json`; store them with restricted permissions. Keep the old image tagged (for example `docker tag opendirector:0.1.8 opendirector:rollback`) before switching to a newer image.

## Upgrade, restore, and rollback

**Upgrade while preserving the volume:**

1. Back up as above and note the old image tag.
2. Build or load the new image tag, for example `docker build -t opendirector:0.1.9 .`.
3. Start with the new image while keeping the same named volume:

   ```sh
   OPENDIRECTOR_IMAGE=opendirector:0.1.9 docker compose up -d --no-build
   ```

4. Wait for `healthy`, then open the workbench and confirm existing project IDs, timeline versions, assets, and results are present and open. The named volume is reused and is not removed by `docker compose down`.

**Restore a backup:**

Stop the service and restore into a fresh named volume first. This avoids overwriting live data and lets you switch back if the archive is wrong:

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

After verifying the restored project, either keep using the restored volume or restore it in place after stopping the container. Do not restore into `/data` while a container is running.

**Rollback to the previous image and matching backup:**

```sh
docker compose stop
OPENDIRECTOR_DATA_VOLUME=opendirector-data-restored \
OPENDIRECTOR_IMAGE=opendirector:rollback \
  docker compose up -d --no-build
```

If you restored in place, use the normal `opendirector-data` volume instead. Always pair the old image with a backup taken before the upgrade; an older image may not be compatible with data written by a newer version.

## Diagnostics

- **Port conflict:** `docker compose up` fails with a bind/port error when the host port is already in use. Stop the other process or choose another `OPENDIRECTOR_PORT`; OpenDirector also reports a clear port-conflict error before starting the API.
- **Missing volume:** a startup error names `/data` as not mounted and refuses to start. Check the `volumes` section and `docker volume ls`; do not remove the volume entry to bypass the check.
- **Unwritable or read-only volume:** check that a bind mount is read-write and owned by `10001:10001`, or that a named volume is readable/writable by UID 10001. Errors distinguish permission denied and read-only filesystems.
- **Disk full:** startup and save operations fail explicitly with a disk-full/storage error instead of silently dropping data. Free space (`docker system df`, clean old backups/images) and retry; existing project files are retained for recovery.
- **Offline restart:** after an image is present locally, `docker compose up -d --no-build` works without internet; if you disconnect the network, the container can restart with the same volume and serve the workbench. No packages are installed at container startup.

## Move from an existing local install

Stop the container, copy the old installation's `projects/` and `.opendirector/` into the named volume with a helper container (run as root or preserve ownership, then ensure `10001:10001` ownership), and start normally. Do not point the container at a live source checkout or user media directory. Keep a backup of the original data before copying.

## Verification

`scripts/ci/docker_smoke.sh` runs in the Release checks `docker` lane. It builds the image and verifies non-root/read-only execution, loopback-only publication, health and Host/Origin/header behavior, project/asset persistence across container recreation, offline `--network none` restart, missing and read-only volume failures, and a host port conflict. The lane uses temporary Docker resources and removes them afterward. It does not download real user media, run a real model service, or replace manual browser MP4 export acceptance on a Docker host.
