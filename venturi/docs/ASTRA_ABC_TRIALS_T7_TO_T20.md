# ABC Trials 0×A from power-on

**Trial 13, grounded at Y 5,213 after input 3,958.** The live regression runs the first generation of atlas-bound policies in one uninterrupted game. It selects the objective sequence explicitly. Arc, GoTo and SpeedBuild openings all reached the same endpoint. No reference inputs, RAM edits, savestate starts or A presses were used. The independent archive search was only dry-run checked.

## Handoffs

| Trial | Frame | Observation |
|---|---:|---|
| 4–5 | 201 → 452 | A strip landing at X −6206 exposed a lethal corner pickup on the ROM. Land at X −6268.85, cross to X −7800.90, then pause-buffer the dive release. |
| 6–7 | 796 → 918 | The kick rebounds at Y 2,578. Steer relative to its heading through the Skeeter bounce to clear the next pickup at Z −5599. |
| 8 | 3078 | The old escort ended during setup. Time 33 contacts against invincibility, retreat through the hearts and turn beyond 2,320 units from the target. A shorter approach left the stomp about 20 units short. |
| 9 | 3125 | Brake the fast dive before rolling into the approaching Spindrift. Its twirl gives +76 vertical velocity. |
| 10 | 3424 | Boo leaves the direct path. Wait near the wall, face it, run past and turn at speed. Braking on the reversal lets it fade. |
| 11 | 3674 | Roll across the Goomba's return path during its jump. The glancing hit triggers a second jump and an upward impulse during air knockback. |
| 12 | 3918 | Bait the slam, loop back, board at 3837 and walk uphill as the Whomp rises. First threshold crossing at 3918, standing on the upright cap at 3922. |
| 13 | 3958 | Recapture dives along the moving cap. Pause on the last dive and release B in the menu to roll immediately from X 5598.8. |

**Open handoff to 14.** Slot 123 starts near (6922, 5213, −5284) with home Z −6199. The direct path runs past its chase radius. An experimental early escort reached frame 4740 with the Goomba still at Z −5027, over 1,000 units from the step at −3999, and Mario at 320 health before the fatal hit. This stretch lacks Trial 7's recovery hearts. The failed extension is excluded. Trials 14–20 and the later GT pause are unverified continuously.

## Verification

The export is `/workspaces/sm64-combined/sm64-AI-binds/venturi/runs/abc_trials/astra_continuous_t13_0xa.m64`. SHA-256 is `6fdf5c35590a3b0749312010c83c99c03b9ba127f2d0c6199552a19eb3df8fb3`.

The official exporter matched **3,958/3,958** post-input samples on WASM and libmupen64plus with fresh blank EEPROM. Float32 XYZ, action, RNG, timer, yaw, level, stars and holding matched exactly. An additional per-poll check matched health throughout. Poll 3959 reports (6048.708, 5213, −6243.196), action `0x0c000232`, RNG `0xfc0e`, GT 3959. The zero-star CLI check passed with the US-layout WASM mapping pointed at the hack in process. Its retail-US CRC warning is expected for hack CRC1 `0xb84f4ffd`.

Run from `venturi/` with the supplied assets. The opt-in archive records the start and endpoint joined by the complete controller stream. Use a fresh output directory each time.

```bash
S=/home/vscode/.gemini/antigravity-cli/brain/cf4ff078-33d9-486a-be6c-3151a16569a2/scratch/abc_trials
export ABC_TRIALS_ROM="$S/abc_trials.z64"
export VENTURI_WASM_OVERRIDE="$S/sm64_headless_abc_trials.wasm"
export CARGO_PROFILE_DEV_DEBUG=0 CARGO_PROFILE_TEST_DEBUG=0 RUSTC_WRAPPER= CARGO_BUILD_RUSTC_WRAPPER=
export CARGO_TARGET_DIR=/workspaces/sm64-combined/sm64-AI-binds/venturi/target_wt
work=$(mktemp -d)
unset ABC_TRIALS_REFERENCE
ABC_TRIALS_ARCHIVE="$work/run" cargo test --locked -p venturi --test abc_climb opening_from_power_on
PATH="/workspaces/sm64-combined/sm64-binds/python/.venv/bin:$PATH" python3 tools/abc_trials_export_verify.py \
  --run-dir "$work/run" --cell 1 --rom "$ABC_TRIALS_ROM" --wasm "$VENTURI_WASM_OVERRIDE" \
  --out "$work/t13.m64" --json-out "$work/report.json"
```

## Atlas and v6

[Neon's v5 replay](NEON_ABC_TRIALS_AUTONOMOUS_VERIFY.md) peaked at Y 1,108. The old radius-850 Ascent05 sphere admitted a dive at (−7674.3, 896, 1513.4) on frame 302. The new slab requires Y 1186–1187 and Z 580–738. All 64 numbered markers use bands at most two units high. Traverse lenses retain approach bindings. Spatial markers alone cannot prove grounding, especially at the kick rebound. The regression checks actual contacts. Trials retains detailed Stage spacing through Y 3000 and uses coarser Root spacing above it.

Static validation gave 0 errors and 0 warnings. Jongyon's 56,607 inputs yielded 956 buckets, 0 root frames, 527/54,172 controllable loops (0.97%), 0 dead and 0 flickering lenses across 174 non-Stage lenses. The audit prints `FAIL` for any nonzero loop count. It exited 0 with `--max-root-frames 0 --max-loop-pct 1`. The live reference test checks full per-lens key tuples against the 16-value cap.

```bash
ref=$(echo "$S"/jongyon*.m64)
export ABC_TRIALS_REFERENCE="$ref"
cargo test --locked -p venturi --test abc_climb
B="$CARGO_TARGET_DIR/debug/atlas_audit"
"$B" validate engine/atlases/abc_trials_0xa.json
"$B" tas --atlas engine/atlases/abc_trials_0xa.json --rom "$ABC_TRIALS_ROM" --m64 "$ref" --max-root-frames 0 --max-loop-pct 1
unset ABC_TRIALS_REFERENCE ABC_TRIALS_ROM VENTURI_WASM_OVERRIDE
RUST_TEST_THREADS=1 cargo test --locked -p obrrt-objectives -p venturi
```

The two-package run passed 680 tests with 17 ignored. I ran it serially after a concurrent heap-accounting test failed. The separate live ABC run passed all 10 tests with the ROM, WASM and reference available.

The following Frame-0 command passed preflight. Remove only `--dry-run` for the ten-minute trial. No search was launched and no v6 milestone is claimed.

```bash
unset CARGO_TARGET_DIR
python3 tools/venturi_cli.py run engine/atlases/abc_trials_0xa.json 10 --rom us --rom-file "$S/abc_trials.z64" --wasm-override "$S/sm64_headless_abc_trials.wasm" --threads 16 --no-gpu --forbid-buttons A --trial-from 0 --trial-goal zone:25.1 --out runs/abc_trials_0xa_v6_paused --dry-run -- --only-kinds 'Inverse::*,Pause::*' --no-auto-speed --max-save-mb 256 --ts-frontier
```
