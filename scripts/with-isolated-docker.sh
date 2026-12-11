#!/usr/bin/env bash
set -euo pipefail

DOCKER_CONFIG="$(mktemp -d)"
export DOCKER_CONFIG

cleanup() {
  rm -rf "$DOCKER_CONFIG"
}
trap cleanup EXIT

printf '{"auths":{"isolation.invalid":{}}}\n' > "$DOCKER_CONFIG/config.json"

if [ -d "${HOME}/.docker/cli-plugins" ]; then
  ln -s "${HOME}/.docker/cli-plugins" "$DOCKER_CONFIG/cli-plugins"
fi

"$@"
