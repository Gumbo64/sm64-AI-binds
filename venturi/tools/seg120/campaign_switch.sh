#!/bin/bash
set -euo pipefail
# Restart the campaign between steps with another build or settings: waits for the running step to be
# recorded, stops the campaign's process group cleanly, atomically updates state.json, and restarts.
#   [SKIP=12,24] tools/seg120/campaign_switch.sh NAME "campaign.py arguments after NAME"
# SKIP: levels the restarted campaign starts with on its skip list (default none); SKIP=keep leaves the list as it is.
# UNSKIP=29,22: levels taken off the list after that. PATCH=file.py: Python run on the state `s` before the restart. COINUNSKIP=9: levels taken off the coin-legs skip list.
cd "$(dirname "$0")/../.."
name="${1:?usage: campaign_switch.sh NAME [args]}"
shift || true
args="${1:-}"
state="logs/campaign/${name}/state.json"
pidfile="logs/seg120/camp-${name}.pid"

step() {
  STATE_PATH="$state" python3 -c "import json, os; print(json.load(open(os.environ['STATE_PATH']))['step'])"
}

old=$(cat "$pidfile")
s0=$(step)
while kill -0 "$old" 2>/dev/null && [ "$(step)" = "$s0" ]; do
  sleep 2
done
kill -- -"$old" 2>/dev/null || true
for _ in $(seq 1 30); do
  kill -0 "$old" 2>/dev/null || break
  sleep 0.5
done
kill -9 -- -"$old" 2>/dev/null || true

STATE_PATH="$state" SKIP="${SKIP:-}" UNSKIP="${UNSKIP:-}" COINUNSKIP="${COINUNSKIP:-}" PATCH="${PATCH:-}" python3 - <<'PY'
import json, os, tempfile

p = os.environ['STATE_PATH']
with open(p) as fh:
    s = json.load(fh)
k = os.environ.get('SKIP', '')
s['skip'] = s['skip'] if k == 'keep' else [int(x) for x in k.split(',') if x.strip()]
unskip = {x.strip() for x in os.environ.get('UNSKIP', '').split(',') if x.strip()}
s['skip'] = [l for l in s['skip'] if str(l) not in unskip]
s['mult'] = 1.0
coin_unskip = {x.strip() for x in os.environ.get('COINUNSKIP', '').split(',') if x.strip()}
s['coin_skip'] = [l for l in s.get('coin_skip', []) if str(l) not in coin_unskip]
patch = os.environ.get('PATCH', '')
if patch:
    with open(patch) as pf:
        exec(compile(pf.read(), patch, 'exec'), {'s': s})
fd, tmp = tempfile.mkstemp(dir=os.path.dirname(p), prefix='.state-', suffix='.tmp')
try:
    with os.fdopen(fd, 'w') as out:
        json.dump(s, out, indent=1)
        out.flush()
        os.fsync(out.fileno())
    os.replace(tmp, p)
except Exception:
    os.unlink(tmp)
    raise
PY

echo "$(date '+%m-%d %H:%M:%S') restart at step $(step): $args" >> "logs/campaign/${name}/log.txt"
# shellcheck disable=SC2086
setsid nohup bash -c 'echo $$ > "$1"; shift; exec python3 tools/seg120/campaign.py "$@"' _ "$pidfile" "$name" $args > "logs/seg120/camp-${name}.out" 2>&1 &
