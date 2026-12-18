import argparse
import base64
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tomllib
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from scripts.ci.release_assets import (
    GhReleaseClient,
    ReleaseError,
    canonical_digest,
    normalize_sha256,
    sha256_file,
    update_release_body,
)


REPOSITORY = "ThinkFlowLab/OpenDirector"
REGISTRY = "ghcr.io"
IMAGE_REPOSITORY = "ghcr.io/thinkflowlab/opendirector"
REPOSITORY_PATH = "thinkflowlab/opendirector"
TAG_PATTERN = re.compile(r"v((?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*))")
COMPOSE_ASSET = "docker-compose.yml"
COMPOSE_TEMPLATE = "docker-compose.template.yml"
RECEIPT_NAME = "docker-receipt.json"
ARCHIVE_NAME = "docker-image.tar"
NOTES_START = "<!-- opendirector-docker:start -->"
NOTES_END = "<!-- opendirector-docker:end -->"
ACCEPT_MANIFESTS = ", ".join([
    "application/vnd.oci.image.manifest.v1+json",
    "application/vnd.oci.image.index.v1+json",
    "application/vnd.docker.distribution.manifest.v2+json",
    "application/vnd.docker.distribution.manifest.list.v2+json",
])


class DockerReleaseError(RuntimeError):
    pass


def parse_version_tag(tag):
    match = TAG_PATTERN.fullmatch(tag)
    if not match:
        raise DockerReleaseError(f"Expected a strict SemVer vMAJOR.MINOR.PATCH tag, got {tag!r}")
    return tuple(int(part) for part in match.group(1).split("."))


def bool_value(value):
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes"}
    return bool(value)


def validate_identity(tag, commit, image_id, os_name, architecture):
    parse_version_tag(tag)
    if not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise DockerReleaseError(f"Invalid commit SHA: {commit!r}")
    if not re.fullmatch(r"sha256:[0-9a-f]{64}", image_id):
        raise DockerReleaseError(f"Invalid image ID: {image_id!r}")
    if os_name != "linux" or architecture != "amd64":
        raise DockerReleaseError("Docker release images must target linux/amd64")


def validate_compose_template(template, tag):
    template_path = Path(template)
    if not template_path.is_file():
        raise DockerReleaseError(
            "Docker Compose template is missing; root docker-compose.yml is required from D1.1 #1022"
        )
    text = template_path.read_text(encoding="utf-8")
    render_compose(text, tag, f"sha256:{'0' * 64}")
    return text


