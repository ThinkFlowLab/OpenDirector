import ast
import hashlib
import json
import subprocess
import urllib.error
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

from scripts.ci import docker_release, release_assets, release_ref
from scripts.ci.docker_release import DockerReleaseError, RegistryTag
from scripts.ci.release_assets import ReleaseError, canonical_digest


pytestmark = [pytest.mark.cpu, pytest.mark.ready]
ROOT = Path(__file__).resolve().parents[3]
TAG = "v1.2.3"
COMMIT = "1" * 40
IMAGE_ID = "sha256:" + "a" * 64
MANIFEST_DIGEST = "sha256:" + "b" * 64
OTHER_IMAGE_ID = "sha256:" + "c" * 64
OTHER_MANIFEST_DIGEST = "sha256:" + "d" * 64
TEMPLATE = """services:
  opendirector:
    image: ${OPENDIRECTOR_IMAGE:-ghcr.io/thinkflowlab/opendirector:latest}
    init: true
    read_only: true
    ports:
      - "127.0.0.1:${OPENDIRECTOR_PORT:-18080}:8000"
    volumes:
      - workspace:/data
volumes:
  workspace:
    external: true
    name: ${OPENDIRECTOR_VOLUME:-opendirector-workspace}
"""


class FakeRegistry:
    def __init__(self, tags=None):
        self.tags = dict(tags or {})
        self.puts = []
        self.gets = []

    def get_tag(self, tag):
        self.gets.append(tag)
        return self.tags.get(tag)

    def put_tag(self, tag, info):
        self.puts.append((tag, info))
        self.tags[tag] = RegistryTag(info.digest, info.config_digest, info.media_type, info.manifest)
        return info.digest


class FakeReleaseClient:
    def __init__(self, release=None):
        self.release = release
        self.created = []
        self.uploads = []
        self.updates = []

    def get_release(self, tag):
        return self.release

    def create_draft(self, tag):
        self.created.append(tag)
        self.release = {"id": 9, "tag_name": tag, "draft": True, "body": "", "assets": []}

    def upload_asset(self, tag, path):
        self.uploads.append(path.name)
        digest = release_assets.sha256_file(path)
        self.release["assets"].append({"name": path.name, "digest": f"sha256:{digest}"})

    def asset_digest(self, asset):
        raise AssertionError("digest should come from release metadata")

    def download_asset(self, asset):
        content = asset.get("content", b"")
        return content.encode("utf-8") if isinstance(content, str) else content

    def update_body(self, release_id, body):
        self.updates.append((release_id, body))
        self.release["body"] = body


def make_receipt(tmp_path, *, template_text=TEMPLATE, tag=TAG, commit=COMMIT, image_id=IMAGE_ID):
    output = tmp_path / "artifact"
    output.mkdir()
    archive = output / "docker-image.tar"
    archive.write_bytes(b"image archive bytes")
    template = tmp_path / "docker-compose.yml"
    if template_text is not None:
        template.write_text(template_text, encoding="utf-8")
    receipt = docker_release.write_receipt(
        tag, commit, image_id, "linux", "amd64", archive, template, output,
    )
    return output, receipt


def registry_tag(digest=MANIFEST_DIGEST, config_digest=IMAGE_ID):
    return RegistryTag(digest, config_digest, "application/vnd.oci.image.manifest.v1+json", b"{}")


def consistent_release(tag=TAG, digest=MANIFEST_DIGEST, *, draft=False, prerelease=False, body=None):
    compose = docker_release.render_compose(TEMPLATE, tag, digest).encode("utf-8")
    compose_sha = hashlib.sha256(compose).hexdigest()
    checksum = f"{compose_sha}  docker-compose.yml\n".encode("utf-8")
    if body is None:
        body = docker_release.update_release_notes("", tag, digest)
    return {
        "id": 11,
        "tag_name": tag,
        "draft": draft,
        "prerelease": prerelease,
        "body": body,
        "assets": [
            {"name": "docker-compose.yml", "content": compose, "digest": f"sha256:{compose_sha}"},
            {"name": "docker-compose.yml.sha256", "content": checksum},
        ],
    }


def test_preflight_pushes_absent_skips_same_and_rejects_conflict():
    assert docker_release.preflight_publication(None, IMAGE_ID) == ("push", None)
    existing = registry_tag()
    assert docker_release.preflight_publication(existing, IMAGE_ID) == ("skip", MANIFEST_DIGEST)
    conflict = registry_tag(OTHER_MANIFEST_DIGEST, OTHER_IMAGE_ID)
    with pytest.raises(DockerReleaseError, match="Immutable tag"):
        docker_release.preflight_publication(conflict, IMAGE_ID)


