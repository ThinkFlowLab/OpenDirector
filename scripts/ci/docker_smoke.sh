#!/usr/bin/env bash
# Build the OpenDirector image and exercise the D1 Docker deployment contract.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT"

command -v docker >/dev/null
command -v python3 >/dev/null
docker info >/dev/null
docker compose version >/dev/null

SUFFIX="smoke-$$-$(date +%s)"
export COMPOSE_PROJECT_NAME="opendirector-docker-${SUFFIX}"
export OPENDIRECTOR_IMAGE="opendirector:docker-${SUFFIX}"
export OPENDIRECTOR_DATA_VOLUME="opendirector-data-${SUFFIX}"
export OPENDIRECTOR_PORT="${OPENDIRECTOR_DOCKER_SMOKE_PORT:-$(python3 - <<'PY'
import socket
with socket.socket() as listener:
    listener.bind(("127.0.0.1", 0))
    print(listener.getsockname()[1])
PY
)}"
PORT="$OPENDIRECTOR_PORT"
TMP="$(mktemp -d)"
OFFLINE_CONTAINER="opendirector-offline-${SUFFIX}"
LISTENER_PID=""
PROJECT_ID=""

cleanup() {
    local status=$?
    if [ "$status" -ne 0 ]; then
        docker compose logs --no-color opendirector 2>/dev/null | tail -n 200 || true
    fi
    if [ -n "$LISTENER_PID" ]; then
        kill "$LISTENER_PID" 2>/dev/null || true
        wait "$LISTENER_PID" 2>/dev/null || true
    fi
    docker rm -f "$OFFLINE_CONTAINER" >/dev/null 2>&1 || true
    docker compose down --remove-orphans >/dev/null 2>&1 || true
    docker volume rm "$OPENDIRECTOR_DATA_VOLUME" >/dev/null 2>&1 || true
    rm -rf "$TMP"
    trap - EXIT
    exit "$status"
}
trap cleanup EXIT

container_id() {
    docker compose ps -q opendirector
}

wait_healthy() {
    local cid="$1"
    for _ in $(seq 1 120); do
        local status
        status="$(docker inspect --format '{{if .State.Health}}{{.State.Health.Status}}{{else}}{{.State.Status}}{{end}}' "$cid" 2>/dev/null || true)"
        if [ "$status" = "healthy" ]; then
            return 0
        fi
        if [ "$status" = "exited" ] || [ "$status" = "dead" ]; then
            echo "container exited before becoming healthy" >&2
            docker logs "$cid" >&2 || true
            return 1
        fi
        sleep 1
    done
    echo "timed out waiting for container health" >&2
    docker logs "$cid" >&2 || true
    return 1
}

http_probe() {
    python3 - "$PORT" "$1" "$2" <<'PY'
import http.client
import sys

port, path, headers = int(sys.argv[1]), sys.argv[2], sys.argv[3]
connection = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
request_headers = {}
if headers:
    for item in headers.split("|"):
        name, value = item.split(":", 1)
        request_headers[name.strip()] = value.strip()
connection.request("GET", path, headers=request_headers)
response = connection.getresponse()
body = response.read()
connection.close()
print(response.status)
if path == "/api/health" and response.status == 200:
    print(body.decode("utf-8"))
PY
}

assert_project() {
    local output="$1"
    python3 - "$output" "$PROJECT_ID" <<'PY'
import json
import sys

path, project_id = sys.argv[1], sys.argv[2]
value = json.load(open(path, encoding="utf-8"))
assert value["project"]["id"] == project_id, value["project"]
assert value["project"]["name"] == "Docker smoke", value["project"]
assert len(value["assets"]) == 1 and value["assets"][0]["name"] == "smoke.txt"
assert len(value["canvasItems"]) == 1, value["canvasItems"]
print(json.dumps({
    "project": value["project"],
    "assets": value["assets"],
    "canvasItems": value["canvasItems"],
}, ensure_ascii=False, sort_keys=True))
PY
}

