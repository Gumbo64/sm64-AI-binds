# US v135 TTC fast draws

**No new record.** A Frame-0 US replay reached 120 stars at 127489 and Grand Star
at 128777 with one trailing input. The deterministic Mupen score was 267172 VIs
(fresh EEPROM, lead 1, timer aligned). Beating 267163 requires removing at least
10 VIs. Four input frames at unchanged lag would still leave 267164.

The input SHA-256 was
`15061939f8588e763f61448793122614a928c23026c5a7cd7398fd7756516fc0`.
No candidate survived to Grand Star. There is no candidate VI delta, save-skip
pass, recording or boot twin to distribute.

## Measured splits

Frame F is the state after F inputs. The hub was **L6A2** on every approach.
Walk windows are half-open input ranges ending at the clock warp action.
K is 17 frames before the first L14A1 state (a1). RNG values are raw hex.
The entry RNG at L14A2 persisted through K. Launch is the last frame on the
BLJ spot. Each draw pair had accelerations 42 then 13.

| Visit | Hub start | Walk | L14A2 | K / RNG | a1 / RNG | Delays | Launch | Grab | Hub exit / RNG | Frames | VIs | Lag |
|---|---:|---|---:|---|---|---|---|---:|---|---:|---:|---:|
| V094 S4 | 121768 | 121930–121958 | 122035 | 122062 / 953f | 122079 / 8730 | 0+8 | 122204 (+125) | 122366 | 122481 / f8fb | 713 | 1507 | 81 |
| V095 S1 | 122481 | 122643–122671 | 122748 | 122775 / ea26 | 122792 / 3ffc | 0+7 | 122916 (+124) | 122953 | 123070 / 7702 | 589 | 1259 | 81 |
| V096 S2 | 123070 | 123232–123260 | 123337 | 123364 / 9907 | 123381 / d98d | 6+0 | 123504 (+123) | 123559 | 123672 / 1f5a | 602 | 1285 | 81 |
| V097 S5 | 123672 | 123834–123862 | 123939 | 123966 / 5a07 | 123983 / 17d5 | 6+0 | 124106 (+123) | 124187 | 124303 / 2ce6 | 631 | 1343 | 81 |

The unchanged suffix entered WMotR at 124573 (4df2), grabbed star 119 at
125662 and returned at 125778 (ee30). V098 took 1475 frames / 3019 VIs.
V099 entered BitS at 126202 (73bc) and B3 at 127670 (29a7), finishing with
RNG e553. The combined visit took 3000 frames / 6066 VIs. The camera selection
bit was set at all listed boundaries. A changed S4, S1 or S2 exit still has
other random-speed TTC visits ahead.

## Fixed individual-level inputs

I reused the four +122 continuous WASM tables from the
[earlier census](ASTRA_TTC_INVERSE_WR.md) and replayed the 468 S1 and 955 S4
rows needing more observations. Each visit covers all 65114 cycle seeds at K.
Only this diagnostic stage substitutes RNG. The RTX 4080 verified draw parity
and filtered the 42/13 branch under each strict launch cutoff. At +105 a
rotating solid in slots 0–7 consumes one call when its timer resets to 1.
Ignoring these calls broke 178 S1 and 202 S4 second-draw predictions.
The correction restored parity for every tested pair.

| Visit | Max predicted launch | Eligible pairs | Fast timing | Roll 4573 at +122 | First screened contact | All listed contacts | On-time star K |
|---|---:|---:|---:|---:|---:|---:|---:|
| S4 | 124 | 11934 | 4320 | 234 | 20 | 20 | 63782 |
| S1 | 123 | 11537 | 4032 | 110 | 13 | 13 | 7224 |
| S2 | 122 | 11064 | 3790 | 223 | 1 | 1 | 301 |
| S5 | 122 | 11108 | 3842 | 117 | 2 | 1 | 34691 |

All K seeds passing the contact checks, in decimal, follow. WASM compared
action and float32 XYZ against the IL at the cube (+135), also the cog
(+148) for S2/S5, and the following slot 32 contact (+149) for S5.

* S4 — 4181, 7663, 9149, 9383, 13382, 16947, 17852, 17961, 19364, 21358,
  24044, 25941, 29462, 29694, 35958, 47037, 51876, 52718, 52753, 63782.
* S1 — 5797, 7224, 10578, 16898, 30641, 45038, 47273, 47637, 49585,
  51079, 56971, 58455, 63092.
