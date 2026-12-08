#!/usr/bin/env bash
# Smoke test for tools/venturi_cli.py: runs EVERY subcommand on verified movies and checks exit codes.
# Usage:  bash tools/venturi_cli_smoketest.sh          (~40 s, read-only except temp files in $TMPDIR)
set -u
cd "$(dirname "$0")/.."
CLI="python3 tools/venturi_cli.py"
M1=runs/jp120_m1_star33.m64
TTC=runs/TTC_rng_free_rocket_JP.m64
US=/workspaces/sm64-combined/sm64-binds/tas/tasvideos-7310M-120star.m64
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT
pass=0; fail=0
check() {  # check <name> <expected_exit> <command...>
  local name=$1 want=$2; shift 2
  local out; out=$("$@" 2>&1); local got=$?
  if [ "$got" = "$want" ]; then pass=$((pass+1)); echo "PASS  $name (exit $got)";
  else fail=$((fail+1)); echo "FAIL  $name (exit $got, want $want)"; echo "$out" | tail -5 | sed 's/^/      /'; fi
}
check "verify JP M1 33 stars"            0 $CLI verify $M1 --expect-stars 33
check "verify JP M1 wrong star count"    1 $CLI verify $M1 --expect-stars 34
check "verify JP TTC rocket (json)"      0 $CLI verify $TTC --json
check "verify US 7310M grand star"       0 $CLI verify $US --expect-grand-star --expect-stars 120
check "verify missing file -> usage"     2 $CLI verify does_not_exist.m64
cp $US "$TMP/us.m64"
check "fix-header dry-run"               0 $CLI fix-header "$TMP/us.m64" --rom us --dry-run
check "fix-header to JP copy"            0 $CLI fix-header "$TMP/us.m64" --rom jp --out "$TMP/us_jp.m64"
check "fix-header back to US in place"   0 $CLI fix-header "$TMP/us_jp.m64" --rom us
check "fixed US copy still 120 stars"    0 $CLI verify "$TMP/us_jp.m64" --expect-grand-star --strict-header
check "inputs untouched by fix-header"   0 cmp <(tail -c +1025 $US) <(tail -c +1025 "$TMP/us_jp.m64")
check "invariance both 10/10"            0 $CLI invariance $M1 --at 39500 --trials 10 --mode both --expect-stars 33
check "invariance gt vs baseline"        0 $CLI invariance $M1 --at 39500 --trials 5 --mode gt
check "invariance bad --at -> usage"     2 $CLI invariance $M1 --at 999999
check "diff JP vs JP master"             0 $CLI diff $M1 runs/pass2_compile/master_pass2_120star_jp.m64 --json
check "diff cross-ROM US vs JP"          0 $CLI diff $US $M1 --from-a 1646 --from-b 1579 --max-frames 3000
check "diff identical self"              0 $CLI diff $M1 $M1 --max-frames 2000
check "inspect frames"                   0 $CLI inspect $M1 --frames 0,1579,40172
check "inspect range + objects"          0 $CLI inspect $TTC --range 146000:146040 --every 20 --objects --radius 1200
check "inspect out of range -> usage"    2 $CLI inspect $M1 --frames 99999
check "viewer-url in-tree"               0 $CLI viewer-url $M1 --start 40000 --title smoke
check "viewer-url outside, no-publish"   2 $CLI viewer-url "$TMP/us.m64" --no-publish
check "audit-atlas JP star120 gates"     0 $CLI audit-atlas engine/atlases/star120_jp.json $M1 --max-root-frames 0 --max-loop-pct 1.0
check "audit-atlas strict gate fails"    1 $CLI audit-atlas engine/atlases/star120_jp.json $M1 --max-loop-pct 0.5
echo "{bad" > "$TMP/bad.json"
check "audit-atlas bad JSON -> usage"    2 $CLI audit-atlas "$TMP/bad.json" $M1
tail -c +1025 $M1 > "$TMP/raw.bin"
check "headerless dump -> usage hint"    2 $CLI verify "$TMP/raw.bin"
check "fix-header --raw then verify"     0 bash -c "$CLI fix-header $TMP/raw.bin --rom jp --raw >/dev/null && $CLI verify $TMP/raw.bin --expect-stars 33 >/dev/null"
RUN=runs/battletest_v017_bob_s6_death_v2
check "export --list"                    0 $CLI export $RUN --list 5
check "export best + verify"             0 $CLI export $RUN --out "$TMP/best.m64"
check "export --stars 1 + verify"        0 $CLI export $RUN --stars 1 --out "$TMP/s1.m64"
check "export == atlas_audit run export" 0 bash -c "./target/release/atlas_audit run --dir $RUN --export-m64 $TMP/aa.m64 >/dev/null && cmp <(tail -c +1025 $TMP/aa.m64) <(tail -c +1025 $TMP/best.m64)"
check "export impossible -> usage"       2 $CLI export $RUN --stars 99
# --- guardrails for unattended agents (doctor / run) ---
check "doctor passes on fresh binaries"  0 $CLI doctor
check "doctor --json"                    0 $CLI doctor --json
check "run refuses >30m without flag"    2 $CLI run engine/atlases/star120_jp.json 110 --out "$TMP/r1" --dry-run
check "run refuses 20m (15m cap)"        2 $CLI run engine/atlases/star120_jp.json 20 --out "$TMP/r1" --dry-run
check "run allows 15m without flag"      0 $CLI run engine/atlases/star120_jp.json 15 --out "$TMP/r1" --dry-run
check "run missing atlas -> usage"       2 $CLI run does_not_exist.json 5 --out "$TMP/r2" --dry-run
check "run bad atlas JSON -> usage"      2 $CLI run "$TMP/bad.json" 5 --out "$TMP/r3" --dry-run
check "run dry-run, 110m with flag"      0 $CLI run engine/atlases/star120_jp.json 110 --allow-long --out "$TMP/r4" --dry-run
check "run passthrough + auto guide-rom" 0 bash -c "$CLI run engine/atlases/star120_jp.json 5 --seed $M1 --out $TMP/r5 --dry-run -- --corridor off --guide-m64 $US | grep -q -- '--corridor off --guide-m64 $US --guide-rom '"
check "run dry-run writes nothing"       0 test ! -e "$TMP/r5"
BOBSEED=runs/jp120_pass2/anchor_21star_v018_fast.m64
check "run --trial-*/--rng-targets flags"  0 bash -c "$CLI run engine/atlases/coin100_bob_koopa_jp.json 10 --seed $BOBSEED --trial-from 23478 --trial-goal stars:23@6.1 --rng-targets 0x89a8,27748 --out $TMP/r6 --dry-run 2>/dev/null | grep -q -- '--trial-from 23478 --trial-goal stars:23@6.1 --rng-targets 0x89a8,0x6c64'"
check "run +BBH:1 trial-goal valid"        0 bash -c "$CLI run engine/atlases/star120_jp.json 5 --trial-from 23478 --trial-goal stars:27@26.1+BBH:1 --out $TMP/r6b --dry-run 2>/dev/null | grep -q -- '--trial-goal stars:27@26.1+BBH:1'"
check "run bad +BBH:0 trial-goal -> usage" 2 $CLI run engine/atlases/star120_jp.json 5 --trial-goal stars:27@26.1+BBH:0 --out "$TMP/r6b" --dry-run
check "run bad +FOO:1 trial-goal -> usage" 2 $CLI run engine/atlases/star120_jp.json 5 --trial-goal stars:27+FOO:1 --out "$TMP/r6b" --dry-run
check "run passes no param env vars"     0 bash -c "! $CLI run engine/atlases/coin100_bob_koopa_jp.json 10 --seed $BOBSEED --trial-from 23478 --trial-goal stars:23@6.1 --out $TMP/r6 --dry-run 2>/dev/null | grep -qE 'OSS_TRIAL|OBRRT_RNG'"
check "run --speed-from flag"            0 bash -c "$CLI run engine/atlases/star120_jp.json 5 --load-m64 $M1 --speed-from 30000 --out $TMP/r7 --dry-run 2>/dev/null | grep -q -- '--speed-from 30000'"
check "run named --minutes/--rng-seed"   0 bash -c "$CLI run engine/atlases/star120_jp.json 5 --out $TMP/r7 --dry-run 2>/dev/null | grep -q -- 'star120_jp.json --minutes 5.0 --rng-seed 1 '"
check "run strips leaked OSS_/OBRRT_ env" 0 bash -c "OSS_CORRIDOR=500 OBRRT_TECH=all OSS_TRIAL_GOAL=stars:1 $CLI run engine/atlases/star120_jp.json 5 --out $TMP/r7 --dry-run 2>&1 | grep -q 'stripped inherited env var(s) OBRRT_TECH, OSS_CORRIDOR, OSS_TRIAL_GOAL'"
check "run cmd has no leaked env"        0 bash -c "! OSS_CORRIDOR=500 OBRRT_TECH=all $CLI run engine/atlases/star120_jp.json 5 --out $TMP/r7 --dry-run 2>/dev/null | grep -qE 'OSS_CORRIDOR|OBRRT_TECH'"
check "run keeps allow-listed host env"  0 bash -c "OSS_GPU_SIDECAR=127.0.0.1:9 $CLI run engine/atlases/star120_jp.json 5 --out $TMP/r7 --dry-run 2>/dev/null | grep -q '^OSS_GPU_SIDECAR=127.0.0.1:9 '"
check "run wrapper flag after -- -> usage" 2 $CLI run engine/atlases/star120_jp.json 5 --out "$TMP/r7" --dry-run -- --trial-from 5
check "run bad --trial-goal -> usage"    2 $CLI run engine/atlases/star120_jp.json 5 --trial-goal stars:x --out "$TMP/r8" --dry-run
check "run bad --rng-targets -> usage"   2 $CLI run engine/atlases/star120_jp.json 5 --rng-targets 0x1ffff --out "$TMP/r8" --dry-run
check "run warns in-level-only RngLens"  0 bash -c "$CLI run engine/atlases/coin100_bob_koopa_jp.json 5 --out $TMP/r9 --dry-run 2>&1 | grep -q '0 pre-painting/hub, 1 in-level'"
check "run warns --seed w/o trial-goal"  0 bash -c "$CLI run engine/atlases/coin100_bob_koopa_jp.json 5 --seed $BOBSEED --out $TMP/r9 --dry-run 2>&1 | grep -q 'without --trial-goal'"
check "run --help shows real atlas"      0 bash -c "$CLI run --help | grep -q coin100_bob_koopa_jp.json && test -f engine/atlases/coin100_bob_koopa_jp.json"
# atlas_search argument parsing only (each exits before any search starts):
check "atlas_search --help: wrapper, no env recipes" 0 bash -c "./target/release/atlas_search --help | grep -q 'venturi_cli.py run' && ! ./target/release/atlas_search --help | grep -qE 'release/atlas_search|OSS_CORRIDOR|OSS_TRIAL'"
check "atlas_search minutes clobber -> error" 1 ./target/release/atlas_search engine/atlases/star120_jp.json 10 --minutes 5
check "atlas_search --seed <number> -> error" 1 ./target/release/atlas_search engine/atlases/star120_jp.json --seed 42
check "atlas_search bad --select -> error"   1 ./target/release/atlas_search engine/atlases/star120_jp.json --select rout
check "atlas_search warns on OSS_ typo"     0 bash -c "OSS_TRIAL_GOALS=stars:1 ./target/release/atlas_search engine/atlases/star120_jp.json --minutes 1 --rom $TMP/no_such_rom.z64 2>&1 | grep -q 'unknown env var OSS_TRIAL_GOALS'"
# --- diagnose (self-contained fixture run dirs, --no-replay: log + stats only) ---
python3 - "$TMP" <<'PY'
import json, os, sys
t = sys.argv[1]
def mk(name, cmd, log, stats=None, baseline=None, export=True):
    d = os.path.join(t, name); os.makedirs(os.path.join(d, "run"))
    open(os.path.join(d, "cmd.txt"), "w").write(cmd + "\n")
    open(os.path.join(d, "search.log"), "w").write("\n".join(log) + "\n")
    if stats is not None: json.dump(stats, open(os.path.join(d, "run", "stats.json"), "w"))
    if baseline is not None: json.dump(baseline, open(os.path.join(d, "baseline.json"), "w"))
    if export: open(os.path.join(d, "best.m64"), "wb").write(b"")
