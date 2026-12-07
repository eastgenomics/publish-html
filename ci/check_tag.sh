#!/bin/bash
# Exit 0 only if the tag (e.g. v0.1.0) is "v" + the version in pyproject.toml.
#   ci/check_tag.sh "$GITHUB_REF_NAME"
set -euo pipefail
version=$(grep -Po '(?<=^version = ")[^"]+' pyproject.toml)
if [ "${1:-}" != "v${version}" ]; then
    echo "ERROR: tag '${1:-}' does not match pyproject.toml version ${version}" >&2
    exit 1
fi
