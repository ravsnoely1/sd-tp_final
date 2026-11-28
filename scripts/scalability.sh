#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."

rate="${RATE:-50}"
runs="${RUNS:-3}"
sizes="${SIZES:-1 2 3}"
out="${OUT:-results/scalability}"
limit=""
if [ -n "${CHAT_CPUS:-}" ]; then
  export COMPOSE_FILE="compose.yaml:compose.cpu-limit.yaml"
  limit="; chat cpus $CHAT_CPUS"
fi
mkdir -p "$out"
docker compose up -d --wait --scale chat=2

load() {
  docker run --rm --network prosa-chat_default -u "$(id -u):$(id -g)" \
    -v "$PWD/scripts:/app/scripts:ro" -v "$PWD/results:/app/results" \
    prosa-chat-chat python scripts/load_test.py --url http://gateway "$@"
}

wait_replicas() {
  local expected=$1
  for _ in $(seq 90); do
    local total healthy
    total=$(docker compose ps -q chat | wc -l | tr -d ' ')
    healthy=$(docker compose ps chat --format '{{.Health}}' | grep -c '^healthy$' || true)
    if [ "$total" = "$expected" ] && [ "$healthy" = "$expected" ]; then
      sleep 6
      return 0
    fi
    sleep 1
  done
  echo "chat replicas not ready: expected $expected" >&2
  return 1
}

sample() {
  while true; do
    docker stats --no-stream --format '{{.Name}} {{.CPUPerc}} {{.MemUsage}}' | sed "s/^/$(date -u +%H:%M:%S) /"
    sleep 1
  done
}

for run in $(seq "$runs"); do
  for n in $sizes; do
    docker compose up -d --scale chat="$n" --no-recreate
    wait_replicas "$n"
    load --users 10 --groups 2 --rounds 1 --min-replicas "$n" --label "warm-up" --output /tmp/warm-up.json > /dev/null
    for mode in burst paced; do
      name="chat${n}-${mode}-run${run}"
      args=(--users 100 --groups 20 --rounds 3 --min-replicas "$n" --label "Docker; PostgreSQL; Nginx; auth 2; chat $n; $mode$limit" --output "$out/$name.json")
      if [ "$mode" = paced ]; then
        args+=(--rate "$rate")
      fi
      sample > "$out/$name-stats.txt" &
      sampler=$!
      if load "${args[@]}" > /dev/null; then
        echo "$name passed"
      else
        echo "$name FAILED"
      fi
      kill "$sampler"
      wait "$sampler" 2> /dev/null || true
    done
  done
done

unset COMPOSE_FILE
docker compose up -d --wait --scale chat=2
