#!/usr/bin/env bash
set -uo pipefail
cd "$(dirname "$0")/.."

log="${LOG:-results/failure-docker.txt}"
probe_out="$(mktemp)"
: > "$log"

say() {
  printf '%s\n' "$*" | tee -a "$log"
}

step() {
  say ""
  say "## $1 ($(date -u +%H:%M:%S) UTC)"
}

now() {
  date -u +%Y-%m-%dT%H:%M:%SZ
}

health() {
  for service in auth chat; do
    for id in $(docker compose ps -q "$service"); do
      name=$(docker inspect --format '{{.Name}}' "$id" | tr -d /)
      result=$(docker exec "$id" python -c '
import os, urllib.error, urllib.request
try:
    response = urllib.request.urlopen("http://127.0.0.1:" + os.environ["PORT"] + "/health", timeout=5)
    print(response.status, response.read().decode())
except urllib.error.HTTPError as error:
    print(error.code, error.read().decode())
except Exception as error:
    print("error", type(error).__name__)
' 2>&1)
      say "health $name: $result"
    done
  done
}

load() {
  local label=$1
  shift
  local output
  output=$(docker run --rm --network prosa-chat_default -u "$(id -u):$(id -g)" \
    -v "$PWD/scripts:/app/scripts:ro" prosa-chat-chat python scripts/load_test.py \
    --url http://gateway --users 100 --groups 20 --rounds 3 --label "$label" --output /tmp/load.json ${@+"$@"})
  say "load: $(printf '%s' "$output" | python3 -I -c '
import json, sys
d = json.loads(sys.stdin.read())
print("passed=%s run_id=%s deliveries=%s/%s acks=%s/%s connections=%s latency_ms=%s errors=%s" % (
    d.get("passed"), d.get("run_id"), d.get("deliveries"), d.get("expected_deliveries"),
    d.get("acks"), d.get("messages_sent"), d.get("connections_by_instance"), d.get("latency_ms"), d.get("errors")))
')"
}

gateway() {
  local lines
  lines=$(docker compose logs --no-color --no-log-prefix --since "$1" gateway 2>&1)
  say "gateway requests: $(printf '%s\n' "$lines" | grep -c -E '^[0-9]{4}-')"
  say "gateway responses >= 500: $(printf '%s\n' "$lines" | grep -E '^[0-9]{4}-' | awk '$4 >= 500' | wc -l | tr -d ' ')"
  say "gateway retried on another upstream: $(printf '%s\n' "$lines" | grep -E '^[0-9]{4}-' | awk '$5 ~ /,$/' | wc -l | tr -d ' ')"
  printf '%s\n' "$lines" | grep -E '^[0-9]{4}/' | grep -E 'connect\(\) failed|no live upstreams|timed out' | sed 's/, client:.*//' | sort | uniq -c | sed 's/^/gateway error: /' | tee -a "$log"
}

restore() {
  docker compose up -d --wait --scale chat=2 --no-recreate > /dev/null 2>&1
  sleep 6
  say "restored: $(docker compose ps --format '{{.Name}} {{.Status}}' | tr '\n' ';')"
}

kill_first() {
  local id name
  id=$(docker compose ps -q "$1" | head -1)
  name=$(docker inspect --format '{{.Name}}' "$id" | tr -d /)
  docker kill "$id" > /dev/null
  say "killed $name ($(docker inspect --format '{{.Config.Hostname}}' "$id"))"
}

step "Baseline"
health

step "One chat replica killed"
since=$(now)
kill_first chat
health
load "failure: chat replica killed" --min-replicas 1
gateway "$since"
restore

step "One auth replica killed"
since=$(now)
kill_first auth
health
load "failure: auth replica killed"
gateway "$since"
restore

step "One chat and one auth replica killed together"
since=$(now)
kill_first chat
kill_first auth
health
load "failure: chat and auth replicas killed" --min-replicas 1
gateway "$since"
restore

step "Database stopped and started"
docker run -i --rm --network prosa-chat_default prosa-chat-chat python - > "$probe_out" 2>&1 <<'EOF' &
import asyncio, json, secrets, time
from aiohttp import ClientSession

URL = "http://gateway"


async def main():
    run = secrets.token_hex(4)
    password = secrets.token_urlsafe(12)
    report = {"run_id": run}
    async with ClientSession() as client:
        async def call(method, path, data=None, token=None):
            headers = {"Authorization": f"Bearer {token}"} if token else {}
            async with client.request(method, URL + path, json=data, headers=headers) as response:
                return response.status, await response.json(content_type=None)

        users = []
        for suffix in ("a", "b"):
            data = {"username": f"fp_{run}_{suffix}", "password": password}
            await call("POST", "/api/auth/register", data)
            users.append((await call("POST", "/api/auth/login", data))[1])
        _, room = await call("POST", "/api/chat/rooms", {"kind": "direct", "members": [users[1]["user"]["id"]]}, users[0]["token"])
        ws = await client.ws_connect(URL + "/ws")
        await ws.send_json({"type": "auth", "token": users[0]["token"]})
        report["instance"] = (await ws.receive_json(timeout=5))["instance"]

        async def send(content, client_id, wait=5):
            await ws.send_json({"type": "send", "room_id": room["id"], "content": content, "client_id": client_id})
            deadline = time.monotonic() + wait
            while time.monotonic() < deadline:
                try:
                    frame = await ws.receive_json(timeout=max(0.1, deadline - time.monotonic()))
                except asyncio.TimeoutError:
                    break
                except TypeError:
                    return {"closed": True, "close_code": ws.close_code}
                if frame.get("type") in ("ack", "error") and (frame.get("message") or {}).get("client_id", frame.get("client_id")) == client_id:
                    return {"type": frame["type"], "status": frame.get("status"), "error": frame.get("error")}
            return {"type": "timeout"}

        report["before"] = await send("antes", "before")
        print("READY", flush=True)
        await asyncio.sleep(4)
        report["during"] = await send("durante", "during")
        report["socket_open_during_outage"] = not ws.closed
        login_status, _ = await call("POST", "/api/auth/login", {"username": f"fp_{run}_a", "password": password})
        report["login_status_during_outage"] = login_status
        started, attempts = time.monotonic(), 0
        while time.monotonic() - started < 90:
            attempts += 1
            result = await send("depois", f"after-{attempts}", wait=2)
            if result.get("type") == "ack":
                break
            await asyncio.sleep(1)
        report["after"] = result
        report["after_attempts"] = attempts
        report["seconds_until_send_succeeded"] = round(time.monotonic() - started, 2)
        report["same_socket_after_recovery"] = not ws.closed
        status, history = await call("GET", f"/api/chat/rooms/{room['id']}/messages", token=users[0]["token"])
        report["history"] = [m["content"] for m in history.get("messages", [])] if status == 200 else status
        await ws.close()
    print(json.dumps(report, ensure_ascii=False), flush=True)


asyncio.run(main())
EOF
probe=$!
for _ in $(seq 60); do
  grep -q READY "$probe_out" && break
  sleep 0.5
done
say "probe connected; stopping db"
docker compose stop db > /dev/null 2>&1
sleep 2
health
sleep 6
say "starting db"
docker compose up -d --wait db > /dev/null 2>&1
wait "$probe"
say "probe: $(grep -v READY "$probe_out")"
sleep 2
health
since=$(now)
load "after database restart"
gateway "$since"
say "final: $(docker compose ps --format '{{.Name}} {{.Status}}' | tr '\n' ';')"
rm -f "$probe_out"