* S2 — 301.
* S5 — 34691. Seed 63466 matched through +148 and failed at +149.

These counts apply to the fixed +122 IL release. A different input schedule
can change the RNG calls, the reflection and the required contact poses.

## Input-only reachability and splice results

The existing midlevel worker tested stick1, wiggle2, walkdust, camera and
button changes at each of the 28 walk inputs. Each cost used a separate
replay with 0, 1 or 2 idle frames before walking. The count of distinct K
seeds (including the control) stayed the same at all three costs. I also
tested edits reaching the warp one or two frames late and composed walking
dust changes with the midlevel replay composer at zero cost. Counts below
are per method. They overlap.

| Visit | Edits per cost | K with idle wait | Late 1 / 2 | Composed on time | Faster 42/13 on IL inputs at zero cost (hex) |
|---|---:|---:|---:|---:|---|
| S4 | 1126 | 3 | 4 / 2 | 7 | 9071, d218 |
| S1 | 1126 | 3 | 4 / 2 | 7 | none |
| S2 | 1145 | 4 | 4 / 2 | 6 | 34cf |
| S5 | 1126 | 3 | 3 / 2 | 7 | none |

No K in these banks matched a full IL contact set. The WR inputs produced
zero faster 42/13 returns. IL inputs gave +117 for the three keys above.
The one- and two-frame late banks retained 9071 and 34cf with the same
draws. None of the changed keys collected the star with either fixed route.
The composer deduplicates by seed and the single-edit worker retains changed
RNG rows within 150 units of the hub reference. This leaves other movement
states untested.

Removing the five ladder pads immediately before IL release left Mario on
the spot at +119, action 0x479, near (505, −4407, −721). The IL reflection at
+124 is near (1049, −4407, −1248). The midlevel absorber tested 333 edits for
each S4 key and 330 for S2 across the ten inputs around the shift. Zero ended
within 3 units of the reference reflection. The missing step is arriving on
the spot early enough to build speed before +117.

The final 24 inputs before the one-frame-early grab target yielded three
early grabs in 2978 absorber trials. The table gives zero-based A toggles.
Each splice dropped the input just before the original grab and replayed
the remaining movie. All three exits retained cf=4.

| Visit | Input | Grab | L6A2 return | Return delta | Exit RNG | Final stars |
|---|---:|---:|---:|---:|---|---:|
| S1 | 122948 | 122952 | 123077 | +7 | 3312 | 116 |
| S1 | 122949 | 122952 | 123079 | +9 | 94a6 | 116 |
| S2 | 123550 | 123558 | 123682 | +10 | 5e5b | 117 |

## Reproduction from venturi

The first block uses only controller inputs. The second builds diagnostic
tables and never exports a recording. The GPU interpreter runs locally.

```bash
B=/workspaces/sm64-combined
V=$B/sm64-AI-binds/venturi
P=$B/sm64-binds/python/.venv/bin/python
G=$V/../backbone/.venv/bin/python
W=$V/runs/ds_swarm/shared_notes/us_v135_cf4_120star_128778_nosave_FRAMES_WR.m64
D=$(mktemp -d)
python3 tools/venturi_cli.py verify "$W" --rom us --expect-stars 120 --expect-grand-star
"$P" tools/ttc_fastdraw.py "$W" > "$D/audit.log"
"$P" tools/vi_scorer.py score --m64 "$W" --rom us --out "$D/base.json" --visits V094..V099
```

```bash
T=tools/gpu_matrix/ttc_inverse_trace.py
S=tools/gpu_matrix/ttc_inverse_launch_screen.py
"$P" "$T" "$W" "$D"
"$P" "$T" "$W" "$D" --yaw
for star in S4 S1 S2 S5; do
  case $star in S4) limit=124;; S1) limit=123;; *) limit=122;; esac
  "$P" "$T" "$W" "$D" --census "$star" --workers 4 --limit "$limit"
  "$G" "$S" --verify "$D" --census "$D/$star.csv" --limit "$limit" --contacts-out "$D/$star.json"
done
"$P" "$T" "$W" "$D" --contacts
OMP_NUM_THREADS=2 "$G" tools/gpu_matrix/test_ttc_inverse_launch_screen.py
"$P" tools/test_midlevel_0f.py
```

To extend a previous +122 census, add `--reuse /path/to/previous` to the
census command. Use only tables produced with the identical WR and IL inputs.
The CSV stores the solid call count as a final column on first-delay-6 rows.
