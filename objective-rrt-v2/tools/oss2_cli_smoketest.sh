#!/usr/bin/env bash
# Smoke test for tools/oss2_cli.py: runs EVERY subcommand on verified movies and checks exit codes.
# Usage:  bash tools/oss2_cli_smoketest.sh          (~40 s, read-only except temp files in $TMPDIR)
set -u
cd "$(dirname "$0")/.."
CLI="python3 tools/oss2_cli.py"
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
check "audit-atlas JP star120 gates"     0 $CLI audit-atlas oss2/atlases/star120_jp.json $M1 --max-root-frames 0 --max-loop-pct 1.0
check "audit-atlas strict gate fails"    1 $CLI audit-atlas oss2/atlases/star120_jp.json $M1 --max-loop-pct 0.5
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
echo "SUMMARY: $pass passed, $fail failed"
[ "$fail" = 0 ]