k = lambda tried, met, frames, imp: {"tried": tried, "met": met, "frames": frames, "improved": imp}
mk("bad", f"atlas_search a.json --rom x.jp.z64 --export-m64 {t}/bad/best.m64 --guide-m64 g.m64",
   ["guide-m64 (us -> jp): g.m64 | within_500u=9.0% med=900u",
    ">>> [adaptive] GOAL REACHED LIVE (1000f, 118* 1k) -> promoted",
    "  groups (cells/expansions/progress%): A:10/5/50% B:10/5/40% C:10/6/30% Stuck:900/4000/0%",
    "  speed (milestone:best(saved)): star 1:100(+0) star 2:200(+0) | prop tried 0",
    "  trial (Stars from=0): best=-", "done: 1 iterations"],
   stats={"ga": {"kinds": {"Hog::Spin": k(900, 5, 9000000, 10), "Dead::Thing": k(40, 0, 1000, 0),
                           "Ok::One": k(50, 30, 1000000, 900)}},
          "groups": [{"name": "Stuck", "visits": 4000.0, "succ": 3.0, "best_frames": 1500, "cells": 900}]},
   baseline={"file": "inc.m64", "stars": 120, "inputs": 2000, "grand_frame": 1990, "star_frame": 1900, "first_at": {}})