def test_publish_image_pushes_once_and_reuses_matching_existing_digest(tmp_path):
    directory, receipt = make_receipt(tmp_path)
    registry = FakeRegistry()
    docker_calls = []

    def docker_runner(args):
        docker_calls.append(args)
        if args[0] == "push":
            registry.tags[TAG] = registry_tag(MANIFEST_DIGEST, receipt["image_id"])

    result = docker_release.publish_image(directory, TAG, COMMIT, registry, docker_runner)
    assert result == {
        "action": "push",
        "digest": MANIFEST_DIGEST,
        "image": f"ghcr.io/thinkflowlab/opendirector:{TAG}@{MANIFEST_DIGEST}",
    }
    assert docker_calls == [
        ["tag", IMAGE_ID, f"ghcr.io/thinkflowlab/opendirector:{TAG}"],
        ["push", f"ghcr.io/thinkflowlab/opendirector:{TAG}"],
    ]

    retry_calls = []
    retry = docker_release.publish_image(directory, TAG, COMMIT, registry, retry_calls.append)
    assert retry["action"] == "skip"
    assert retry["digest"] == MANIFEST_DIGEST
    assert retry_calls == []


def test_publish_image_fails_conflict_without_pushing(tmp_path):
    directory, _ = make_receipt(tmp_path)
    registry = FakeRegistry({TAG: registry_tag(OTHER_MANIFEST_DIGEST, OTHER_IMAGE_ID)})
    calls = []
    with pytest.raises(DockerReleaseError, match="Immutable tag"):
        docker_release.publish_image(directory, TAG, COMMIT, registry, calls.append)
    assert calls == []


def test_publish_image_verifies_the_pushed_receipt_identity(tmp_path):
    directory, _ = make_receipt(tmp_path)
    registry = FakeRegistry()

    def docker_runner(args):
        if args[0] == "push":
            registry.tags[TAG] = registry_tag(OTHER_MANIFEST_DIGEST, OTHER_IMAGE_ID)

    with pytest.raises(DockerReleaseError, match="does not match the tested release artifact"):
        docker_release.publish_image(directory, TAG, COMMIT, registry, docker_runner)


@pytest.mark.parametrize("template_text,error", [
    (None, "docker-compose.yml is required from D1.1 #1022"),
    ("services:\n  opendirector:\n    image: example:latest\n    build: .\n", "local build"),
    ("services:\n  opendirector:\n    image: example:latest\n    pull_policy: never\n", "forbids pulling"),
])
def test_receipt_and_publish_reject_missing_or_invalid_template_before_push(tmp_path, template_text, error):
    output = tmp_path / "artifact"
    output.mkdir()
    archive = output / "docker-image.tar"
    archive.write_bytes(b"archive")
    template = tmp_path / "docker-compose.yml"
    if template_text is not None:
        template.write_text(template_text, encoding="utf-8")
    with pytest.raises(DockerReleaseError, match=error):
        docker_release.write_receipt(
            TAG, COMMIT, IMAGE_ID, "linux", "amd64", archive, template, output,
        )
    assert not (output / "docker-receipt.json").exists()


@pytest.mark.parametrize("template_change,error", [
    ("missing", "(?i)template"),
    ("local_build", "local build"),
    ("pull_policy_never", "forbids pulling"),
])
def test_publish_image_rejects_invalid_template_matching_receipt_before_push(tmp_path, template_change, error):
    directory, receipt = make_receipt(tmp_path)
    template = directory / "docker-compose.template.yml"
    if template_change == "missing":
        template.unlink()
    else:
        content = (
            "services:\n  opendirector:\n    image: example:latest\n    build: .\n"
            if template_change == "local_build"
            else "services:\n  opendirector:\n    image: example:latest\n    pull_policy: never\n"
        )
        template.write_text(content, encoding="utf-8")
        receipt["template_sha256"] = release_assets.sha256_file(template)
        (directory / "docker-receipt.json").write_text(json.dumps(receipt), encoding="utf-8")
    registry = FakeRegistry()
    calls = []
    with pytest.raises(DockerReleaseError, match=error):
        docker_release.publish_image(directory, TAG, COMMIT, registry, calls.append)
    assert calls == []
    assert registry.gets == []


@pytest.mark.parametrize("change", [None, "tag", "commit", "archive", "template", "missing_template"])
def test_receipt_verification_detects_tampering_and_mismatch(tmp_path, change):
    directory, receipt = make_receipt(tmp_path)
    verify_tag = TAG
    verify_commit = COMMIT
    if change == "tag":
        verify_tag = "v1.2.4"
    elif change == "commit":
        verify_commit = "2" * 40
    elif change == "archive":
        (directory / "docker-image.tar").write_bytes(b"tampered")
    elif change == "template":
        (directory / "docker-compose.template.yml").write_text("tampered", encoding="utf-8")
    elif change == "missing_template":
        (directory / "docker-compose.template.yml").unlink()
    if change:
        with pytest.raises(DockerReleaseError):
            docker_release.verify_receipt(directory, verify_tag, verify_commit)
    else:
        assert docker_release.verify_receipt(directory, verify_tag, verify_commit)["image_id"] == IMAGE_ID


