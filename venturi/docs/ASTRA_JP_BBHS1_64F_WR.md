# JP V023 Ghost Hunt, v136 versus US v135

**One frame saved through the courtyard. No full-game improvement.** The verified JP prefix reached star 27 at **31,187** and returned to L26A1 at **31,303**, one frame ahead of v136 at both events. The requested −64 would require 31,124 and 31,240. The US copy missed both. The one-frame lead breaks in V024.

The power-on result in `runs/ds_swarm/shared_notes/jp_v136_astra_bbh_s1_minus1_27star_31303_PREFIX.m64` has SHA-256 `fc4626f5f225a8b7eadc9473a57c9739eec2bc8e047c40bc599cf744e16d4338`. Frame-0 CLI verification passed with BBH mask 0x01, 27 save bits and 116 trailing inputs through the return. Only controller inputs changed. All five Boos died. Camera flags were 4 or 5 throughout V023 in both references and the prefix. The original boot sequence is unchanged. The [slack ledger](ASTRA_JP_SLACK_LEDGER_AND_WR.md) records bit 4 clear at states 1–169 and two later stretches of v136. This is a visit-level camera check.

Frame-0 Grand Star checks on the sources passed at JP 129,176 and US 128,777 (one trailing input). There is no completed candidate to certify for EEPROM saves, boot compensation or deterministic VI. No VI result is claimed.

## Where the 64 frames go

Frames label states after F inputs. Ranges exclude the end. Load uses the ledger convention, including 44 frames before the Boo objects appear. The hub costs 590 versus 589 and the exit costs 116 on each ROM.

| Event | JP | US | JP minus US since load |
|---|---:|---:|---:|
| Visit begins | 29397 | 29315 | |
| L4 load | 29987 | 29904 | 0 |
| Boo objects and dormant Big Boo | 30031 | 29948 | 0 |
| First NPC reading action | 30409 | 30322 | +4 |
| First release | 30455 | 30377 | −5 |
| Long jump at about −455 speed | 30655 | 30555 | +17 |
| Second NPC reading action | 30706 | 30606 | +17 |
| Second release | 30752 | 30661 | +8 |
| Big Boo active, action 1 | 30842 | 30707 | +52 |
| Last dialogue release | 30894 | 30778 | +33 |
| First hit | 30904 | 30782 | +39 |
| Star appears and camera freezes | 31036 | 30914 | +39 |
| Camera releases | 31153 | 31031 | +39 |
| Star 27 | 31188 | 31041 | +64 |
| L26A1 | 31304 | 31157 | +64 |

JP loses 22 from first release to the fast long jump. Both then need 51 to reach the next reading action. After the second release JP takes 142 to finish the remaining dialogue versus 117 on US. JP needs another 10 to hit Big Boo versus 4. **The next 249 frames tie** through the camera release. Mario then takes 35 versus 10 to collect the star.

### Small Boos

The tracer identifies behaviors by ROM and prints the observed slots. Hits enter action 3 and death completion enters action 4.

| Slot | JP hit | JP death | US hit | US death |
|---|---:|---:|---:|---:|
| 77 | 30374 | 30393 | 30291 | 30309 |
| 75 | 30376 | 30393 | 30293 | 30310 |
| 78 | 30665 | 30697 | 30565 | 30597 |
| 76 | 30695 | 30781 | 30595 | 30605 |
| 79 | 30763 | 30842 | 30672 | 30704 |

**The first pair already dies together on JP.** US completes them one frame apart with one reading action. For the second pair, US finishes 76 before the 30606 stop. JP stops at 30698 while 76 is still in flight. Its later death triggers a separate 107. The older 48-frame observation cannot be deducted from v136.

| Dialogue | JP reading action | US reading action | JP visible ID | US visible ID |
|---|---|---|---|---|
| Intro 98 | — | — | 30070–30091 | 29987–30008 |
| 107 first pair | 30409–30455 | 30322–30377 | 30418–30439 | 30331–30361 |
| 107 for 78 | 30706–30752 | 30606–30661 | 30715–30736 | 30615–30645 |
| 107 for 76 | 30783–30829 | — | 30792–30813 | — |
| 108 | 30848–30894 | 30714–30778 | 30857–30878 | 30723–30762 |

Reading totals are 184 and 174. The extra JP reading lasts 46, with a 47-frame time stop starting at 30782. JP's other readings save 9, 9 and 18. The four JP 0x42 stops start at 30394, 30698, 30782 and 30843. They end at the corresponding reading releases. The US stops coincide with reading.

### Big Boo and star

| Hit | JP action 3 / HP decrement | US action 3 / HP decrement |
|---|---|---|
| 1 | 30904 / 30905 | 30782 / 30783 |
| 2 | 30954 / 30955 | 30832 / 30833 |
| 3 | 31004 / 31005 | 30882 / 30883 |

