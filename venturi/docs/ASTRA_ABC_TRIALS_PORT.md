# ABC Trials in Venturi

## Phase 1 result

The isolated US-layout simulator completed Jongyon’s supplied 0×A replay. All **56,607 of 56,607** post-input samples matched both the supplied trace and an independent fresh-EEPROM libmupen64plus run. The comparison checks the exact float32 bits of X, Y and Z, action, RNG, yaw, level, star count, global timer and whether Mario holds an object. There were no mismatches, including during boot and ending. This measures one route and these fields only. It does not establish equivalence of all object state, other input paths, graphics or VI timing.

No inputs or RAM were edited. No search ran and no new solution or timesave is claimed.

| Event | Mupen poll | Inputs consumed | Observation |
|---|---:|---:|---|
| First L9A1 sample | 22 | 21 | Spawn command has yaw 180° and XYZ (−7000, 0, 7750) |
| 100-coin star | 54180 | 54179 | 102 coins, star count rises to 1, action 0x1904 |
| Highest platform | 54512 | 54511 | Y reaches 28553, action 0x8008a9 |
| Grand Star | 54513 | 54512 | Action clears next to the object at (1840, 28713, −6752) |
| Ending | 54535 | 54534 | L25A1 confirms the warp |
| Final sample | 56608 | 56607 | XYZ (1891.378173828125, 28553, −6709.5703125), action 0, one star |

Poll 0 supplies neutral input for Mupen64Plus boot. Poll 1 supplies movie input 0. Poll *i + 2* reads state after zero-based input *i*. The file declares 56,400 samples but stores 56,607. Every stored sample was checked for A and replayed. The extra 42 polls in the supplied trace are beyond the movie. The tracer reads area at `0x8033BACA` because the supplied tracer used the save file number at `0x8032DDF4`. The shared comparison omits that field.

The verifier accepts single-controller, power-on M64 v3 movies in canonical Mupen64-rr alignment. It rejects A anywhere, including trailing samples. It requires a transition to action zero near the Grand Star followed by L25 within 40 polls. A movie ending before that warp remains unconfirmed. The hack uses a demo-end warp in place of the retail jumbo-star action. The star counter alone would stop 333 polls early.

## Reproduce locally

Run from `venturi/` in the supplied workspace. The build needs the existing US headless map and source tree, retail US ROM, Emscripten, make and the project Python environment. The verifier builds its frontend and plugins with cc and Mupen64Plus development headers. It uses HLE RSP, null graphics and a temporary HOME for each run. Use a new output path for each trace.

```bash
S=/home/vscode/.gemini/antigravity-cli/brain/cf4ff078-33d9-486a-be6c-3151a16569a2/scratch/abc_trials
P=/workspaces/sm64-combined/sm64-binds/python/.venv/bin/python
M="$S/jongyon_iCantTurnBackTime61b_3rdEra_2.m64"
R="$S/abc_trials.z64"
W="$S/sm64_headless_abc_trials.wasm"
A=engine/atlases/abc_trials_0xa.json
D=$(mktemp -d)
"$P" tools/abc_trials_extract.py "$R" "$D/level.json"
"$P" tools/abc_trials_build.py "$R"
"$P" tools/abc_trials_verify.py "$M" --rom "$R" --trace "$D/replay.bin"
"$P" tools/abc_trials_parity.py "$W" "$M" "$S/jongyon_trace.bin" > "$D/reference.json"
"$P" tools/abc_trials_parity.py "$W" "$M" "$D/replay.bin" > "$D/fresh.json"
ABC_TRIALS_DIR="$S" "$P" -m unittest discover -s tools -p test_abc_trials.py -v
export CARGO_PROFILE_DEV_DEBUG=0 CARGO_PROFILE_TEST_DEBUG=0 RUSTC_WRAPPER= CARGO_BUILD_RUSTC_WRAPPER=
cargo build --locked -p venturi --bin atlas_audit
cargo test --locked -p venturi --lib validate_all_shipped_atlases_have_zero_errors
target/debug/atlas_audit validate --atlas "$A"
VENTURI_WASM_OVERRIDE="$W" target/debug/atlas_audit tas --atlas "$A" --m64 "$M" \
  --rom "$R" --from 0 --to 56607 --max-root-frames 0 --max-loop-pct 1
```