@pytest.mark.parametrize("field,value", [
    ("tag", "v1.2"),
    ("commit", "short"),
    ("image_id", "sha256:abc"),
    ("os", "windows"),
    ("architecture", "arm64"),
])
def test_receipt_rejects_unsupported_platform_and_identity(tmp_path, field, value):
    output = tmp_path / "out"
    output.mkdir()
    archive = output / "docker-image.tar"
    archive.write_bytes(b"archive")
    template = tmp_path / "docker-compose.yml"
    template.write_text(TEMPLATE, encoding="utf-8")
    args = {
        "tag": TAG, "commit": COMMIT, "image_id": IMAGE_ID,
        "os_name": "linux", "architecture": "amd64",
    }
    if field == "os":
        args["os_name"] = value
    elif field == "architecture":
        args["architecture"] = value
    else:
        args[field] = value
    with pytest.raises(DockerReleaseError):
        docker_release.write_receipt(
            args["tag"], args["commit"], args["image_id"], args["os_name"], args["architecture"],
            archive, template, output,
        )


def test_render_compose_pins_version_and_digest_with_checksum(tmp_path):
    template = tmp_path / "docker-compose.yml"
    template.write_text(TEMPLATE, encoding="utf-8")
    output = tmp_path / "release-docker"
    result = docker_release.render_compose_files(template, TAG, MANIFEST_DIGEST, output)
    rendered = (output / "docker-compose.yml").read_text(encoding="utf-8")
    expected_image = f"    image: ghcr.io/thinkflowlab/opendirector:{TAG}@{MANIFEST_DIGEST}"
    assert expected_image in rendered
    assert "volumes:" in rendered and "external: true" in rendered
    assert "build:" not in rendered
    compose_digest = hashlib.sha256(rendered.encode()).hexdigest()
    assert result["sha256"] == compose_digest
    assert (output / "docker-compose.yml.sha256").read_text(encoding="utf-8") == f"{compose_digest}  docker-compose.yml\n"
    assert template.read_text(encoding="utf-8") == TEMPLATE


@pytest.mark.parametrize("template_text,message", [
    ("services:\n  opendirector:\n    image: example:latest\n    build: .\n", "local build"),
    ("services:\n  opendirector:\n    image: example:latest\n    pull_policy: never\n", "forbids pulling"),
    ("services:\n  opendirector:\n    ports: []\n", "exactly one image"),
])
def test_render_compose_rejects_local_build_templates(tmp_path, template_text, message):
    template = tmp_path / "docker-compose.yml"
    template.write_text(template_text, encoding="utf-8")
    with pytest.raises(DockerReleaseError, match=message):
        docker_release.render_compose_files(template, TAG, MANIFEST_DIGEST, tmp_path / "out")


def releases_fixture():
    return [
        {"tag_name": "v1.0.0", "draft": False, "prerelease": False},
        {"tag_name": TAG, "draft": False, "prerelease": False},
        {"tag_name": "v2.0.0", "draft": False, "prerelease": True},
        {"tag_name": "v3.0.0", "draft": True, "prerelease": False},
        {"tag_name": "v1.2.2", "draft": False, "prerelease": False},
        {"tag_name": "v1.2.3-rc.1", "draft": False, "prerelease": False},
    ]


@pytest.mark.parametrize("tag,draft,prerelease,expected", [
    (TAG, False, False, "promote"),
    (TAG, True, False, "skip"),
    (TAG, False, True, "skip"),
    ("v1.2.2", False, False, "skip"),
    ("v1.2.3-rc.1", False, False, "skip"),
    ("v9.9.9", False, False, "promote"),
])
def test_latest_guard_requires_stable_newest_semver(tag, draft, prerelease, expected):
    decision, _ = docker_release.latest_decision(tag, draft, prerelease, releases_fixture())
    assert decision == expected


def test_latest_promotion_moves_manifest_once_and_never_touches_drafts_or_old_versions():
    release = consistent_release()
    version_tag = registry_tag(MANIFEST_DIGEST, IMAGE_ID)
    registry = FakeRegistry({TAG: version_tag})
    client = FakeReleaseClient(release)
    releases = [{"tag_name": "v1.0.0", "draft": False, "prerelease": False}, release]
    result = docker_release.promote_latest(TAG, False, False, releases, registry, client)
    assert result["action"] == "promoted"
    assert result["digest"] == MANIFEST_DIGEST
    assert [tag for tag, _ in registry.puts] == ["latest"]

    registry.puts.clear()
    retry = docker_release.promote_latest(TAG, False, False, releases, registry, client)
    assert retry["action"] == "noop"
    assert registry.puts == []

    old_registry = FakeRegistry({"v1.2.2": registry_tag(OTHER_MANIFEST_DIGEST, OTHER_IMAGE_ID)})
    old = docker_release.promote_latest("v1.2.2", False, False, releases, old_registry, client)
    assert old["action"] == "skip"
    assert old_registry.puts == []

    prerelease = docker_release.promote_latest(TAG, False, True, releases, old_registry, client)
    assert prerelease["action"] == "skip"
    assert old_registry.puts == []

    with pytest.raises(DockerReleaseError, match="not published"):
        docker_release.promote_latest("v9.9.9", False, False, releases, FakeRegistry(), client)