Both fights have 50-frame hit spacing, 32 frames from last hit to star creation and 117 frozen frames. The star starts at (624, 211, 254) on JP and (1469, 211, 780) on US. Its action 3 begins at 31132 / 31010 at (991.9, 1100, 250) / (964.4, 1100, 231.7). Mario freezes on the floor at (1394.3, 0, 937.0) on JP and already airborne at (1326.9, 879, 445.7) on US. His position at freeze explains why the last 25 frames are a movement problem.

## Port and archive checks

* Raw US [29904,31041) replaces JP [29987,31188). The first unequal stop is JP 30393 versus US 30310. Action first differs at 30451 / 30368 and position at 30462 / 30379. JP opens 107 twice, at 30414 and 30462. Only 77 and 75 die. LockstepSession synchronizes 98 and the first 107, then also misses the remaining three kills.
* Cutting 9, 9 and 18 US text frames still misses. The 2,808-option absorb check finds a wiggle at 30326 within 1.47 units of the target at 30669. It leaves 77 alive. A separate copy starting at the second release with the JP extra dialogue retained misses 79.
* The shared JP DAG had 12 V023 edges, minimum 1,939. Of 8,210 JP-header files at least 124,000 bytes long during the scan, 568 matched both unique 24-input anchors at 30287 and 31137. The shortest interval was two frames shorter (four paths). An example, c_del_31015, left 26 stars at 31303. Anchors exclude changed routes and measure only the enclosed interval. Counts can change as shared runs arrive.
* The verified prefix uses v136 [0,30962) followed by v99 [30961,31302). This preserves the JP opening and changes the end of the fight. The first courtyard state has RNG 0x26c1 versus 0x5284, five calls behind, and timer 31304 versus 31305.

## First downstream failure

With v136 inputs resumed at index 31304, the first pose mismatch is **32118 versus 32119**, 815 frames from return. Mario lands a long jump at (2698.108,819,−684.611) versus (2703.527,819,−682.628). Action differs at 32126, coins at 32145 (4 versus 6), and star 28 is missing at 32576. Mining 31148–31230 tested 3,246 options, preserved 3,010 and found no RNG changes at return. Absorb tested 3,588 options before 32118. Its best endpoint was still 2,875.76 units away at 32225.

The control uses v136 [0,30944) and v100 [30943,34617), then resumes v136 at 34619. Compare to the verified v100 30-star donor from its own return at 31302. Both return with RNG 0x0996 and identical continuation inputs. The control is one timer tick later. Position still diverges at 32118 versus 32117. RNG first differs 22 frames later. Correcting exit RNG alone is insufficient. This comparison does not isolate the responsible object or establish a universal period.

A 64-frame cut would preserve the listed timer residues if the timer shift stays −64. The actual cut is −1. No −64 prefix reached V024, so there is no measured −64 downstream divergence or evidence of propagation through the later gates. No THI optimization was attempted.

## Reproduction

From venturi, use a fresh output directory. Only prefix.m64 is a result. The other outputs are diagnostic inputs.

```bash
P=/workspaces/sm64-combined/sm64-binds/python/.venv/bin/python
S=/workspaces/sm64-combined/sm64-AI-binds/venturi/runs/ds_swarm/shared_notes
J=$S/jp_v136_astra_cf4_120star_129176_268096vi.m64
U=$S/us_v135_cf4_120star_128778_nosave_FRAMES_WR.m64
V=$S/jp_v100_bbh_m34f_30star_34617_PREFIX.m64
D=$(mktemp -d)/cuts
"$P" tools/test_jp_bbh_s1.py
"$P" tools/jp_bbh_s1.py "$S" --inventory --out "$D"
python3 tools/venturi_cli.py verify "$J" --rom jp --expect-stars 120 --expect-grand-star
python3 tools/venturi_cli.py verify "$U" --rom us --expect-stars 120 --expect-grand-star
python3 tools/venturi_cli.py verify "$D/prefix.m64" --rom jp --expect-stars 27
python3 tools/venturi_cli.py diff "$D/late.m64" "$J" --rom jp --from-a 31303 --from-b 31304 --max-frames 1300
python3 tools/venturi_cli.py diff "$D/early.m64" "$V" --rom jp --from-a 31303 --from-b 31302 --max-frames 1300
M=stick1,wiggle2,cam,btn,walkdust
"$P" tools/midlevel_0f.py absorb "$D/short.m64" --ref "$J" --rom jp --at 30393 --offset 26 --check-to 30669 --window 68 --wide --modes "$M" --workers 4 --out "$D/near.m64"
"$P" tools/midlevel_0f.py mine "$D/late.m64" --rom jp --from 31148 --to 31230 --eval-at 31303 --step 1 --workers 4 --modes "$M" --out "$D/bank.json"
"$P" tools/midlevel_0f.py solve --bank "$D/bank.json" --target-rng 0x5284 --stop-first
"$P" tools/midlevel_0f.py absorb "$D/late.m64" --ref "$J" --rom jp --at 32118 --offset 1 --check-to 32225 --window 90 --wide --modes "$M" --workers 4
```
