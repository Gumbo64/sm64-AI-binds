# ABC Trials 0xA • Trials 18–22

## Verified endpoint

The autonomous first-policy chain in `opening_from_power_on` landed on Ascent20 at frame **10,252**, position **(−7039.882, 7322, 5919.046)**. The Arc opening produced `runs/abc_trials/astra_continuous_t20_0xa.m64` (local only, SHA-256 `9e38b9124a72341855088f4cb70a7ad63cae99f5940fc84bc56731b0f73d8aab`). No reference inputs, RAM edits or A presses. WASM and fresh-EEPROM libmupen64plus agreed on **10,252/10,252** samples across every field compared by `abc_trials_export_verify.py`. The CLI power-on check passed with the hack mapped to the US simulator slot. Its retail CRC warning is expected for the ABC header.

| Policy endpoint | Frame | Evidence |
|---|---:|---|
| First Bob-omb crossing | 8,226 | Blast cleared, still on Y 6359 |
| Ascent18 | 8,819 | Settled after the Goomba bounce on Y 6588 |
| Ascent19 | 9,127 | Settled after Chuckya release on Y 6876 |
| West platform | 9,855 | Heavy throw and escape across the 424-unit gap |
| Ascent20 | 10,252 | Punch into dive pickup, light carry, air throw, escape and grounded Y 7322 |

The separate `Search::seed_boot` / `iterate` regression uses a small GA budget, reached Ascent19 at iteration 33, and replays the selected path from a fresh boot. Extending that test to Ascent20 stalled in 75 iterations. The exported movie comes from the first-policy chain. The 8022 wall bypass and Heave-Ho fling are experimental. No Ascent21 or Bookend clear is claimed.

## Controller and atlas

`Inverse::EnemyLure` contacts with slot 65535 resolve the nearest matching behavior once and retain its slot. Ordinary slot bindings keep their existing semantics. Bob-omb Pound uses the fuse, edge distance, dive pickup and ground pound. Goomba Launch binds a nearby Bob-omb as the pusher and steers the boost and rollout. Chuckya Launch, Throw and AirThrow handle the wake, gap and upward clip. Heave-Ho Launch lures, backs up and attacks at dive speed. These policies use live state, camera-relative sticks and button constraints. Their steering assumes westbound gaps and southbound climbs, with offsets calibrated for these decks. There are no new pad tables.

The four proximity lenses use live behavior gates, action and height tiers with zero grids. On the Trial 20 movie, BombPush18A, GoombaBulldoze18B, ChuckyaLure19 and ChuckyaClip20 emitted 4, 2, 2 and 2 distinct tuples respectively. The atlas disables Arc, GoTo and DiveRecover from Y 6300 through 8611, keeping the earlier pause recovery available. The two long lower approaches use GoTo to respect Arc feasibility limits. Coarser lower-stage detail and fewer alternating action and timer keys reduced loops. Ascent21 and Ascent22 follow the mapped floor bounds.

| Replay | Root | Controllable loops | Dead | Flicker |
|---|---:|---:|---:|---:|
| Neon through Trial 19 | 0f | 84 / 9079 (0.93%) | 122 | 0 |
| Astra through Trial 20 | 0f | 92 / 10201 (0.90%) | 116 | 0 |

Both audits exited 0 with `--max-root-frames 0 --max-loop-pct 1.0`. The summary still prints `FAIL` beside nonzero loop counts. Zero dead lenses across the 64-trial atlas was not achieved. The short replays leave later and optional mechanics unvisited. Among the four additions, only ChuckyaClip20 was inactive on the Trial 19 prefix.

## Reproduction from venturi/

The ABC build patches the 1-Up interaction at 0x802F3C98 and its sound at 0x802F3C7C in the hacked BoB level. It zeroes health instead of awarding a life. The private build passed the linker-layout check. With ABC_TRIALS_ROM and ABC_T19 pointing at local assets, use a fresh output directory to avoid replacing any shared simulator.

```bash
P=/workspaces/sm64-combined/sm64-binds/python/.venv/bin/python
D=$(mktemp -d)
cp "$ABC_TRIALS_ROM" "$D/abc_trials.z64"
PYTHONPATH=tools "$P" -c 'import abc_trials_build as b, sys; b.ROOT=b.Path(sys.argv[1]).parent/"port"; b.main()' "$D/abc_trials.z64"
export VENTURI_WASM_OVERRIDE="$D/sm64_headless_abc_trials.wasm"
export CARGO_TARGET_DIR=/workspaces/sm64-combined/sm64-AI-binds/venturi/target_wt
export CARGO_PROFILE_DEV_DEBUG=0 CARGO_PROFILE_TEST_DEBUG=0 RUSTC_WRAPPER= CARGO_BUILD_RUSTC_WRAPPER=
cargo test --locked -p obrrt-objectives -p venturi --lib
ABC_TRIALS_ARCHIVE="$D/run" cargo test --locked -p venturi --test abc_climb
cargo build --locked -p venturi --bin atlas_audit
atlas=engine/atlases/abc_trials_0xa.json
"$CARGO_TARGET_DIR/debug/atlas_audit" tas --atlas "$atlas" --m64 "$ABC_T19" --rom "$ABC_TRIALS_ROM" --from-frame0 --max-root-frames 0 --max-loop-pct 1.0
"$P" tools/abc_trials_export_verify.py --run-dir "$D/run" --cell 1 --rom "$ABC_TRIALS_ROM" --wasm "$VENTURI_WASM_OVERRIDE" --atlas "$atlas" --out "$D/t20.m64" --json-out "$D/parity.json"
```

Library tests passed (437 objectives, 279 Venturi, 22 ignored). All 11 climb tests passed with assets enabled. The isolated checkpoint and variant tests also used the optional Jongyon movie via `ABC_TRIALS_REFERENCE`. Neither power-on test reads it.