@pytest.mark.parametrize("change", ["missing_compose", "missing_checksum", "mismatch_compose", "mismatch_checksum", "missing_notes"])
def test_latest_promotion_requires_matching_release_assets_and_notes(change):
    release = consistent_release()
    compose_asset, checksum_asset = release["assets"]
    if change == "missing_compose":
        release["assets"] = [checksum_asset]
    elif change == "missing_checksum":
        release["assets"] = [compose_asset]
    elif change == "mismatch_compose":
        compose_asset["content"] = compose_asset["content"].replace(MANIFEST_DIGEST.encode(), OTHER_MANIFEST_DIGEST.encode())
    elif change == "mismatch_checksum":
        checksum_asset["content"] = b"0" * 64 + b"  docker-compose.yml\n"
    else:
        release["body"] = "notes without docker details"
    registry = FakeRegistry({TAG: registry_tag(MANIFEST_DIGEST, IMAGE_ID)})
    with pytest.raises(DockerReleaseError, match="(?i)docker"):
        docker_release.promote_latest(TAG, False, False, [release], registry, FakeReleaseClient(release))
    assert registry.puts == []


def test_latest_promotion_rechecks_highest_stable_release_before_put_in_reverse_order():
    new_tag = "v1.2.4"
    old_release = consistent_release("v1.2.2", OTHER_MANIFEST_DIGEST)
    new_release = consistent_release(new_tag, MANIFEST_DIGEST)
    old_info = registry_tag(OTHER_MANIFEST_DIGEST, OTHER_IMAGE_ID)
    new_info = registry_tag(MANIFEST_DIGEST, IMAGE_ID)
    registry = FakeRegistry({"v1.2.2": old_info, new_tag: new_info})
    client = FakeReleaseClient(new_release)

    newer = docker_release.promote_latest(
        new_tag, False, False, [old_release, new_release], registry, client,
        refresh_releases=lambda: [old_release, new_release],
    )
    assert newer["action"] == "promoted"
    assert registry.tags["latest"].digest == MANIFEST_DIGEST
    assert len(registry.puts) == 1

    stale_old_client = FakeReleaseClient(old_release)
    older = docker_release.promote_latest(
        "v1.2.2", False, False, [old_release], registry, stale_old_client,
        refresh_releases=lambda: [old_release, new_release],
    )
    assert older["action"] == "skip"
    assert registry.tags["latest"].digest == MANIFEST_DIGEST
    assert len(registry.puts) == 1


def test_docker_source_recovery_requires_docker_job_only_on_docker_path(monkeypatch):
    run = {
        "path": ".github/workflows/desktop-release.yml",
        "event": "push",
        "status": "completed",
        "head_branch": TAG,
        "head_sha": COMMIT,
        "run_attempt": 1,
    }
    staged = [
        {"name": "installers / macos", "conclusion": "success"},
        {"name": "installers / windows", "conclusion": "success"},
        {"name": "wheels / release-ref", "conclusion": "success"},
        {"name": "wheels / testpypi", "conclusion": "success"},
    ]

    def github_with_docker(docker_conclusion="success", include_docker=True):
        jobs = list(staged)
        if include_docker:
            jobs.append({"name": "docker / build", "conclusion": docker_conclusion})

        def github(command, *, text):
            if command == ["gh", "api", "repos/ThinkFlowLab/OpenDirector/actions/runs/42"]:
                return json.dumps(run)
            assert command == [
                "gh", "api", "--paginate", "--slurp",
                "repos/ThinkFlowLab/OpenDirector/actions/runs/42/attempts/1/jobs",
            ]
            return json.dumps([{"jobs": jobs}])

        return github

    assert "docker / build" not in release_ref.STAGED_JOBS
    monkeypatch.setattr(release_ref.subprocess, "check_output", github_with_docker(include_docker=False))
    release_ref.verify_source_run("42", TAG, COMMIT)
    assert release_ref.verify_docker_source_run("42", TAG, COMMIT) is False

    monkeypatch.setattr(release_ref.subprocess, "check_output", github_with_docker())
    assert release_ref.verify_docker_source_run("42", TAG, COMMIT) is True

    monkeypatch.setattr(release_ref.subprocess, "check_output", github_with_docker("failure"))
    with pytest.raises(ValueError, match="docker / build"):
        release_ref.verify_docker_source_run("42", TAG, COMMIT)


