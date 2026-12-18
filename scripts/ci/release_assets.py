import argparse
import hashlib
import json
import os
import re
import subprocess
from pathlib import Path


REPOSITORY = "ThinkFlowLab/OpenDirector"


class ReleaseError(RuntimeError):
    pass


def sha256_file(path):
    with Path(path).open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def normalize_sha256(value):
    if value is None:
        return None
    text = str(value).strip().lower()
    if not text:
        return None
    if text.startswith("sha256:"):
        text = text[7:]
    if not re.fullmatch(r"[0-9a-f]{64}", text):
        raise ReleaseError(f"Invalid SHA-256 digest: {value!r}")
    return text


def canonical_digest(value):
    return f"sha256:{normalize_sha256(value)}"


def remote_digest(client, asset):
    digest = normalize_sha256(asset.get("digest"))
    if digest is not None:
        return digest
    return normalize_sha256(client.asset_digest(asset))


def local_assets(directory):
    directory = Path(directory)
    if not directory.is_dir():
        raise ReleaseError(f"Release asset directory is missing: {directory}")
    assets = {path.name: path for path in sorted(directory.iterdir()) if path.is_file()}
    if not assets:
        raise ReleaseError(f"Release asset directory is empty: {directory}")
    return assets


def plan_uploads(local, remote):
    skipped = []
    uploads = []
    for name, digest in sorted(local.items()):
        if name in remote:
            if remote[name] != digest:
                raise ReleaseError(f"Release asset {name} already exists with different content")
            skipped.append(name)
        else:
            uploads.append(name)
    return skipped, uploads


def publish_assets(directory, tag, client, *, create_draft=False, allow_published=False):
    release = client.get_release(tag)
    if release is None:
        if not create_draft:
            raise ReleaseError(f"Release {tag} does not exist")
        client.create_draft(tag)
        release = client.get_release(tag)
        if release is None:
            raise ReleaseError(f"Release {tag} was not created")
    if release.get("draft") is not True and not allow_published:
        raise ReleaseError(f"Release {tag} is already published")
    paths = local_assets(directory)
    local = {name: sha256_file(path) for name, path in paths.items()}
    remote = {
        asset["name"]: remote_digest(client, asset)
        for asset in release.get("assets", [])
        if isinstance(asset, dict) and isinstance(asset.get("name"), str)
    }
    skipped, uploads = plan_uploads(local, remote)
    for name in uploads:
        client.upload_asset(tag, paths[name])
    return {"tag": tag, "uploaded": uploads, "skipped": skipped}


def update_release_body(tag, transform, client):
    release = client.get_release(tag)
    if release is None:
        raise ReleaseError(f"Release {tag} does not exist")
    current = release.get("body") or ""
    updated = transform(current)
    if updated == current:
        return False
    client.update_body(release["id"], updated)
    return True


class GhReleaseClient:
    def __init__(self, repository=None):
        self.repository = repository or os.environ.get("GITHUB_REPOSITORY") or REPOSITORY

    def _run(self, args, *, input_text=None):
        return subprocess.run(args, input=input_text, text=True, check=True, capture_output=True)

    def get_release(self, tag):
        try:
            result = self._run([
                "gh", "api", "--paginate", "--slurp",
                f"repos/{self.repository}/releases?per_page=100",
            ])
        except subprocess.CalledProcessError as error:
            detail = (error.stderr or "") + (error.stdout or "")
            raise ReleaseError(f"Failed to list releases for {tag}: {detail.strip()}") from error
        for page in json.loads(result.stdout):
            for release in page:
                if isinstance(release, dict) and release.get("tag_name") == tag:
                    return release
        return None

    def create_draft(self, tag):
        self._run(["gh", "release", "create", tag, "--verify-tag", "--draft", "--generate-notes"])

    def upload_asset(self, tag, path):
        self._run(["gh", "release", "upload", tag, str(path)])

    def asset_bytes(self, asset):
        asset_id = asset.get("id")
        if not isinstance(asset_id, int):
            raise ReleaseError("Release asset metadata has no asset ID")
        result = subprocess.run(
            [
                "gh", "api", "-H", "Accept: application/octet-stream",
                f"repos/{self.repository}/releases/assets/{asset_id}",
            ],
            check=True,
            capture_output=True,
        )
        return result.stdout

    def asset_digest(self, asset):
        return hashlib.sha256(self.asset_bytes(asset)).hexdigest()

    def download_asset(self, asset):
        return self.asset_bytes(asset)

    def update_body(self, release_id, body):
        self._run(
            ["gh", "api", "--method", "PATCH", f"repos/{self.repository}/releases/{release_id}", "--input", "-"],
            input_text=json.dumps({"body": body}),
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    subcommands = parser.add_subparsers(dest="command", required=True)
    upload = subcommands.add_parser("upload")
    upload.add_argument("--tag", required=True)
    upload.add_argument("--directory", type=Path, required=True)
    upload.add_argument("--create-draft", action="store_true")
    upload.add_argument("--allow-published", action="store_true")
    args = parser.parse_args()
    result = publish_assets(
        args.directory, args.tag, GhReleaseClient(),
        create_draft=args.create_draft, allow_published=args.allow_published,
    )
    print(json.dumps(result, ensure_ascii=False))
