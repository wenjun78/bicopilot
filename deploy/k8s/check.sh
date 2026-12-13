#!/usr/bin/env bash
# The checks CI runs after `kubectl apply -k deploy/k8s`. They work against any cluster kubectl points at.
#   1. the rollout finishes with two ready API replicas
#   2. both replicas use Redis, and an answer computed by one is a cache hit on the other
#   3. the Service keeps answering while a rolling restart replaces every replica
set -euo pipefail

NS=bicopilot
SELECTOR=app.kubernetes.io/name=bicopilot,app.kubernetes.io/component=api
HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
QUESTION='{"question":"revenue by region 2017"}'
IN_ACTIONS=${GITHUB_ACTIONS:-false}

k() { kubectl -n "$NS" "$@"; }

note() {  # a line in the log, and an annotation on the run under GitHub Actions
  echo "$1: $2"
  if [ "$IN_ACTIONS" = "true" ]; then echo "::notice title=$1::$2"; fi
}

diagnose() {  # what the cluster looked like, short enough for one annotation
  {
    k get pods -o wide 2>&1 | cut -c1-150
    k get events --sort-by=.lastTimestamp 2>&1 | tail -n 12 | cut -c1-190
  } | head -c 3500
}

fail() {
  echo "FAILED: $*" >&2
  local state
  state=$(diagnose || true)
  echo "$state" >&2
  if [ "$IN_ACTIONS" = "true" ]; then
    state=${state//'%'/'%25'}
    state=${state//$'\n'/'%0A'}
    echo "::error title=Kubernetes check::$*%0A${state}"
  fi
  exit 1
}

trap 'fail "command failed at line $LINENO: $BASH_COMMAND"' ERR

# 1. The rollout finishes.
k rollout status deployment/bicopilot-redis --timeout=180s
k rollout status deployment/bicopilot --timeout=300s
ready=$(k get deployment bicopilot -o jsonpath='{.status.readyReplicas}')
[ "${ready:-0}" = "2" ] || fail "expected 2 ready API replicas, found ${ready:-0}"
note "Rollout" "2 of 2 API replicas ready"

# 2. One cache for both replicas: ask the first, then the second.
k exec deployment/bicopilot-redis -- redis-cli flushdb >/dev/null
mapfile -t pods < <(k get pods -l "$SELECTOR" --field-selector=status.phase=Running -o name)
[ "${#pods[@]}" = "2" ] || fail "expected 2 running API pods, found ${#pods[@]}"
k port-forward "${pods[0]}" 18080:8080 >/dev/null 2>&1 &
forward_a=$!
k port-forward "${pods[1]}" 18081:8080 >/dev/null 2>&1 &
forward_b=$!
trap 'kill "$forward_a" "$forward_b" 2>/dev/null || true' EXIT
for port in 18080 18081; do
  health=""
  for _ in $(seq 1 30); do
    health=$(curl -fsS "http://localhost:$port/healthz" 2>/dev/null || true)
    if [ -n "$health" ]; then break; fi
    sleep 1
  done
  case "$health" in
    *'"cache":"redis"'*) ;;
    *) fail "the replica on port $port is not using Redis: ${health:-no answer}" ;;
  esac
done
first=$(curl -fsS -X POST http://localhost:18080/chat -H 'content-type: application/json' -d "$QUESTION")
case "$first" in
  *'"cached":true'*) fail "the first replica answered from a cache that was just emptied" ;;
  *'"status":"answered"'*) ;;
  *) fail "the first replica did not answer: $(echo "$first" | cut -c1-300)" ;;
esac
second=$(curl -fsS -X POST http://localhost:18081/chat -H 'content-type: application/json' -d "$QUESTION")
case "$second" in
  *'"cached":true'*) ;;
  *) fail "the second replica recomputed the answer instead of reading the shared cache" ;;
esac
kill "$forward_a" "$forward_b" 2>/dev/null || true
note "Shared cache" "an answer computed by one replica was a cache hit on the other"

# 3. Requests through the Service while every replica is replaced.
k delete pod rollout-probe --ignore-not-found >/dev/null
k apply -f "$HERE/checks/probe-pod.yaml" >/dev/null
k wait --for=condition=Ready pod/rollout-probe --timeout=120s >/dev/null
sleep 5  # a baseline before anything changes
k rollout restart deployment/bicopilot >/dev/null
k rollout status deployment/bicopilot --timeout=300s
sleep 15  # the replaced pods are still shutting down
k exec rollout-probe -- touch /tmp/stop
phase=Running
for _ in $(seq 1 40); do
  phase=$(k get pod rollout-probe -o jsonpath='{.status.phase}')
  if [ "$phase" = "Succeeded" ] || [ "$phase" = "Failed" ]; then break; fi
  sleep 1
done
k logs rollout-probe | tail -n 15
summary=$(k logs rollout-probe | tail -n 1)
[ "$phase" = "Succeeded" ] || fail "requests failed during the rolling restart: $summary"
note "Rolling restart" "$summary through the Service while both replicas were replaced"
k delete pod rollout-probe --wait=false >/dev/null