def test_prepare_source_uses_source_run_docker_receipt(monkeypatch):
    monkeypatch.setattr(docker_release, "verify_tag_commit", lambda tag, env: COMMIT)
    calls = []
    monkeypatch.setattr(
        release_ref, "verify_docker_source_run",
        lambda run_id, tag, commit: calls.append((run_id, tag, commit)) or True,
    )
    assert docker_release.prepare_source(TAG, "", {}) == (COMMIT, True)
    assert calls == []
    assert docker_release.prepare_source(TAG, "42", {}) == (COMMIT, True)
    assert calls == [("42", TAG, COMMIT)]

    monkeypatch.setattr(release_ref, "verify_docker_source_run", lambda *args: False)
    assert docker_release.prepare_source(TAG, "42", {}) == (COMMIT, False)


def test_verify_tag_commit_requires_official_protected_tag(monkeypatch):
    def check_output(args, text=True):
        if args[:2] == ["git", "rev-parse"]:
            return COMMIT + "\n"
        if args[:2] == ["git", "show"]:
            return '[project]\nversion = "1.2.3"\n'
        raise AssertionError(args)

    monkeypatch.setattr(docker_release.subprocess, "check_output", check_output)
    monkeypatch.setattr(docker_release.subprocess, "run", lambda *args, **kwargs: None)
    env = {
        "GITHUB_REPOSITORY": "ThinkFlowLab/OpenDirector",
        "GITHUB_EVENT_NAME": "push",
        "GITHUB_REF": f"refs/tags/{TAG}",
        "GITHUB_REF_PROTECTED": "true",
    }
    assert docker_release.verify_tag_commit(TAG, env) == COMMIT
    with pytest.raises(DockerReleaseError, match="protected"):
        docker_release.verify_tag_commit(TAG, {**env, "GITHUB_REF_PROTECTED": "false"})
    with pytest.raises(DockerReleaseError, match="SemVer"):
        docker_release.verify_tag_commit("v1.2.3-rc.1", env)
    with pytest.raises(DockerReleaseError, match="dispatch must run from main"):
        docker_release.verify_tag_commit(TAG, {**env, "GITHUB_EVENT_NAME": "workflow_dispatch", "GITHUB_REF": "refs/heads/feature"})


def test_release_assets_skip_matching_upload_missing_and_fail_conflicts(tmp_path):
    (tmp_path / "app.dmg").write_bytes(b"installer")
    (tmp_path / "app.dmg.sha256").write_text("checksum\n", encoding="utf-8")
    existing_digest = release_assets.sha256_file(tmp_path / "app.dmg")
    release = {
        "id": 8,
        "tag_name": TAG,
        "draft": True,
        "body": "",
        "assets": [{"name": "app.dmg", "digest": f"sha256:{existing_digest}"}],
    }
    client = FakeReleaseClient(release)
    result = release_assets.publish_assets(tmp_path, TAG, client)
    assert result == {"tag": TAG, "uploaded": ["app.dmg.sha256"], "skipped": ["app.dmg"]}
    assert client.uploads == ["app.dmg.sha256"]

    conflict_dir = tmp_path / "conflict"
    conflict_dir.mkdir()
    (conflict_dir / "app.dmg").write_bytes(b"different installer")
    (conflict_dir / "new.bin").write_bytes(b"new")
    conflict_client = FakeReleaseClient(release)
    with pytest.raises(ReleaseError, match="different content"):
        release_assets.publish_assets(conflict_dir, TAG, conflict_client)
    assert conflict_client.uploads == []

    missing_client = FakeReleaseClient(None)
    with pytest.raises(ReleaseError, match="does not exist"):
        release_assets.publish_assets(tmp_path, TAG, missing_client)
    created = release_assets.publish_assets(tmp_path, TAG, missing_client, create_draft=True)
    assert missing_client.created == [TAG]
    assert created["tag"] == TAG


def test_release_assets_reject_published_release_unless_backfill_allowed(tmp_path):
    (tmp_path / "app.dmg").write_bytes(b"installer")
    digest = release_assets.sha256_file(tmp_path / "app.dmg")
    (tmp_path / "app.dmg.sha256").write_text("checksum\n", encoding="utf-8")
    published = {
        "id": 8,
        "tag_name": TAG,
        "draft": False,
        "body": "",
        "assets": [{"name": "app.dmg", "digest": f"sha256:{digest}"}],
    }
    client = FakeReleaseClient(published)
    with pytest.raises(ReleaseError, match="already published"):
        release_assets.publish_assets(tmp_path, TAG, client, create_draft=True)
    assert client.uploads == []

    backfill = release_assets.publish_assets(tmp_path, TAG, client, create_draft=True, allow_published=True)
    assert backfill == {"tag": TAG, "uploaded": ["app.dmg.sha256"], "skipped": ["app.dmg"]}
    assert client.uploads == ["app.dmg.sha256"]

    conflict_dir = tmp_path / "conflict"
    conflict_dir.mkdir()
    (conflict_dir / "app.dmg").write_bytes(b"changed")
    conflict_client = FakeReleaseClient(published)
    with pytest.raises(ReleaseError, match="different content"):
        release_assets.publish_assets(conflict_dir, TAG, conflict_client, allow_published=True)
    assert conflict_client.uploads == []