echo "== docker build =="
docker build --tag "$OPENDIRECTOR_IMAGE" .
[ "$(docker image inspect --format '{{.Config.User}}' "$OPENDIRECTOR_IMAGE")" = "10001:10001" ]
[ -z "$(docker image inspect --format '{{json .Config.Volumes}}' "$OPENDIRECTOR_IMAGE" | sed 's/^null$//')" ]

echo "== compose start, loopback-only port and health =="
docker compose up -d --no-build
CID="$(container_id)"
[ -n "$CID" ]
wait_healthy "$CID"
[ "$(http_probe /api/health 'X-OpenDirector-Request:1' | head -n 1)" = "200" ]
[ "$(http_probe /api/health '')" = "403" ]
[ "$(http_probe /api/health 'X-OpenDirector-Request:1|Host:untrusted.example')" = "403" ]
[ "$(http_probe /api/health 'X-OpenDirector-Request:1|Origin:https://untrusted.example')" = "403" ]
[ "$(http_probe / '')" = "200" ]

echo "== non-root, read-only root, loopback publication and no user mounts =="
[ "$(docker inspect --format '{{.Config.User}}' "$CID")" = "10001:10001" ]
[ "$(docker compose exec -T opendirector id -u)" = "10001" ]
[ "$(docker compose exec -T opendirector id -g)" = "10001" ]
[ "$(docker inspect --format '{{.HostConfig.ReadonlyRootfs}}' "$CID")" = "true" ]
[ "$(docker port "$CID" "$PORT/tcp")" = "127.0.0.1:$PORT" ]
if docker compose exec -T opendirector sh -c 'touch /usr/local/bin/opendirector-write-test' >/dev/null 2>&1; then
    echo "read-only root filesystem accepted a write" >&2
    exit 1
fi
docker inspect --format '{{json .Mounts}}' "$CID" > "$TMP/mounts.json"
python3 - "$TMP/mounts.json" <<'PY'
import json
import sys

mounts = json.load(open(sys.argv[1], encoding="utf-8"))
destinations = {item["Destination"]: item for item in mounts}
assert set(destinations) == {"/data", "/tmp"}, destinations
assert destinations["/data"]["Type"] == "volume", destinations["/data"]
assert destinations["/tmp"]["Type"] == "tmpfs", destinations["/tmp"]
assert all(item["Type"] != "bind" for item in mounts), mounts
PY

echo "== persistence across container recreation =="
PROJECT_ID="$(python3 -c 'import uuid; print(uuid.uuid4())')"
docker compose exec -T opendirector opendirector --url "http://127.0.0.1:${PORT}" --project "$PROJECT_ID" \
    project create --name "Docker smoke" >/dev/null
docker compose exec -T opendirector opendirector --url "http://127.0.0.1:${PORT}" --project "$PROJECT_ID" \
    asset write-text --name smoke.txt --text "docker smoke ${SUFFIX}" >/dev/null
ASSET_ID="$(docker compose exec -T opendirector opendirector --url "http://127.0.0.1:${PORT}" --project "$PROJECT_ID" \
    project show | python3 -c 'import json,sys; print(json.load(sys.stdin)["assets"][0]["id"])')"
docker compose exec -T opendirector opendirector --url "http://127.0.0.1:${PORT}" --project "$PROJECT_ID" \
    canvas add-material --asset "$ASSET_ID" --x 20 --y 20 >/dev/null
docker compose exec -T opendirector opendirector --url "http://127.0.0.1:${PORT}" --project "$PROJECT_ID" \
    project show > "$TMP/before.json"
assert_project "$TMP/before.json" > "$TMP/before.selected.json"
docker compose down
docker compose up -d --no-build
CID="$(container_id)"
[ -n "$CID" ]
wait_healthy "$CID"
docker compose exec -T opendirector opendirector --url "http://127.0.0.1:${PORT}" --project "$PROJECT_ID" \
    project show > "$TMP/after.json"