mk("good", f"atlas_search a.json --rom x.jp.z64 --export-m64 {t}/good/best.m64",
   ["  groups (cells/expansions/progress%): A:10/5/50% B:10/6/40%",
    "  speed (milestone:best(saved)): star 1:100(+3) star 2:200(+7) | prop", "done: 9 iterations"],
   stats={"ga": {"kinds": {"Ok::One": k(50, 30, 1000, 9), "Ok::Two": k(50, 30, 1000, 9)}}, "groups": []})
mk("crash", "atlas_search a.json --rom x.jp.z64", ["thread 'main' panicked at engine/src/x.rs:1:1: boom"], export=False)
PY
check "diagnose fixture FAIL -> exit 2"   2 $CLI diagnose "$TMP/bad" --no-replay
check "diagnose flags every trap"         0 bash -c "$CLI diagnose $TMP/bad --no-replay --json | python3 -c 'import json,sys; c={f[\"code\"] for f in json.load(sys.stdin)[\"findings\"]}; w={\"false_goal\",\"trial_unreached\",\"low_adherence\",\"broken_directives\",\"bandit_hijack\",\"stalled_stage\",\"zero_saved\"}; assert w<=c, w-c'"
check "diagnose stalled -> inspect cmd"   0 bash -c "$CLI diagnose $TMP/bad --no-replay | grep -q -- 'inspect .*--frames 1500 --objects'"
check "diagnose healthy run -> exit 0"    0 $CLI diagnose "$TMP/good" --no-replay
check "diagnose crashed run -> exit 2"    2 bash -c "$CLI diagnose $TMP/crash --no-replay | grep -q 'FAIL crashed' && exit 2"
check "diagnose not a run dir -> usage"   2 $CLI diagnose "$TMP"
check "run dry-run keeps load-m64 quiet"  0 bash -c "$CLI run engine/atlases/star120_jp.json 5 --load-m64 $M1 --out $TMP/r10 --dry-run >/dev/null && test ! -e $TMP/r10"
# --- status (read-only orientation) ---
check "status lists incumbents"          0 bash -c "$CLI status | grep -q master_pass2_120star_jp_2fv7.m64"
check "status --visit V019 guide slice"  0 bash -c "$CLI status --visit V019 | grep -q -- '--guide-from 23657 --guide-to 26173'"
check "status --visit 19 --json"         0 bash -c "$CLI status --visit 19 --json | python3 -c 'import json,sys; d=json.load(sys.stdin); assert d[\"visit\"][\"guide_from\"]==23657'"
check "status --visit V999 -> usage"     2 $CLI status --visit V999
# --- trial-mode regression + wrong_star_mask + live diagnose ---
check "trial-mode no false Grand-Star regression" 0 bash -c "VENTURI_CLI_REEXEC=1 /workspaces/sm64-combined/sm64-binds/python/.venv/bin/python -c \"
import sys; sys.path.insert(0, 'tools')
import venturi_cli as c
base = {'mode': 'trial', 'trial_goal': 'stars:66@22.1', 'trial_first_hit': 80380, 'trial_masks': {'BOB': 0x7f, 'LLL': 0x01}, 'grand_frame': 134755, 'stars': 120}
new  = {'trial_first_hit': 80215, 'trial_masks': {'BOB': 0x7f, 'LLL': 0x01}, 'grand_frame': None, 'stars': 66, 'inputs': 80215}
ok, msg, saved = c.compare_to_baseline(base, new)
assert ok and saved == 165, (ok, msg, saved)
\""
check "wrong_star_mask catches BBH:S3 vs BBH:S1" 0 bash -c "VENTURI_CLI_REEXEC=1 /workspaces/sm64-combined/sm64-binds/python/.venv/bin/python -c \"
import sys; sys.path.insert(0, 'tools')
import venturi_cli as c
base = {'mode': 'trial', 'trial_goal': 'stars:27@26.1', 'trial_first_hit': 33000, 'trial_masks': {'BOB': 0x7f, 'BBH': 0x01}, 'stars': 120}
new  = {'trial_first_hit': 32900, 'trial_masks': {'BOB': 0x7f, 'BBH': 0x04}, 'stars': 27, 'inputs': 32900}
ok, msg, _ = c.compare_to_baseline(base, new)
assert not ok and 'wrong_star_mask' in msg and 'BBH' in msg, (ok, msg)
\""
check "diagnose runs/v047_opt1 no false FAIL"    0 bash -c "$CLI diagnose runs/v047_opt1 | grep -q 'PASS improved.*+165f'"
check "diagnose runs/opencode_ds_exam/try2b OK"  0 bash -c "$CLI diagnose runs/opencode_ds_exam/try2b | grep -q 'PASS improved.*+297f'"
echo "SUMMARY: $pass passed, $fail failed"
[ "$fail" = 0 ]
