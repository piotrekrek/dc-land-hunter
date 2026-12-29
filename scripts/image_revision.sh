#!/usr/bin/env bash
# The commit that last changed what goes into an image: `image_revision.sh python` or `image_revision.sh web`.
# deploy.sh stamps it on the image, and `ssh dclh-qa version` compares the two. Not simply HEAD: then every deploy
# would rebuild and restart the workers, also when only the web app or a document changed.
set -euo pipefail
cd "$(dirname "$0")/.."

case "${1:-}" in
  python)
    paths=(pyproject.toml uv.lock .python-version pipeline api config infra/crontab infra/host_sample.sh
      infra/docker/python.Dockerfile data/discovery data/manual)
    ;;
  web) paths=(web infra/Caddyfile infra/docker/web.Dockerfile) ;;
  *) echo "usage: image_revision.sh python|web" >&2; exit 2 ;;
esac
git log -1 --format=%H -- "${paths[@]}"
