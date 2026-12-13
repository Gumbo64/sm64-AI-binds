# US TTC return draw and T = 122

**No new WR or input-only +122 launch.** Frame-0 verification of US v135
still gives 120 stars and Grand Star at `first_hit@128777`, with one trailing
input. No new movie was exported or VI-scored.

## What ran on US WASM

The object timer is one ahead of the area frame. The opening at +63
accepts (42,0) or (42,5). A fresh binding recovers the original delay from
roll, velocity and remaining delay. It targets (13,5) at +99 or (13,0) at
+104 respectively. The controller uses RNG cycle distance for feedback,
tries heading-preserving dust changes and small stick changes, and checks
the **observed** draw. Intervening object calls can change the result.

The return objective requires a feasible corner ladder by +96. For a +95
landing the neutral parity wait belongs on the penultimate landing at
+119. Waiting immediately walked off the pin. The last rung now checks
whether the projected step-off admits a dive stick, then the dive uses
the live camera. The projection assumes a 282-unit camera pan on release.

**Diagnostic copies only.** At K = a1 − 17 the test substituted the IL
entry RNG in a disposable v135 copy. It used IL approach inputs, applied
the opening overlay at +62 and the return overlay from +63, then handed
off at +99 to PedroLaunch. All four drew 0+5, landed at roll 4573 on
+122 and reached `ACT_IDLE` (0x0C400201) at +126 with `cf & 4 == 4`.
These fixtures already have favorable RNG and do not establish that
the steering changes a losing draw into a winning one.

| Visit | Diagnostic K RNG | +126 speed | Stars after shifted v135 tail |
|---|---|---:|---:|
| V094 S4 | 0xf926 | 598.01245 | 114 |
| V095 S1 | 0x1c38 | 598.00870 | 115 |
| V096 S2 | 0x012d | 597.98944 | 116 |
| V097 S5 | 0x8783 | 597.99470 | 117 |

Each tail resumed immediately after the old idle. All ended in L6 without
the target star. The original v135 test still launches from 112/112
corner frames with both policies and closes the S4, S2 and S5 control tails.

## Input-only checks

- The existing `tools/ttc_fastdraw.py` zero-cost hub bank gave 3, 3, 4
  and 3 distinct K states including baseline for S4, S1, S2 and S5.
  None gave 5+0 with that visit's unchanged v135 inputs. This is a
  single-site sample, not an exhaustive reachability result.
- The S4 9071/d218 and S2 34cf prefixes plus IL approach and return
  overlay all gave 0+0 at +99. The objective rejected all three.
- Separately, forcing 5+0 for diagnosis missed the pin on all four v135
  approaches. S5 diagnostic K RNG 28588 naturally draws 5+0 on those
  inputs but the bob knocks Mario away before +96. S4 and S1 also pin
  too late on unmodified v135 (+99 and +98).

## Reproduction

Both commands passed with the worktree target and debug info disabled.
The combined run had 708 passed and 20 ignored. The focused run passed
all three tests with local US assets. The atlas was unchanged.

```bash
cargo test --locked -p obrrt-objectives -p venturi
cargo test --locked -p venturi --test us_ttc_fastdraw
```

The following five-minute S4 **approach** command passed CLI dry-run
checks in the main Venturi directory. No search was launched. The seed
verified from Frame 0 at 114 stars and ends at +39. The guide reaches
the pin at +95 but needs a different return draw. For a live run after
integration, rebuild first and omit both dry-run and no-rebuild flags.

```bash
N=runs/ds_swarm/shared_notes
python3 tools/venturi_cli.py run engine/atlases/star120_us.json 5 \
  --rom us --threads 16 \
  --seed "$N/us_v135_cf4_ttc_s4_9071_0fhub_seed_122118.m64" \
  --out runs/us_ttc_t122_return_s4 \
  --trial-from 122118 --trial-goal stars:115+TTC:4 --expect-stars 115 \
  --dry-run --no-gpu --no-rebuild -- \
  --guide-m64 "$N/us_v135_cf4_ttc_s4_9071_il_approach_GUIDE_ONLY_not_a_result_122179.m64" \
  --guide-from 122118 --guide-to 122174 --max-save-mb 256
```