def write_receipt(tag, commit, image_id, os_name, architecture, archive, template, output_dir):
    validate_identity(tag, commit, image_id, os_name, architecture)
    output = Path(output_dir)
    output.mkdir(parents=True, exist_ok=True)
    archive_path = Path(archive)
    if not archive_path.is_file():
        raise DockerReleaseError(f"Docker image archive is missing: {archive_path}")
    if archive_path.name != ARCHIVE_NAME:
        raise DockerReleaseError(f"Docker image archive must be named {ARCHIVE_NAME}")
    template_path = Path(template)
    validate_compose_template(template_path, tag)
    template_target = output / COMPOSE_TEMPLATE
    shutil.copyfile(template_path, template_target)
    receipt = {
        "schema_version": 1,
        "tag": tag,
        "commit": commit,
        "image_id": image_id,
        "os": os_name,
        "architecture": architecture,
        "archive": archive_path.name,
        "archive_sha256": sha256_file(archive_path),
        "template": COMPOSE_TEMPLATE,
        "template_sha256": sha256_file(template_target),
    }
    (output / RECEIPT_NAME).write_text(json.dumps(receipt, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return receipt


def verify_receipt(directory, tag, commit):
    parse_version_tag(tag)
    directory = Path(directory)
    receipt_path = directory / RECEIPT_NAME
    try:
        receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise DockerReleaseError(f"Cannot read Docker release receipt: {receipt_path}") from error
    if not isinstance(receipt, dict) or receipt.get("schema_version") != 1:
        raise DockerReleaseError("Unsupported Docker release receipt")
    required = {"tag", "commit", "image_id", "os", "architecture", "archive", "archive_sha256", "template", "template_sha256"}
    if not required <= receipt.keys():
        raise DockerReleaseError("Docker release receipt is incomplete")
    if receipt["tag"] != tag:
        raise DockerReleaseError(f"Docker release receipt is for tag {receipt['tag']}, expected {tag}")
    if receipt["commit"] != commit:
        raise DockerReleaseError("Docker release receipt commit does not match the release tag commit")
    validate_identity(
        receipt["tag"], receipt["commit"], receipt["image_id"], receipt["os"], receipt["architecture"],
    )
    if receipt["archive"] != ARCHIVE_NAME or receipt["template"] != COMPOSE_TEMPLATE:
        raise DockerReleaseError("Docker release receipt names an unexpected artifact file")
    archive = directory / receipt["archive"]
    if not archive.is_file() or sha256_file(archive) != receipt["archive_sha256"]:
        raise DockerReleaseError("Docker image archive does not match the release receipt")
    template = directory / receipt["template"]
    recorded_template = receipt["template_sha256"]
    if recorded_template is None:
        raise DockerReleaseError("Docker release receipt has no Docker Compose template")
    recorded_template = normalize_sha256(recorded_template)
    if not template.is_file() or sha256_file(template) != recorded_template:
        raise DockerReleaseError("Docker Compose template does not match the release receipt")
    validate_compose_template(template, tag)
    return receipt


def render_compose(template_text, tag, digest, repository=IMAGE_REPOSITORY):
    parse_version_tag(tag)
    pinned_digest = canonical_digest(digest)
    if re.search(r"(?m)^[ \t]*build[ \t]*:", template_text):
        raise DockerReleaseError("Docker Compose template contains a local build; a pull-only template is required")
    if re.search(r"(?m)^[ \t]*pull_policy[ \t]*:[ \t]*['\"]?(?:never|build)['\"]?[ \t]*(?:#.*)?$", template_text, re.I):
        raise DockerReleaseError("Docker Compose template forbids pulling; a pull-only template is required")
    image_lines = list(re.finditer(r"(?m)^([ \t]*)image[ \t]*:[ \t]*.*$", template_text))
    if len(image_lines) != 1:
        raise DockerReleaseError("Docker Compose template must define exactly one image")
    match = image_lines[0]
    reference = f"{repository}:{tag}@{pinned_digest}"
    rendered = template_text[:match.start()] + f"{match.group(1)}image: {reference}" + template_text[match.end():]
    return rendered


def render_compose_files(template, tag, digest, output_dir):
    template_text = validate_compose_template(template, tag)
    rendered = render_compose(template_text, tag, digest)
    output = Path(output_dir)
    output.mkdir(parents=True, exist_ok=True)
    compose_path = output / COMPOSE_ASSET
    compose_path.write_bytes(rendered.encode("utf-8"))
    content_digest = sha256_file(compose_path)
    (output / f"{COMPOSE_ASSET}.sha256").write_text(f"{content_digest}  {COMPOSE_ASSET}\n", encoding="utf-8")
    return {"path": str(compose_path), "sha256": content_digest}


def docker_notes_section(tag, digest):
    parse_version_tag(tag)
    pinned_digest = canonical_digest(digest)
    image = f"{IMAGE_REPOSITORY}:{tag}@{pinned_digest}"
    return "\n".join([
        NOTES_START,
        "## Docker image",
        "",
        f"- Image: `{image}`",
        f"- Version: `{tag}`",
        f"- Digest: `{pinned_digest}`",
        "",
        "Download `docker-compose.yml` from this release and run:",
        "",
        "```sh",
        "docker compose up -d",
        "```",
        NOTES_END,
    ])


def update_release_notes(body, tag, digest):
    existing = body or ""
    section = docker_notes_section(tag, digest)
    pattern = re.compile(re.escape(NOTES_START) + r".*?" + re.escape(NOTES_END), re.S)
    if pattern.search(existing):
        return pattern.sub(section, existing, count=1)
    prefix = existing.rstrip()
    if prefix:
        return f"{prefix}\n\n{section}\n"
    return f"{section}\n"


def update_release_notes_for_tag(tag, digest, client=None):
    client = client or GhReleaseClient()
    return update_release_body(tag, lambda body: update_release_notes(body, tag, digest), client)


@dataclass(frozen=True)
class RegistryTag:
    digest: str
    config_digest: str
    media_type: str
    manifest: bytes


class GhcrRegistry:
    def __init__(self, repository_path=REPOSITORY_PATH, username=None, token=None, opener=None):
        self.repository_path = repository_path
        self.username = username
        self.token = token
        self._opener = opener or urllib.request.urlopen
        self._auth_token = None

    def _read_response(self, response):
        try:
            status = getattr(response, "status", None)
            if status is None:
                status = response.getcode()
            return response.read(), response.headers, status
        finally:
            close = getattr(response, "close", None)
            if close:
                close()

    def _fetch_token(self):
        if self._auth_token is not None:
            return self._auth_token
        url = f"https://{REGISTRY}/token?service={REGISTRY}&scope=repository:{self.repository_path}:pull,push"
        headers = {"Accept": "application/json"}
        if self.username and self.token:
            encoded = base64.b64encode(f"{self.username}:{self.token}".encode()).decode()
            headers["Authorization"] = f"Basic {encoded}"
        request = urllib.request.Request(url, headers=headers)
        try:
            body, _, _ = self._read_response(self._opener(request, timeout=30))
            self._auth_token = json.loads(body)["token"]
        except (urllib.error.URLError, KeyError, json.JSONDecodeError) as error:
            raise DockerReleaseError("Failed to authenticate with GHCR") from error
        return self._auth_token

    def _request(self, method, path, *, headers=None, data=None):
        for attempt in range(2):
            token = self._fetch_token()
            request_headers = {"Authorization": f"Bearer {token}", **(headers or {})}
            request = urllib.request.Request(
                f"https://{REGISTRY}{path}", data=data, headers=request_headers, method=method,
            )
            try:
                return self._read_response(self._opener(request, timeout=30))
            except urllib.error.HTTPError as error:
                if error.code == 401 and attempt == 0:
                    self._auth_token = None
                    continue
                raise

    def get_tag(self, tag):
        try:
            body, headers, _ = self._request(
                "GET", f"/v2/{self.repository_path}/manifests/{tag}", headers={"Accept": ACCEPT_MANIFESTS},
            )
        except urllib.error.HTTPError as error:
            if error.code == 404:
                return None
            raise DockerReleaseError(f"Failed to query GHCR tag {tag}: HTTP {error.code}") from error
        try:
            manifest = json.loads(body)
        except json.JSONDecodeError as error:
            raise DockerReleaseError(f"GHCR returned an invalid manifest for {tag}") from error
        config = manifest.get("config") if isinstance(manifest, dict) else None
        config_digest = config.get("digest") if isinstance(config, dict) else None
        if not isinstance(config_digest, str):
            raise DockerReleaseError(f"GHCR manifest for {tag} is not a single-platform image manifest")
        digest = headers.get("Docker-Content-Digest") or f"sha256:{hashlib.sha256(body).hexdigest()}"
        media_type = headers.get("Content-Type") or "application/vnd.oci.image.manifest.v1+json"
        return RegistryTag(
            digest=canonical_digest(digest),
            config_digest=canonical_digest(config_digest),
            media_type=media_type,
            manifest=body,
        )

    def put_tag(self, tag, tag_info):
        try:
            body, headers, status = self._request(
                "PUT",
                f"/v2/{self.repository_path}/manifests/{tag}",
                headers={"Content-Type": tag_info.media_type},
                data=tag_info.manifest,
            )
        except urllib.error.HTTPError as error:
            raise DockerReleaseError(f"Failed to update GHCR tag {tag}: HTTP {error.code}") from error
        if status not in {200, 201, 202}:
            raise DockerReleaseError(f"Failed to update GHCR tag {tag}: HTTP {status}")
        digest = headers.get("Docker-Content-Digest") or f"sha256:{hashlib.sha256(body or tag_info.manifest).hexdigest()}"
        return canonical_digest(digest)


def preflight_publication(existing, expected_config_digest):
    expected = canonical_digest(expected_config_digest)
    if existing is None:
        return "push", None
    if existing.config_digest == expected:
        return "skip", existing.digest
    raise DockerReleaseError(
        f"Immutable tag already points to {existing.digest} with different image content; refusing to overwrite"
    )


def run_docker(args):
    subprocess.run(["docker", *args], check=True)


def publish_image(directory, tag, commit, registry, docker_runner=None):
    receipt = verify_receipt(directory, tag, commit)
    validate_compose_template(Path(directory) / COMPOSE_TEMPLATE, tag)
    docker_runner = docker_runner or run_docker
    existing = registry.get_tag(tag)
    action, digest = preflight_publication(existing, receipt["image_id"])
    if action == "push":
        image_reference = f"{IMAGE_REPOSITORY}:{tag}"
        docker_runner(["tag", receipt["image_id"], image_reference])
        docker_runner(["push", image_reference])
        published = registry.get_tag(tag)
        if published is None:
            raise DockerReleaseError(f"GHCR tag {tag} is missing after push")
        if published.config_digest != receipt["image_id"]:
            raise DockerReleaseError("Published GHCR image does not match the tested release artifact")
        digest = published.digest
    return {"action": action, "digest": digest, "image": f"{IMAGE_REPOSITORY}:{tag}@{digest}"}


def verify_tag_commit(tag, env):
    parse_version_tag(tag)
    if env.get("GITHUB_REPOSITORY") != REPOSITORY:
        raise DockerReleaseError("Docker release requires the official repository")
    event = env.get("GITHUB_EVENT_NAME")
    if event == "push":
        if env.get("GITHUB_REF") != f"refs/tags/{tag}" or env.get("GITHUB_REF_PROTECTED") != "true":
            raise DockerReleaseError("Docker release requires a protected SemVer tag push in the official repository")
    elif event == "workflow_dispatch":
        if env.get("GITHUB_REF") != "refs/heads/main":
            raise DockerReleaseError("Docker release dispatch must run from main")
    else:
        raise DockerReleaseError("Docker release must be triggered by a tag push or workflow dispatch")
    commit = subprocess.check_output(["git", "rev-parse", f"refs/tags/{tag}^{{commit}}"], text=True).strip()
    if not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise DockerReleaseError("Release tag did not resolve to a commit")
    subprocess.run(["git", "merge-base", "--is-ancestor", commit, "origin/main"], check=True)
    metadata = subprocess.check_output(["git", "show", f"{commit}:pyproject.toml"], text=True)
    version = tomllib.loads(metadata)["project"]["version"]
    if version != tag[1:]:
        raise DockerReleaseError("Release tag and Python package version differ")
    return commit


def prepare_source(tag, source_run_id, env):
    commit = verify_tag_commit(tag, env)
    if not source_run_id:
        return commit, True
    if not re.fullmatch(r"[1-9][0-9]*", source_run_id):
        raise DockerReleaseError("Expected a numeric source release run ID")
    from scripts.ci import release_ref
    return commit, release_ref.verify_docker_source_run(source_run_id, tag, commit)


def stable_release_versions(releases):
    versions = []
    for release in releases:
        if not isinstance(release, dict) or release.get("draft") or release.get("prerelease"):
            continue
        tag = release.get("tag_name")
        if not isinstance(tag, str):
            continue
        try:
            versions.append((parse_version_tag(tag), tag))
        except DockerReleaseError:
            continue
    return versions


def latest_decision(tag, draft, prerelease, releases):
    try:
        candidate = parse_version_tag(tag)
    except DockerReleaseError:
        return "skip", "tag is not strict vMAJOR.MINOR.PATCH"
    if bool_value(draft):
        return "skip", "release is a draft"
    if bool_value(prerelease):
        return "skip", "release is a prerelease"
    versions = stable_release_versions(releases)
    if versions:
        current_version, current_tag = max(versions)
        if candidate < current_version:
            return "skip", f"version is older than current latest {current_tag}"
    return "promote", None


def verify_release_consistency(release, tag, digest, client):
    if not isinstance(release, dict):
        raise DockerReleaseError(f"Release metadata for {tag} is missing")
    assets = {
        asset["name"]: asset
        for asset in release.get("assets", [])
        if isinstance(asset, dict) and isinstance(asset.get("name"), str)
    }
    compose_asset = assets.get(COMPOSE_ASSET)
    checksum_asset = assets.get(f"{COMPOSE_ASSET}.sha256")
    if compose_asset is None or checksum_asset is None:
        raise DockerReleaseError(f"Release {tag} is missing Docker Compose assets")
    compose_bytes = client.download_asset(compose_asset)
    compose_text = compose_bytes.decode("utf-8")
    if render_compose(compose_text, tag, digest) != compose_text:
        raise DockerReleaseError("Release docker-compose.yml does not match the published image digest")
    compose_sha256 = hashlib.sha256(compose_bytes).hexdigest()
    checksum_text = client.download_asset(checksum_asset).decode("utf-8")
    if checksum_text.split() != [compose_sha256, COMPOSE_ASSET]:
        raise DockerReleaseError("Release docker-compose.yml.sha256 does not match the attached Compose file")
    body = release.get("body") or ""
    if update_release_notes(body, tag, digest) != body:
        raise DockerReleaseError("Release notes are missing the Docker image details for this digest")
    return True


def promote_latest(tag, draft, prerelease, releases, registry, client, refresh_releases=None):
    decision, reason = latest_decision(tag, draft, prerelease, releases)
    if decision == "skip":
        return {"action": "skip", "reason": reason, "digest": None}
    version_tag = registry.get_tag(tag)
    if version_tag is None:
        raise DockerReleaseError(f"GHCR tag {tag} is not published")
    latest_tag = registry.get_tag("latest")
    if refresh_releases is not None:
        releases = refresh_releases()
        decision, reason = latest_decision(tag, draft, prerelease, releases)
        if decision == "skip":
            return {"action": "skip", "reason": reason, "digest": None}
    release = next(
        (item for item in releases if isinstance(item, dict) and item.get("tag_name") == tag),
        None,
    )
    verify_release_consistency(release, tag, version_tag.digest, client)
    if latest_tag is not None and latest_tag.digest == version_tag.digest:
        return {"action": "noop", "reason": "latest already points to this digest", "digest": version_tag.digest}
    digest = registry.put_tag("latest", version_tag)
    return {"action": "promoted", "reason": None, "digest": digest}


def github_releases():
    output = subprocess.check_output(
        ["gh", "api", "--paginate", "--slurp", f"repos/{REPOSITORY}/releases?per_page=100"], text=True,
    )
    return [release for page in json.loads(output) for release in page]


def registry_from_env():
    return GhcrRegistry(
        username=os.environ.get("GHCR_USERNAME"),
        token=os.environ.get("GHCR_TOKEN"),
    )


def main(argv=None):
    parser = argparse.ArgumentParser()
    subcommands = parser.add_subparsers(dest="command", required=True)

    write = subcommands.add_parser("write-receipt")
    write.add_argument("--tag", required=True)
    write.add_argument("--commit", required=True)
    write.add_argument("--image-id", required=True)
    write.add_argument("--os", required=True)
    write.add_argument("--architecture", required=True)
    write.add_argument("--archive", type=Path, required=True)
    write.add_argument("--template", type=Path, required=True)
    write.add_argument("--output-dir", type=Path, required=True)

    verify = subcommands.add_parser("verify-receipt")
    verify.add_argument("--directory", type=Path, required=True)
    verify.add_argument("--tag", required=True)
    verify.add_argument("--commit", required=True)

    publish = subcommands.add_parser("publish-image")
    publish.add_argument("--directory", type=Path, required=True)
    publish.add_argument("--tag", required=True)
    publish.add_argument("--commit", required=True)
    publish.add_argument("--digest-file", type=Path, required=True)

    render = subcommands.add_parser("render-compose")
    render.add_argument("--template", type=Path, required=True)
    render.add_argument("--tag", required=True)
    render.add_argument("--digest", required=True)
    render.add_argument("--output-dir", type=Path, required=True)

    notes = subcommands.add_parser("update-notes")
    notes.add_argument("--tag", required=True)
    notes.add_argument("--digest", required=True)

    source = subcommands.add_parser("prepare-source")
    source.add_argument("--github-output", type=Path, required=True)

    promote = subcommands.add_parser("promote-latest")
    promote.add_argument("--github-output", type=Path)

    args = parser.parse_args(argv)
    try:
        if args.command == "write-receipt":
            result = write_receipt(
                args.tag, args.commit, args.image_id, args.os, args.architecture,
                args.archive, args.template, args.output_dir,
            )
        elif args.command == "verify-receipt":
            result = verify_receipt(args.directory, args.tag, args.commit)
        elif args.command == "publish-image":
            result = publish_image(args.directory, args.tag, args.commit, registry_from_env())
            args.digest_file.write_text(result["digest"] + "\n", encoding="utf-8")
        elif args.command == "render-compose":
            result = render_compose_files(args.template, args.tag, args.digest, args.output_dir)
        elif args.command == "update-notes":
            result = {"updated": update_release_notes_for_tag(args.tag, args.digest)}
        elif args.command == "prepare-source":
            commit, run_docker = prepare_source(
                os.environ["RELEASE_TAG"], os.environ.get("SOURCE_RUN_ID", ""), os.environ,
            )
            with args.github_output.open("a", encoding="utf-8") as output:
                output.write(f"commit={commit}\nrun-docker={'true' if run_docker else 'false'}\n")
            result = {"commit": commit, "run-docker": run_docker}
            if not run_docker:
                print("Source run predates Docker release jobs; skipping the Docker release path.")
        elif args.command == "promote-latest":
            result = promote_latest(
                os.environ["RELEASE_TAG"],
                os.environ.get("RELEASE_DRAFT", "false"),
                os.environ.get("RELEASE_PRERELEASE", "false"),
                github_releases(),
                registry_from_env(),
                GhReleaseClient(),
                refresh_releases=github_releases,
            )
            if args.github_output:
                with args.github_output.open("a", encoding="utf-8") as output:
                    output.write(f"action={result['action']}\n")
        print(json.dumps(result, ensure_ascii=False, sort_keys=True))
    except (DockerReleaseError, ReleaseError, subprocess.CalledProcessError) as error:
        print(f"::error::{error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
