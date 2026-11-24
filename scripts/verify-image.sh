#!/usr/bin/env bash
set -euo pipefail

image=$1
container=$(docker run -d -p 127.0.0.1::8080 \
  -e STATUS_USER=ci -e STATUS_PASSWORD=ci-smoke-password "$image")
cleanup() {
  if (( $? != 0 )); then
    docker logs "$container" >&2 || true
  fi
  docker rm -f "$container" >/dev/null
}
trap cleanup EXIT
endpoint=$(docker port "$container" 8080/tcp)

curl --fail --silent --show-error --retry 10 --retry-all-errors --retry-delay 1 \
  --max-time 3 --output /dev/null "http://$endpoint/healthz"
curl --fail --silent --show-error --max-time 3 "http://$endpoint/healthz" | grep -Fx ok
test "$(curl --silent --output /dev/null --write-out '%{http_code}' "http://$endpoint/")" = 401
curl --fail --silent --show-error --user 'ci:ci-smoke-password' \
  "http://$endpoint/" | grep -F 'GitOps Cluster Lab'