| Local artifact | SHA-256 |
|---|---|
| ABC Trials US | `66ca0104be0fb4f6f8ab97cf8e9c40d5df4fbf5b633034a179d5af9713df64c9` |
| Jongyon movie | `b56b824f03c91d596a5de7d04e316d574f34853d7832dc8de102ce61feab38d3` |
| Supplied trace | `3a50bc3b1f4d55b77c74f9d97435c8dc77a892e45f36dafaf402c421a81e42cb` |
| Tested WASM | `30c73ca6ab5c2c2e6b87a96b508a090ffc2e0ca1789be0e120c0d2a06beb427d` |

## ROM and simulator

The segment 19 base is `0x124CCE0`. The area loader at `0x80403700` checks magic `0x4BC9189A` at +0x5FFC and uses the DMA pair at +0x5F10. ROM [0x1228700, 0x124CCE0) loads at 0x80420000. Collision pointer `0x0E021170` resolves to ROM [0x1249870, 0x124CCC0). The bytes matched word-unswapped live RDRAM [0x80441170, 0x804445C0) at poll 31.

* 901 vertices and 1,323 triangles. Surface IDs 0, 46, 35, 42, 10 and 1 have 1,247, 51, 13, 8, 2 and 2 triangles respectively. None carries a force word. The decoder supports all seven US force types.
* `gEnvironmentRegions` at 0x80361184 points to 0x804445B0. Its only box is (0, 6165, 6321, 7365, 7521, 16108). The hook at 0x8040E900 returns −16384 below Mario Y 15863 even for other objects’ queries.
* 184 consecutive 24-byte placements start at 0x1256CE0. The extractor retains acts, model, XYZ, rotation, 32-bit behavior parameter, segmented address and US table name. The table names identify original slots, including repurposed behaviors. The extractor lists all 74 changed bytes in segment 13 over ROM [0x219E00, 0x21F4C0) and dumps code windows for inspection.
* The camera at 0x802815A0 tests bit 0 of segment 19 + 0x5F0F + 16 × area, clear here. C-right and C-left change yaw by ±0x2000. The port redirects Lakitu modes including water to eight-direction control while preserving Mario camera, cannon and C-up handlers.
* 0x80402F00 and 0x80402F50 consult per-level bytes at 0x80402EC0 and 0x80402E50 respectively. Both entries for L9 are zero. The first takes 0x8024BF90 with v0 zero and the second bypasses 0x8028EEB0. 0x80409000 handles audio initialization and HUD timing with a 0xA4CB7F cap. The headless build implements gameplay effects and omits HUD and audio reproduction.

The builder copies the port into `/tmp/abc_trials_wasm_build/sm64-port/`. It emits collision and level commands into the level pool at area load, retaining retail data symbols for US memory readers. It checks the linker map against the original, including `gMarioStates` at 0xB0A010. It bypasses title and act selection and starts directly in L9A1.

Important divergence fixes included TTC timing and the slow pendulum, particle limits affecting RNG, Whomp and donut meshes, reverse Ferris wheel, amp and log motion, MIPS bounce and held model 243, the 32768 ceiling and 48000 object bounds, cap switch and star dialogs. Grand Star behavior at 0x802B329C creates mist, triggers warp 0x19 and clears Mario’s action. These changes are source-level translations scoped to the isolated build. No recorded positions, RNG values or input sequences drive the simulator.

## Venturi integration and limitations

`VENTURI_WASM_OVERRIDE` selects a trusted local module only for a 64 MiB ROM with CRC1 `0xFD4F4FB8`. The extractor and verifier additionally check SHA-256. The engine and guide readers require US layout. Retail JP and US keep the existing loader. Supply the hack ROM explicitly to the engine. The retail CLI presets and retail Grand Star verifier have no ABC-specific mode.

Static validation passed with 39 nodes, 3 stages, **0 errors and 0 warnings**. Boot, Trials and Ending cover L1, L9A1 and L25. The Trials stage has 64 progress thresholds. The first 21 transitions have local GoTo and Arc targets. Phase lenses bind SpeedBuild, Wallclip, PusherClip, EnemyLure, RngSteer and DynGeo at selected obstacles. Slot targets and directive efficacy remain untested in search.

