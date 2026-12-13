# JP v136 splice audit

**No new 120-star record.** The published movie replayed from power-on to Grand Star at 129,176 with zero trailing inputs. Its matching SHA-256 composite score reports 268,096 VIs. The best continuous splice reached 100 stars at 109,527 (v136 at 109,535), then missed eight coins in WDW. The full-length trial failed both CLI goals. There is no full-game VI delta, save-skip certification or new distribution pair.

## Inputs and reproduction

The source list lives in `sm64-viewer/tools/generate_star_delta.py`. Its gameplay metric compares local intervals. The star order in v136 puts SL S1 at star 90, before SL 100c at star 94. SL S5 follows the 100-coin grab **in the same visit**. The shifted timer still affects the snow and later visits.

All intervals below are zero-based, half-open input slices. A state at frame F is after F inputs. The script checks SHA-256 for the v136 base and each donor in `runs/ds_swarm/shared_notes`.

| Donor | Replace in v136 | Copy from donor | Direct splice, last verified star |
|---|---|---|---|
| `sl_s1_v45_minus1f_prefix103852.m64` | [101290, 101519) | [103624, 103852) | 93 at 103608 |
| `sl_s5_v51_minus8f_95star_105685.m64` | [105055, 105295) | [105183, 105415) | 96 at 105997 |
| `v37_ttc_100c_s6_1f_122367.m64` | [120698, 122033) | [121033, 122367) | 114 at 122032 |

From the worktree's `venturi/` directory, use a new output path for each diagnostic. The script prints both gate states and returns the failed full-game verification status for each known splice. Use `sl_s1`, `sl_s5` or `ttc_100c_s6` without `--bridge` to reproduce the direct cases.

```bash
P=/workspaces/sm64-combined/sm64-binds/python/.venv/bin/python
R=/workspaces/sm64-combined/sm64-AI-binds/venturi/runs/ds_swarm
W=$R/astra_jp_postsl_inverse_splice
D=$(mktemp -d)
$P tools/test_jp_postsl_splice.py
python3 tools/venturi_cli.py verify "$W/jp_v136_sl5_m8_100star_109892_PREFIX.m64" --rom jp --expect-stars 100
$P tools/jp_postsl_splice.py "$R/shared_notes" sl_s5 "$D/prefix.m64" --bridge --prefix
$P tools/vi_scorer.py score --rom jp --m64 "$D/prefix.m64" --out "$D/prefix.score.json" --visits V078..V084
$P tools/jp_postsl_splice.py "$R/shared_notes" sl_s5 "$D/trial.m64" --bridge
```

The verified prefix ends at WDW 100c entry and has SHA-256 `0cf21175bd3f55e35441dcb8ab362bf4c569d8db5378a4c65fd503a4de234a39`. Its verification and diagnostic census JSON files are in `$W`. All movie changes are controller inputs. All three direct trials and the bridge retained camera bit 4 from the cut through the last input.

## SL S5 through WDW

On the spliced clock, `midlevel_0f.py mine` over [105182,105286) with step 1, stick1, wiggle2, btn and walkdust evaluated 3,595 candidates at frame 106548. Of these, 2,085 preserved the checkpoint and 240 options changed RNG. The direct splice entered WDW at index 28,028 versus 30,010 in v136. The largest single positive shift in the bank was 46 calls.

Solving for the intermediate seed `0x8f8d` gave a single edit at input 105190. Change stick (79,11) to (78,11) and leave B held. This advanced RNG 15 calls. The first four WDW visits then completed on the shifted schedule. At frame 109892 the run entered WDW 100c with RNG `0x4ad9` (index 37,286), 2,042 calls behind `0xdf76` (39,328). The first coin mismatch was at 110387, 30 versus 31. The player position still matched through 111469. At 111368 the trial had 92 coins against 100. A 3,799-candidate absorb pass over 110301–110387 returned 56 coins against 58 at 110722.

Keeping two more idle inputs and remapping sticks with `convert_camera_mode.convert_stream` while preserving buttons also reached 96 stars, with a 1,511-call deficit at WDW. Keeping seven more and remapping the v136 movement lost sync in the igloo at 105993.

## Independent gate checks

These diagnostic `seed_census.py` runs varied RAM only in isolated tests of the reference inputs. No census state was exported to a movie. The table uses inclusive indices in `midlevel_0f.build_rng_index()`, zero exit tolerance and no early abort. Results describe the tested bands only.

| Reference frames | GT shift | Input RNG indices | On-time passes |
|---|---:|---|---|
| SL 100c 103976–105408 | −1 | 47000–47500 | 0/501, including failure at the reference seed |
| WDW 100c 109900–111748 | −8 | 36600–38000 plus 39328 | 1/1402, only 39328 |
| TTC S4 122413–122859 | −1 | 22222–22342 | 1/121, only 22282 |

SL S1 entered SL 100c at index 47,134 versus 47,375. TTC entered S4 at `0x3e62` versus `0x953f`, six calls ahead. The eight hub options in [122300,122359) shifted RNG by −12, −8, −4 or +4. No one- or two-site match survived. The motion split at 122527 and the 8,879-candidate absorb pass failed to recover star 115. The earlier TTC windows [120745,121750) and [121750,121905) yielded zero RNG-changing options preserving the castle checkpoint. The separate v61b four-frame donor entered S4 41 calls ahead and also failed at 114 stars.

No continuous edited run reached WMotR or Bowser 3. The SL S5 line stopped before RR. The TTC trial inherits v136 through RR. Earlier JRB, LLL and CCM work was conditional on a quick post-SL merge.

## Deterministic VI comparison through the last complete visit

`prefix.score.json` reports 228,223 VIs for 109,892 inputs, including 505 VIs of the unfinished V084. The common endpoint is the end of V083. The sums through that point are **227,718 VIs** for the prefix and **227,719 VIs** for v136. Both scores have fresh EEPROM, deterministic timing and GT alignment enabled. V000–V077 are identical in duration. The first edited visit saves 16 nominal VIs but adds 15 lag VIs (286 to 301). These are Mupen HLE/null-GFX measurements.

| Visit | v136 frames | Prefix frames | v136 VIs | Prefix VIs | VI delta |
|---|---:|---:|---:|---:|---:|
| V078 SL | 1684 | 1676 | 3654 | 3653 | −1 |
| V079 SL | 718 | 718 | 1530 | 1530 | 0 |
| V080 WDW | 1349 | 1349 | 2782 | 2782 | 0 |
| V081 WDW | 754 | 754 | 1592 | 1592 | 0 |
| V082 WDW | 623 | 623 | 1330 | 1330 | 0 |
| V083 WDW | 796 | 796 | 1678 | 1678 | 0 |