def test_gh_release_client_reads_drafts_through_list_not_published_only_tag_endpoint(monkeypatch, tmp_path):
    (tmp_path / "app.dmg").write_bytes(b"installer")
    state = {"releases": [], "uploads": []}

    def fake_run(args, **kwargs):
        if "repos/ThinkFlowLab/OpenDirector/releases/tags/" in " ".join(args):
            raise AssertionError("published-only tag endpoint must not be used for drafts")
        if "releases?per_page=100" in " ".join(args):
            assert "--paginate" in args and "--slurp" in args
            return SimpleNamespace(stdout=json.dumps([state["releases"]]), stderr="")
        if args[:3] == ["gh", "release", "create"]:
            state["releases"].append({
                "id": 7, "tag_name": args[3], "draft": True, "body": "", "assets": [],
            })
            return SimpleNamespace(stdout="", stderr="")
        if args[:3] == ["gh", "release", "upload"]:
            name = Path(args[4]).name
            digest = release_assets.sha256_file(args[4])
            state["uploads"].append(name)
            state["releases"][0]["assets"].append({
                "id": 3, "name": name, "digest": f"sha256:{digest}",
            })
            return SimpleNamespace(stdout="", stderr="")
        if args[:2] == ["gh", "api"] and "--method" in args and "PATCH" in args:
            payload = json.loads(kwargs["input"])
            state["releases"][0]["body"] = payload["body"]
            return SimpleNamespace(stdout="", stderr="")
        raise AssertionError(args)

    monkeypatch.setattr(release_assets.subprocess, "run", fake_run)
    client = release_assets.GhReleaseClient("ThinkFlowLab/OpenDirector")
    result = release_assets.publish_assets(tmp_path, TAG, client, create_draft=True)
    assert result["uploaded"] == ["app.dmg"]
    draft = client.get_release(TAG)
    assert draft["draft"] is True
    assert docker_release.update_release_notes_for_tag(TAG, MANIFEST_DIGEST, client) is True
    assert docker_release.update_release_notes_for_tag(TAG, MANIFEST_DIGEST, client) is False
    assert "docker compose up -d" in client.get_release(TAG)["body"]


def test_release_upload_never_uses_clobber(monkeypatch):
    calls = []

    def fake_run(args, **kwargs):
        calls.append(args)
        return SimpleNamespace(stdout="", stderr="")

    monkeypatch.setattr(release_assets.subprocess, "run", fake_run)
    client = release_assets.GhReleaseClient("ThinkFlowLab/OpenDirector")
    client.upload_asset(TAG, Path("release-assets/app.dmg"))
    assert calls == [["gh", "release", "upload", TAG, "release-assets/app.dmg"]]
    assert "--clobber" not in calls[0]
    assert "--clobber" not in (ROOT / ".github/workflows/desktop-release.yml").read_text(encoding="utf-8")


def test_release_notes_include_image_version_digest_command_and_are_idempotent():
    notes = docker_release.update_release_notes("Existing notes\n", TAG, MANIFEST_DIGEST)
    assert "Existing notes" in notes
    assert notes.count(docker_release.NOTES_START) == 1
    assert notes.count(docker_release.NOTES_END) == 1
    assert f"ghcr.io/thinkflowlab/opendirector:{TAG}@{MANIFEST_DIGEST}" in notes
    assert f"- Version: `{TAG}`" in notes
    assert f"- Digest: `{MANIFEST_DIGEST}`" in notes
    assert "docker compose up -d" in notes
    assert docker_release.update_release_notes(notes, TAG, MANIFEST_DIGEST) == notes

    replaced = docker_release.update_release_notes(notes, TAG, OTHER_MANIFEST_DIGEST)
    assert replaced.count(docker_release.NOTES_START) == 1
    assert OTHER_MANIFEST_DIGEST in replaced
    assert MANIFEST_DIGEST not in replaced
    assert "Existing notes" in replaced


def test_release_notes_update_patches_only_when_body_changes():
    client = FakeReleaseClient({"id": 7, "tag_name": TAG, "draft": True, "body": "Old notes", "assets": []})
    assert docker_release.update_release_notes_for_tag(TAG, MANIFEST_DIGEST, client) is True
    assert len(client.updates) == 1
    assert docker_release.update_release_notes_for_tag(TAG, MANIFEST_DIGEST, client) is False
    assert len(client.updates) == 1