The full TAS audit exited 0 with 449 distinct buckets, 0 root frames and 485 loops across 54,172 controllable frames (0.895%). The strict zero-loop line prints FAIL even though the configured 1% gate passes. There were no flickering lenses. Of 35 non-stage lenses, only `SquishState` was marked dead. The reference passes the Thwomp region without entering the squished action. Exercise that lens on a separate route or revise it before search. Search-time cell share and lens bloat remain unmeasured. A future authorized search must enforce `--forbid-buttons A` separately and check the hack’s ending warp.

## Trial 1–64 coordinate catalog

The trace contains no trial IDs. These are **inferred route milestones**, with exact first-crossing coordinates from the supplied trace. They cannot establish official trial boundaries. The atlas uses minimum height and adds minimum X at gates 6–11 for the lateral traverse. Gate 1 records Mario after the first update. Gate 64 records platform arrival one poll before contact. Each interval extends to the next gate exclusively, with the last extending through the final input. The 20 earlier boot samples also match.

| Gate | Poll | X | Y | Z | XYZ and action exact / samples |
|---:|---:|---:|---:|---:|---:|
| 1 | 22 | -7006.361328125 | -0.0 | 7756.244140625 | 121/121 |
| 2 | 143 | -7048.04638671875 | 236.0 | 7303.0009765625 | 45/45 |
| 3 | 188 | -7056.3623046875 | 381.0 | 5293.68115234375 | 79/79 |
| 4 | 267 | -6249.857421875 | 980.0 | 3700.65478515625 | 197/197 |
| 5 | 464 | -7800.40234375 | 1186.0 | 737.7694091796875 | 324/324 |
| 6 | 788 | -4509.1787109375 | 2578.0 | -6671.73876953125 | 105/105 |
| 7 | 893 | -2952.29541015625 | 2809.0 | -5741.62548828125 | 1724/1724 |
| 8 | 2617 | -352.779541015625 | 3038.0 | -6327.6533203125 | 48/48 |
| 9 | 2665 | 1248.8262939453125 | 3984.0 | -6219.1298828125 | 214/214 |
| 10 | 2879 | 2854.5712890625 | 4279.0 | -6251.5302734375 | 321/321 |
| 11 | 3200 | 4445.7685546875 | 4629.0 | -6412.15087890625 | 249/249 |
| 12 | 3449 | 5354.71484375 | 5059.0 | -6354.814453125 | 49/49 |
| 13 | 3498 | 6055.96142578125 | 5213.0 | -6197.91259765625 | 397/397 |
| 14 | 3895 | 6455.70166015625 | 5442.0 | -3989.135009765625 | 588/588 |
| 15 | 4483 | 7088.66650390625 | 5706.0 | 4.301212310791016 | 883/883 |
| 16 | 5366 | 6918.69384765625 | 6079.0 | 6008.77392578125 | 402/402 |
| 17 | 5768 | 5768.412109375 | 6359.0 | 6488.41064453125 | 820/820 |
| 18 | 6588 | -2341.336669921875 | 6588.0 | 6532.7841796875 | 198/198 |
| 19 | 6786 | -4027.151611328125 | 7118.89404296875 | 7441.2861328125 | 822/822 |
| 20 | 7608 | -6968.15625 | 7565.80810546875 | 5958.36669921875 | 842/842 |
| 21 | 8450 | -7069.12109375 | 8612.0 | 1301.9410400390625 | 225/225 |
| 22 | 8675 | -7355.6318359375 | 9100.07421875 | -246.39828491210938 | 130/130 |
| 23 | 8805 | -7143.6171875 | 9577.0 | -1900.539306640625 | 740/740 |
| 24 | 9545 | -3543.375 | 10177.0 | -6583.04833984375 | 127/127 |
| 25 | 9672 | -1992.22119140625 | 10327.0 | -7148.49169921875 | 89/89 |
| 26 | 9761 | -1635.1737060546875 | 10477.0 | -7107.98095703125 | 80/80 |
| 27 | 9841 | -934.0335083007812 | 10777.0 | -6925.86865234375 | 121/121 |
| 28 | 9962 | 748.4744262695312 | 11317.0 | -5966.93212890625 | 82/82 |
| 29 | 10044 | 926.3924560546875 | 11716.2060546875 | -7340.46630859375 | 134/134 |
| 30 | 10178 | 1170.38330078125 | 12091.841796875 | -7448.44775390625 | 54/54 |
| 31 | 10232 | 1671.8055419921875 | 12283.0 | -7234.28955078125 | 101/101 |
| 32 | 10333 | 5975.0 | 12533.0 | -6911.64111328125 | 122/122 |
| 33 | 10455 | 6762.17578125 | 12739.0 | -6479.17626953125 | 46/46 |
| 34 | 10501 | 6581.8740234375 | 12893.0 | -5871.7724609375 | 64/64 |
| 35 | 10565 | 6750.56103515625 | 13047.0 | -6080.13818359375 | 37/37 |
| 36 | 10602 | 6865.22265625 | 13201.0 | -5492.375 | 622/622 |
| 37 | 11224 | 6780.63330078125 | 13448.0 | -3769.0 | 213/213 |
| 38 | 11437 | 7455.0 | 13656.0 | -2379.094970703125 | 440/440 |
| 39 | 11877 | 6941.2451171875 | 14690.91015625 | 43.459877014160156 | 1039/1039 |
| 40 | 12916 | 6740.408203125 | 14937.0 | 1180.0 | 240/240 |
| 41 | 13156 | 6765.0 | 15387.0 | 3902.0 | 165/165 |
| 42 | 13321 | 7104.0 | 15572.0 | 3957.0 | 56/56 |
| 43 | 13377 | 7104.0 | 15852.0 | 3957.0 | 166/166 |
| 44 | 13543 | 7558.90185546875 | 16113.0 | 5928.0 | 230/230 |
| 45 | 13773 | 6765.15576171875 | 17761.34375 | 6870.32666015625 | 1963/1963 |
| 46 | 15736 | 4795.0 | 19045.0 | 6995.01416015625 | 1010/1010 |
| 47 | 16746 | -445.0 | 19283.0 | 7513.90966796875 | 311/311 |
| 48 | 17057 | -1332.845947265625 | 20614.26171875 | 6191.935546875 | 810/810 |
| 49 | 17867 | -2334.903076171875 | 21527.654296875 | 7551.025390625 | 91/91 |
| 50 | 17958 | -2315.724853515625 | 21819.275390625 | 7622.1875 | 1983/1983 |
| 51 | 19941 | -2554.681396484375 | 22153.0 | 6969.421875 | 1466/1466 |
| 52 | 21407 | -6350.6689453125 | 22853.31640625 | 2292.511474609375 | 1360/1360 |
| 53 | 22767 | -3844.939453125 | 23453.0 | -4021.060546875 | 724/724 |
| 54 | 23491 | -713.0 | 23853.0 | -4871.0 | 60/60 |
| 55 | 23551 | -711.9392700195312 | 24353.001953125 | -4872.060546875 | 1196/1196 |
| 56 | 24747 | 5500.49267578125 | 24743.0 | -8072.853515625 | 379/379 |
| 57 | 25126 | 7300.921875 | 25187.0 | -7970.2568359375 | 5657/5657 |
| 58 | 30783 | 6006.9306640625 | 25822.646484375 | -1517.0364990234375 | 331/331 |
| 59 | 31114 | 6800.646484375 | 26541.0 | -2002.646484375 | 834/834 |
| 60 | 31948 | 6800.81396484375 | 27385.0 | 1291.682861328125 | 3660/3660 |
| 61 | 35608 | -203.40887451171875 | 27613.0 | 2108.2861328125 | 15596/15596 |
| 62 | 51204 | -2348.645263671875 | 27818.0 | -6472.5087890625 | 2985/2985 |
| 63 | 54189 | 650.0 | 28345.0 | -7011.54833984375 | 323/323 |
| 64 | 54512 | 1891.378173828125 | 28553.0 | -6709.5703125 | 2097/2097 |