assert_project "$TMP/after.json" > "$TMP/after.selected.json"
cmp "$TMP/before.selected.json" "$TMP/after.selected.json"

echo "== offline restart with --network none =="
docker compose down
docker run -d --name "$OFFLINE_CONTAINER" \
    --network none \
    --read-only \
    --user 10001:10001 \
    --tmpfs /tmp:rw,noexec,nosuid,size=256m \
    -e OPENDIRECTOR_ROOT=/data \
    -e OPENDIRECTOR_PORT=8000 \
    -e HOME=/tmp \
    -v "${OPENDIRECTOR_DATA_VOLUME}:/data" \
    "$OPENDIRECTOR_IMAGE" >/dev/null
for _ in $(seq 1 60); do
    if docker exec "$OFFLINE_CONTAINER" /usr/local/bin/opendirector-healthcheck >/dev/null 2>&1; then
        break
    fi
    sleep 1
done
docker exec "$OFFLINE_CONTAINER" /usr/local/bin/opendirector-healthcheck
docker exec "$OFFLINE_CONTAINER" python3 -c 'import http.client; connection = http.client.HTTPConnection("127.0.0.1", 8000, timeout=5); connection.request("GET", "/"); response = connection.getresponse(); body = response.read(); assert response.status == 200 and body, (response.status, len(body)); connection.close()'
docker exec "$OFFLINE_CONTAINER" opendirector --url http://127.0.0.1:8000 --project "$PROJECT_ID" \
    project show > "$TMP/offline.json"
assert_project "$TMP/offline.json" > "$TMP/offline.selected.json"
cmp "$TMP/before.selected.json" "$TMP/offline.selected.json"
docker rm -f "$OFFLINE_CONTAINER" >/dev/null
OFFLINE_CONTAINER=""

echo "== missing volume fails closed =="
if missing="$(docker run --rm --read-only --tmpfs /tmp -e OPENDIRECTOR_ROOT=/data "$OPENDIRECTOR_IMAGE" 2>&1)"; then
    echo "container started without a data volume" >&2
    exit 1
fi
grep -Eqi "not mounted|mounted data volume|未挂载" <<< "$missing"

echo "== unwritable volume fails closed =="
mkdir -p "$TMP/readonly-data"
if readonly="$(docker run --rm --read-only --tmpfs /tmp --user 10001:10001 \
    -v "$TMP/readonly-data:/data:ro" -e OPENDIRECTOR_ROOT=/data "$OPENDIRECTOR_IMAGE" 2>&1)"; then
    echo "container started with a read-only data volume" >&2
    exit 1
fi
grep -Eqi "read-only|not writable|permission|不可写|只读" <<< "$readonly"

echo "== host port conflict fails explicitly =="
python3 - "$PORT" <<'PY' &
import socket
import sys
import time
listener = socket.socket()
listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
listener.bind(("127.0.0.1", int(sys.argv[1])))
listener.listen()
time.sleep(60)
PY
LISTENER_PID=$!
for _ in $(seq 1 50); do
    if python3 - "$PORT" <<'PY'
import socket
import sys
try:
    with socket.create_connection(("127.0.0.1", int(sys.argv[1])), timeout=0.2):
        pass
except OSError:
    sys.exit(1)
PY
    then
        break
    fi
    sleep 0.1
done
if conflict="$(docker compose up -d --no-build 2>&1)"; then
    echo "compose started despite a bound host port" >&2
    exit 1
fi
grep -Eqi "port is already allocated|address already in use|bind for 127.0.0.1" <<< "$conflict"
kill "$LISTENER_PID" 2>/dev/null || true
wait "$LISTENER_PID" 2>/dev/null || true
LISTENER_PID=""

echo "docker smoke passed"