def test_ghcr_registry_queries_manifest_and_moves_latest():
    manifest = json.dumps({
        "schemaVersion": 2,
        "config": {"digest": IMAGE_ID},
        "layers": [],
    }).encode()
    manifest_headers = {
        "Content-Type": "application/vnd.oci.image.manifest.v1+json",
        "Docker-Content-Digest": MANIFEST_DIGEST,
    }

    class Response:
        def __init__(self, body, headers, status):
            self._body = body
            self.headers = headers
            self.status = status

        def read(self):
            return self._body

        def close(self):
            pass

    class Opener:
        def __init__(self):
            self.requests = []

        def __call__(self, request, timeout):
            self.requests.append((request.get_method(), request.full_url, dict(request.header_items()), request.data))
            if "/token?" in request.full_url:
                return Response(json.dumps({"token": "registry-token"}).encode(), {}, 200)
            if request.get_method() == "GET":
                return Response(manifest, manifest_headers, 200)
            return Response(b"", {"Docker-Content-Digest": MANIFEST_DIGEST}, 201)

    opener = Opener()
    registry = docker_release.GhcrRegistry(username="bot", token="secret", opener=opener)
    info = registry.get_tag(TAG)
    assert info == RegistryTag(MANIFEST_DIGEST, IMAGE_ID, manifest_headers["Content-Type"], manifest)
    assert registry.put_tag("latest", info) == MANIFEST_DIGEST
    token_call = opener.requests[0]
    assert token_call[0] == "GET"
    assert "Authorization" in token_call[2]
    get_call = opener.requests[1]
    assert get_call[2]["Authorization"] == "Bearer registry-token"
    put_call = opener.requests[2]
    assert put_call[0] == "PUT"
    assert put_call[1].endswith("/manifests/latest")
    assert put_call[3] == manifest


def test_ghcr_registry_refreshes_token_once_after_401():
    manifest = json.dumps({
        "schemaVersion": 2,
        "config": {"digest": IMAGE_ID},
        "layers": [],
    }).encode()
    headers = {
        "Content-Type": "application/vnd.oci.image.manifest.v1+json",
        "Docker-Content-Digest": MANIFEST_DIGEST,
    }

    class Response:
        def __init__(self, body, headers, status):
            self._body = body
            self.headers = headers
            self.status = status

        def read(self):
            return self._body

        def close(self):
            pass

    state = {"tokens": 0, "auth_headers": []}

    def opener(request, timeout):
        if "/token?" in request.full_url:
            state["tokens"] += 1
            return Response(json.dumps({"token": f"token-{state['tokens']}"}).encode(), {}, 200)
        state["auth_headers"].append(dict(request.header_items())["Authorization"])
        if len(state["auth_headers"]) == 1:
            raise urllib.error.HTTPError(request.full_url, 401, "Unauthorized", {}, None)
        return Response(manifest, headers, 200)

    registry = docker_release.GhcrRegistry(username="bot", token="secret", opener=opener)
    info = registry.get_tag(TAG)
    assert info.digest == MANIFEST_DIGEST
    assert state["tokens"] == 2
    assert state["auth_headers"] == ["Bearer token-1", "Bearer token-2"]


def condition_runs(job, results, *, event_name, repository="ThinkFlowLab/OpenDirector", source_run_id="", cancelled=False, deleted=False):
    condition = job["if"].strip()
    if condition.startswith("${{") and condition.endswith("}}"):
        condition = condition[3:-2].strip()
    condition = condition.replace("!cancelled()", repr(not cancelled))
    condition = condition.replace("!github.event.deleted", repr(not deleted))
    condition = condition.replace("inputs.source-run-id", repr(source_run_id))
    condition = condition.replace("github.event_name", repr(event_name))
    condition = condition.replace("github.repository", repr(repository))
    for name, result in results.items():
        condition = condition.replace(f"needs.{name}.result", repr(result))
    condition = condition.replace("&&", " and ").replace("||", " or ")

    def value(node):
        if isinstance(node, ast.BoolOp):
            combine = all if isinstance(node.op, ast.And) else any
            return combine(value(operand) for operand in node.values)
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
            return not value(node.operand)
        if isinstance(node, ast.Compare):
            assert len(node.ops) == 1 and isinstance(node.ops[0], (ast.Eq, ast.NotEq))
            equal = ast.literal_eval(node.left) == ast.literal_eval(node.comparators[0])
            return equal if isinstance(node.ops[0], ast.Eq) else not equal
        return ast.literal_eval(node)

    return value(ast.parse(condition, mode="eval").body)


