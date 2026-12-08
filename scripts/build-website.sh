#!/usr/bin/env bash
set -euo pipefail

output=${1:?Usage: bash scripts/build-website.sh OUTPUT_DIRECTORY}
root=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)

node --check "$root/website/site.mjs"
node --check "$root/website/ambient.mjs"
node --check "$root/website/language.mjs"
mkdir -p "$output"
node "$root/website/build.mjs" "$output"
cp "$root"/website/{site.css,showcase.css,ambient.mjs,site.mjs,language.mjs,messages.mjs,logo.png,google1f24642ba4569e92.html} "$output/"
cp "$root/docs/guides/assets/dota2-short-film-canvas.jpg" "$output/canvas.jpg"
cp "$root/docs/guides/assets/opendirector-creative-agent-poster.jpg" "$output/poster.jpg"
cp "$root/docs/guides/assets/dsh-plugin-install.jpg" "$output/dsh-install.jpg"
cp "$root/docs/guides/assets/opendirector-wechat-group-3.png" "$output/community-wechat.png"
cp "$root/docs/guides/assets/star-opendirector.gif" "$output/star.gif"
cp "$root/docs/guides/assets/star-opendirector.png" "$output/star.png"
mkdir -p "$output/film" "$output/motion"
cp "$root"/website/film/*.jpg "$output/film/"
cp "$root/website/film/office-preview.mp4" "$output/film/"
cp "$root/docs/guides/assets/dota2-short-film.mp4" "$output/film/we-can-still-win.mp4"
cp "$root/website/motion/poster.jpg" "$output/motion/poster.jpg"
motion_dir=$(mktemp -d "$output/motion/.download.XXXXXX")
trap 'rm -rf "$motion_dir"' EXIT
curl --fail --location --silent --show-error --retry 3 --max-time 90 \
  'https://github.com/user-attachments/assets/ba7e2e00-6fd0-4af9-ba8a-e1fbc6dfa11d?download=1' \
  --output "$motion_dir/motion-studio-demo.mp4"
(cd "$motion_dir" && printf '%s  %s\n' \
  '48ed3653ac4929af55716787f106f6295f489b6c1ef533c46d610f68981fe8cc' \
  'motion-studio-demo.mp4' | shasum -a 256 --check)
mv "$motion_dir/motion-studio-demo.mp4" "$output/motion/"
