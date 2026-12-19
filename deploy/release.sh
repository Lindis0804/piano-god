#!/bin/bash
# Executed as root by a per-service SSM Command document.
set -euo pipefail
service=$1
repository=$2
region=$3
digest=$4
[[ "$digest" =~ ^sha256:[0-9a-f]{64}$ ]]
name=piano-$service
export AWS_DEFAULT_REGION=$region
exec 9>/run/piano-release.lock
flock -w 300 9
cloud-init status --wait >/dev/null || { journalctl -u cloud-final --no-pager -n 10; exit 1; }
registry=${repository%%/*}
export DOCKER_CONFIG
DOCKER_CONFIG=$(mktemp -d)
trap 'rm -rf "$DOCKER_CONFIG"' EXIT
aws ecr get-login-password | docker login --username AWS --password-stdin "$registry"
image="$repository@$digest"
docker pull "$image"

options=(--network piano --restart unless-stopped --security-opt no-new-privileges
         --log-opt max-size=10m --log-opt max-file=3 --cap-drop ALL)
case "$service" in
  api)
    options+=(--env-file /etc/piano.env --mount type=bind,src=/var/lib/piano,dst=/data)
    ;;
  web)
    options+=(-p 127.0.0.1:8080:8080)
    ;;
  *) exit 2 ;;
esac

# Keep the stopped predecessor until the next release.
if docker container inspect "$name" >/dev/null 2>&1; then
  if docker container inspect "$name-previous" >/dev/null 2>&1; then
    docker rm "$name-previous"
  fi
  docker stop -t 30 "$name"
  docker rename "$name" "$name-previous" || { docker start "$name"; exit 1; }
fi
rollback() {
  docker logs --tail 15 "$name" 2>&1 || true
  docker rm -f "$name" >/dev/null 2>&1 || true
  if docker container inspect "$name-previous" >/dev/null 2>&1; then
    docker rename "$name-previous" "$name"
    docker start "$name"
  fi
  exit 1
}
docker run -d --name "$name" "${options[@]}" "$image" || rollback
for attempt in {1..24}; do
  health=$(docker inspect "$name" | python3 -c 'import json,sys; print(json.load(sys.stdin)[0]["State"]["Health"]["Status"])') || rollback
  if [[ $health == healthy ]]; then
    echo "$name ready at $digest"
    docker image prune -f --filter "label=io.pianogod.service=$service" --all || true
    exit 0
  fi
  [[ $health != unhealthy ]] || rollback
  sleep 3
done
rollback