def test_docker_jobs_run_only_for_push_or_source_run_recovery():
    jobs = yaml.safe_load((ROOT / ".github/workflows/desktop-release.yml").read_text(encoding="utf-8"))["jobs"]
    docker = jobs["docker"]
    publish = jobs["publish-docker"]
    assert condition_runs(docker, {}, event_name="push") is True
    assert condition_runs(docker, {}, event_name="push", repository="someone/fork") is False
    assert condition_runs(docker, {}, event_name="push", deleted=True) is False
    assert condition_runs(docker, {}, event_name="workflow_dispatch", source_run_id="") is False
    assert condition_runs(docker, {}, event_name="workflow_dispatch", source_run_id="42") is False
    assert condition_runs(docker, {}, event_name="release") is False

    assert condition_runs(
        publish, {"attach-installers": "success", "docker": "success"}, event_name="push",
    ) is True
    assert condition_runs(
        publish, {"attach-installers": "success", "docker": "skipped"}, event_name="push",
    ) is False
    assert condition_runs(
        publish, {"attach-installers": "success", "docker": "failure"}, event_name="push",
    ) is False
    assert condition_runs(
        publish, {"attach-installers": "success", "docker": "skipped"},
        event_name="workflow_dispatch", source_run_id="42",
    ) is True
    assert condition_runs(
        publish, {"attach-installers": "success", "docker": "skipped"},
        event_name="workflow_dispatch", source_run_id="",
    ) is False
    assert condition_runs(
        publish, {"attach-installers": "success", "docker": "success"},
        event_name="workflow_dispatch", source_run_id="",
    ) is False
    assert condition_runs(
        publish, {"attach-installers": "success", "docker": "skipped"},
        event_name="workflow_dispatch", source_run_id="",
    ) is False
    assert condition_runs(
        publish, {"attach-installers": "success", "docker": "success", "wheels": "success"},
        event_name="release",
    ) is False
    assert condition_runs(
        publish, {"attach-installers": "success", "docker": "success"},
        event_name="push", repository="someone/fork",
    ) is False


def test_workflow_wires_read_only_build_and_privileged_publish_jobs():
    release = yaml.safe_load((ROOT / ".github/workflows/desktop-release.yml").read_text(encoding="utf-8"))
    smoke = yaml.safe_load((ROOT / ".github/workflows/docker-smoke.yml").read_text(encoding="utf-8"))
    release_text = (ROOT / ".github/workflows/desktop-release.yml").read_text(encoding="utf-8")
    smoke_text = (ROOT / ".github/workflows/docker-smoke.yml").read_text(encoding="utf-8")

    assert release[True]["release"] == {"types": ["published"]}
    assert release["permissions"] == {"actions": "read", "contents": "read"}
    assert "github.event_name != 'release'" in release["jobs"]["installers"]["if"]
    assert "github.event_name == 'push'" in release["jobs"]["docker"]["if"]
    assert release["jobs"]["docker"]["uses"] == "./.github/workflows/docker-smoke.yml"
    assert "release-tag" in release["jobs"]["docker"]["with"]

    assert smoke["permissions"] == {"contents": "read"}
    assert "release-tag" in smoke[True]["workflow_call"]["inputs"]
    assert "docker push" not in smoke_text
    assert "docker login" not in smoke_text
    assert "--platform linux/amd64" in smoke_text
    assert "name: docker-release" in smoke_text

    assert smoke["jobs"]["build"]["steps"][0]["with"]["persist-credentials"] is False

    publish = release["jobs"]["publish-docker"]
    assert set(publish["needs"]) == {"docker", "attach-installers"}
    assert publish["permissions"] == {"actions": "read", "contents": "write", "packages": "write"}
    assert "needs.docker.result == 'success'" in publish["if"]
    assert "github.event_name == 'workflow_dispatch'" in publish["if"]
    assert "inputs.source-run-id != ''" in publish["if"]
    publish_text = "\n".join(step.get("run", "") for step in publish["steps"])
    assert "scripts.ci.docker_release publish-image" in publish_text
    assert "scripts.ci.release_assets upload" in publish_text
    assert "--allow-published" in publish_text
    assert "scripts.ci.docker_release update-notes" in publish_text

    promote = release["jobs"]["promote-latest"]
    assert promote["permissions"] == {"contents": "read", "packages": "write"}
    assert promote["concurrency"] == {"group": "ghcr-latest", "cancel-in-progress": False}
    assert "github.event_name == 'release'" in promote["if"]
    assert promote["if"].count("prerelease == false") == 1
    assert promote["if"].count("draft == false") == 1
    assert "scripts.ci.docker_release promote-latest" in "\n".join(
        step.get("run", "") for step in promote["steps"]
    )

    for name in ("installers", "wheels", "attach-installers", "publish-pypi", "docker"):
        assert "packages: write" not in yaml.safe_dump(release["jobs"][name])
    assert "--clobber" not in release_text
    attach_scripts = [step.get("run", "") for step in release["jobs"]["attach-installers"]["steps"]]
    assert any("scripts.ci.release_assets upload" in script for script in attach_scripts)
    assert any("--allow-published" in script for script in attach_scripts)
