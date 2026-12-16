#!/usr/bin/env bash
# Exercise the exact image by config digest. No published ports or external network.
set -euo pipefail
image=${1:?expected image ID}
version=${2:?expected version}
architecture=${3:?expected architecture}
[[ "$image" =~ ^sha256:[a-f0-9]{64}$ ]]
[[ $(docker image inspect --format '{{.Os}}/{{.Architecture}}' "$image") == "linux/$architecture" ]]
container=$(docker run --pull=never --detach --network=none --volume /data \
  --env SIGNAL_ARCADE_BIND=127.0.0.1 --env SIGNAL_ARCADE_DEMO_MODE=true "$image")
trap 'docker rm --force --volumes "$container" >/dev/null' EXIT
for phase in initial restart; do
  if [[ "$phase" == restart ]]; then
    docker restart "$container" >/dev/null
  fi
  docker exec -i "$container" python - "$phase" "$version" "$architecture" <<'PY'
import json
import os
import platform
import re
import sys
import time
from urllib.request import Request, urlopen

import numpy as np
import xgboost as xgb
from solders.pubkey import Pubkey

phase, version, architecture = sys.argv[1:]
assert os.geteuid() != 0
assert platform.machine() == {"amd64": "x86_64", "arm64": "aarch64"}[architecture]
assert bytes(Pubkey.default()) == bytes(32)
matrix = xgb.DMatrix(np.array([[0.], [1.]]), label=[0., 1.])
assert len(xgb.train({"nthread": 1}, matrix, 1).predict(matrix)) == 2

def request(path, data=None):
    body = json.dumps(data).encode() if data is not None else None
    req = Request("http://127.0.0.1:8765" + path, data=body,
                  headers={"Content-Type": "application/json"})
    with urlopen(req, timeout=5) as response:
        assert response.status == 200
        return response.read()

def api(path, data=None):
    return json.loads(request("/api/v1/" + path, data))

for _ in range(60):
    try:
        health = api("health")
        if health["ok"]:
            break
    except OSError:
        pass
    time.sleep(0.5)
else:
    raise RuntimeError("paper service did not become ready")
assert health["paper_only"] and health["database_ok"] and health["version"] == version
assert health["background_tasks"] and all(health["background_tasks"].values())
asset = re.search(r'src="(/assets/[^"]+\.js)"', request("/").decode())
assert asset and len(request(asset[1])) > 100
state = api("snapshot")
assert state["demo_mode"] and state["paper_only"] and state["learning"]["demo_excluded"]
assert state["version"] == version
if phase == "initial":
    assert not state["portfolio"]["initialized"]
    setup = api("portfolio/setup", {"quote_currency": "SOL", "starting_amount": "10"})
    assert setup["starting_minor"] == 10_000_000_000
    assert api("engine/start", {})["running"]
    for _ in range(30):
        if api("snapshot")["events"].get("trade", 0):
            break
        time.sleep(0.5)
    else:
        raise RuntimeError("no synthetic trades observed")
    assert not api("engine/stop", {})["running"]
else:
    assert state["portfolio"]["initialized"] and state["portfolio"]["quote_currency"] == "SOL"
    assert not state["running"]
print(architecture, version, phase, "passed")
PY
done
